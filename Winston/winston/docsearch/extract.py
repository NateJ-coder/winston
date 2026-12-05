"""Read PDF, DOCX and XLSX into located text units using established libraries.

pypdf (PDF pages), python-docx (paragraphs, tables), openpyxl (sheets, cells,
formulas). Source files are opened read-only and never modified.
"""
from __future__ import annotations

from pathlib import Path

SUPPORTED = {".pdf", ".docx", ".xlsx"}


class Unreadable(Exception):
    def __init__(self, status, detail):
        super().__init__(detail)
        self.status, self.detail = status, detail


def extract(path: Path) -> list[tuple[str, str]]:
    """Return [(location, text)]. Raises Unreadable(status, detail)."""
    ext = path.suffix.lower()
    try:
        if ext == ".pdf":
            return _pdf(path)
        if ext == ".docx":
            return _docx(path)
        if ext == ".xlsx":
            return _xlsx(path)
    except Unreadable:
        raise
    except PermissionError:
        raise Unreadable("unreadable", "file is locked or access was denied")
    except Exception as e:
        raise Unreadable("unreadable", f"{type(e).__name__}: {str(e)[:120]}")
    raise Unreadable("unsupported", f"{ext or 'no extension'} files are not supported yet")


def _pdf(path):
    from pypdf import PdfReader
    reader = PdfReader(str(path))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception:
            raise Unreadable("unreadable", "PDF is password-protected")
    units = []
    for i, page in enumerate(reader.pages, 1):
        text = (page.extract_text() or "").strip()
        if text:
            units.append((f"page {i}", text))
    if not units:
        raise Unreadable("image_only", f"PDF has {len(reader.pages)} page(s) but no text layer (scanned image; needs OCR)")
    return units


def _docx(path):
    import docx
    d = docx.Document(str(path))
    units = []
    title = (d.core_properties.title or "").strip()
    if title:
        units.append(("document title", title))
    for i, p in enumerate(d.paragraphs, 1):
        t = p.text.strip()
        if t:
            units.append((f"paragraph {i}", t))
    for ti, table in enumerate(d.tables, 1):
        for ri, row in enumerate(table.rows, 1):
            cells = [c.text.strip() for c in row.cells]
            t = " | ".join(c for c in cells if c)
            if t:
                units.append((f"table {ti} row {ri}", t))
    for s in d.sections:
        for part, label in ((s.header, "header"), (s.footer, "footer")):
            t = " ".join(p.text.strip() for p in part.paragraphs if p.text.strip())
            if t:
                units.append((label, t))
    if not units:
        raise Unreadable("unreadable", "Word document contains no text")
    return units


def _xlsx(path):
    import openpyxl
    # Formulas (not cached values) explain how numbers were calculated.
    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=False)
    units = []
    try:
        for ws in wb.worksheets:
            for row in ws.iter_rows():
                cells, row_no = [], None
                for c in row:
                    v = getattr(c, "value", None)
                    if v is None or str(v).strip() == "":
                        continue  # read-only mode yields EmptyCell objects without row/coordinate
                    cells.append(f"{c.coordinate}: {v}")
                    row_no = row_no or c.row
                if cells:
                    units.append((f"sheet '{ws.title}' row {row_no}", " | ".join(cells)))
    finally:
        wb.close()
    if not units:
        raise Unreadable("unreadable", "workbook has no cell content")
    return units
