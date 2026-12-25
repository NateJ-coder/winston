"""Create, edit and combine documents. Originals are never changed.

Sources come from document search as references (folder, path and SHA-256), so only approved folders
and the exact version that was checked are used. Every result is a new file in the job's own folder,
read back before it is reported. An existing file is never overwritten.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from pathlib import Path

from . import docsearch

_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d)(\.|$)", re.I)
# openpyxl drops or damages these when it saves, so such workbooks are left for Excel.
_FRAGILE = {"xl/charts/": "charts", "xl/drawings/": "drawings or images", "xl/pivotTables/": "pivot tables",
            "xl/externalLinks/": "links to other workbooks", "xl/slicers/": "slicers"}


class FileToolError(ValueError):
    pass


def source_bytes(ref: str, ext: str) -> tuple[bytes, str]:
    """The verified contents of a searched file, and its path inside the approved folder."""
    found = docsearch.retrieve(ref)
    if found["status"] != "ok":
        raise FileToolError(f"{found.get('path', ref)}: {found.get('message', found['status'])}")
    if not found["path"].lower().endswith(ext):
        raise FileToolError(f"{found['path']} is not a {ext} file")
    data = Path(found["absolute_path"]).read_bytes()
    if hashlib.sha256(data).hexdigest() != found["sha256"]:
        raise FileToolError(f"{found['path']} changed while it was being read")
    return data, found["path"]


def _owner_note(path: Path) -> Path:
    """Beside each file Winston makes, a hidden note of which job made it, so a job run again after a restart
    finds its own output instead of refusing to overwrite it."""
    return path.parent / ".winston-made" / (path.name + ".json")


def made_by(path: str | Path) -> str | None:
    """The job that made this file, when Winston made it."""
    try:
        return json.loads(_owner_note(Path(path)).read_text(encoding="utf-8")).get("job")
    except (OSError, ValueError):
        return None


def _save(out_dir: str | Path, name: str, ext: str, data: bytes, owner: str | None = None, **details) -> dict:
    if (_BAD_NAME.search(name) or _RESERVED.match(name) or name != name.strip(" .") or not name.lower().endswith(ext)
            or len(name) > 150 or name.lower() == ext):
        raise FileToolError(f"Not a usable {ext} file name: {name!r}")
    path = Path(out_dir) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "xb") as stream:
            stream.write(data)
    except FileExistsError:
        if owner and made_by(path) == owner:            # this job's own output, from before a restart
            existing = path.read_bytes()
            digest = hashlib.sha256(existing).hexdigest()
            note = json.loads(_owner_note(path).read_text(encoding="utf-8"))
            if note.get("sha256") == digest:                # and unchanged since; an edited copy is his, not ours
                return {"path": str(path), "sha256": digest, "size": len(existing), "reused": True, **details}
        raise FileToolError(f"{name} already exists. Choose another name") from None
    if path.read_bytes() != data:
        raise FileToolError(f"{name} was not saved correctly")
    if owner:
        note = _owner_note(path)
        note.parent.mkdir(exist_ok=True)
        note.write_text(json.dumps({"job": owner, "sha256": hashlib.sha256(data).hexdigest()}), encoding="utf-8")
    return {"path": str(path), "sha256": hashlib.sha256(data).hexdigest(), "size": len(data), **details}


def _bytes(document) -> bytes:
    stream = io.BytesIO()
    document.save(stream)
    return stream.getvalue()


# ---------------------------------------------------------------- Word
def create_document(out_dir, name: str, title: str, paragraphs: list[str], table: list[list] | None = None) -> dict:
    import docx
    doc = docx.Document()
    doc.core_properties.title = title
    doc.add_heading(title, 1)
    for text in paragraphs:
        doc.add_paragraph(text)
    if table:
        width = len(table[0])
        if not width or any(len(row) != width for row in table):
            raise FileToolError("Every table row needs the same number of columns")
        grid = doc.add_table(rows=0, cols=width, style="Table Grid")
        for row in table:
            for cell, value in zip(grid.add_row().cells, row):
                cell.text = str(value)
    data = _bytes(doc)
    if [p.text for p in docx.Document(io.BytesIO(data)).paragraphs][:1 + len(paragraphs)] != [title, *paragraphs]:
        raise FileToolError("The document did not read back as written")
    return _save(out_dir, name, ".docx", data)


def edit_document(ref: str, out_dir, name: str, changes: list[dict], owner: str | None = None) -> dict:
    """Apply {"find", "replace", "count": 1} to a copy, keeping the formatting.

    Each phrase must appear exactly `count` times, so a vague edit is refused instead of guessed.
    """
    import docx
    data, source = source_bytes(ref, ".docx")
    doc = docx.Document(io.BytesIO(data))
    if not changes:
        raise FileToolError("No changes were given")
    done = []
    for change in changes:
        find, new, count = change["find"], change["replace"], change.get("count", 1)
        if not find:
            raise FileToolError("Say which text to change")
        hits = [(p, at) for p in _paragraphs(doc) for at in _positions("".join(r.text for r in p.runs), find)]
        if len(hits) != count:
            raise FileToolError(f"Expected {find!r} {count} time(s) in {source}, found {len(hits)}")
        for paragraph, at in reversed(hits):        # later positions first, so earlier ones stay valid
            _replace(paragraph, at, len(find), new)
        done.append({"find": find, "replace": new, "count": count})
    result = _bytes(doc)
    docx.Document(io.BytesIO(result))
    return _save(out_dir, name, ".docx", result, owner=owner, source=source, changes=done)


def _positions(text: str, find: str) -> list[int]:
    return [m.start() for m in re.finditer(re.escape(find), text)]


def _paragraphs(doc):
    """Body, tables (including nested ones), headers and footers, each once."""
    seen = set()

    def walk(part):
        for p in part.paragraphs:
            if p._p not in seen:
                seen.add(p._p)
                yield p
        for table in part.tables:
            for row in table.rows:
                for cell in row.cells:
                    yield from walk(cell)

    yield from walk(doc)
    for section in doc.sections:
        for part in (section.header, section.footer, section.first_page_header, section.first_page_footer,
                     section.even_page_header, section.even_page_footer):
            if not part.is_linked_to_previous:
                yield from walk(part)


def _replace(paragraph, start: int, length: int, new: str):
    """Replace text that may span several formatted runs. The new text takes the first run's format."""
    end, at = start + length, 0
    for run in paragraph.runs:
        text = run.text
        lo, hi = max(start, at), min(end, at + len(text))
        if lo < hi:
            if run._r.xpath(".//w:drawing | .//w:pict | .//w:object | .//w:fldChar | .//w:footnoteReference"):
                raise FileToolError("That text is attached to an image, field or footnote. Edit it in Word")
            run.text = text[:lo - at] + (new if lo == start else "") + text[hi - at:]
        at += len(text)


# ---------------------------------------------------------------- Excel
def create_workbook(out_dir, name: str, sheets: dict[str, list[list]], formulas: bool = False) -> dict:
    """Text starting with '=' stays text unless formulas=True, so copied data cannot become a formula."""
    import openpyxl
    if not sheets:
        raise FileToolError("A workbook needs at least one sheet")
    book = openpyxl.Workbook()
    book.remove(book.active)
    for title, rows in sheets.items():
        sheet = book.create_sheet(title)
        for r, row in enumerate(rows, 1):
            for c, value in enumerate(row, 1):
                _set(sheet.cell(r, c), value, formulas)
    data = _bytes(book)
    if openpyxl.load_workbook(io.BytesIO(data)).sheetnames != list(sheets):
        raise FileToolError("The workbook did not read back as written")
    return _save(out_dir, name, ".xlsx", data)


def edit_workbook(ref: str, out_dir, name: str, changes: list[dict], formulas: bool = False, owner: str | None = None) -> dict:
    """Apply {"sheet", "cell", "expect", "value"} to a copy. `expect` is the current content (or formula)."""
    import openpyxl
    data, source = source_bytes(ref, ".xlsx")
    inside = zipfile.ZipFile(io.BytesIO(data)).namelist()
    fragile = sorted({label for prefix, label in _FRAGILE.items() if any(n.startswith(prefix) for n in inside)})
    if fragile:
        raise FileToolError(f"{source} contains {', '.join(fragile)} that could be lost. Edit it in Excel")
    if not changes:
        raise FileToolError("No changes were given")
    book = openpyxl.load_workbook(io.BytesIO(data))
    done = []
    for change in changes:
        if change["sheet"] not in book.sheetnames:
            raise FileToolError(f"{source} has no sheet named {change['sheet']!r}")
        if not re.fullmatch(r"[A-Z]{1,3}[1-9]\d{0,6}", change["cell"]):
            raise FileToolError(f"Not a single cell: {change['cell']!r}")
        cell = book[change["sheet"]][change["cell"]]
        if cell.value != change["expect"]:
            raise FileToolError(f"{change['sheet']}!{change['cell']} contains {cell.value!r}, not {change['expect']!r}")
        _set(cell, change["value"], formulas)
        done.append(dict(change))
    book.calculation.fullCalcOnLoad = True
    result = _bytes(book)
    check = openpyxl.load_workbook(io.BytesIO(result))
    if any(check[c["sheet"]][c["cell"]].value != c["value"] for c in {(c["sheet"], c["cell"]): c for c in done}.values()):
        raise FileToolError("The edited workbook did not read back as written")
    return _save(out_dir, name, ".xlsx", result, owner=owner, source=source, changes=done,
                 note="Totals update when the file is opened in Excel.")


def _set(cell, value, formulas: bool):
    cell.value = value
    if isinstance(value, str) and value.startswith("=") and not formulas:
        cell.data_type = "s"


# ---------------------------------------------------------------- PDF
def merge_pdfs(refs: list[str], out_dir, name: str) -> dict:
    """Combine PDFs in the order given and check that every page kept its text."""
    from pypdf import PdfReader, PdfWriter
    if len(refs) < 2:
        raise FileToolError("Choose at least two PDFs to combine")
    if len(set(refs)) != len(refs):
        raise FileToolError("The same PDF was chosen twice")
    writer, sources, expected = PdfWriter(), [], []
    for ref in refs:
        data, source = source_bytes(ref, ".pdf")
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise FileToolError(f"{source} is password-protected")
        texts = [page.extract_text() or "" for page in reader.pages]
        writer.append(io.BytesIO(data))
        expected += texts
        sources.append({"path": source, "pages": len(texts), "sha256": hashlib.sha256(data).hexdigest()})
    stream = io.BytesIO()
    writer.write(stream)
    data = stream.getvalue()
    if [p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages] != expected:
        raise FileToolError("The combined PDF does not match its sources")
    return _save(out_dir, name, ".pdf", data, pages=len(expected), sources=sources)
