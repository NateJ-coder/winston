"""Print a document he asked for, on the printer Windows uses. The file is found the way a search finds it and printed as it is.

PDFs and pictures are drawn here; Word and Excel make a PDF first, without saving anything of his. It prints only when it is clear
which file he means, and asks before a long one.
"""
from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path

from .. import docsearch, finder, paths, reach
from .azores import JobError
from .documents import _text

KIND = "print_file"
MOST_PAGES, CLEARLY = 20, 1.3                   # more pages, or a second file nearly as likely, and he is asked
VIRTUAL = ("pdf", "onenote", "xps", "fax")
PICTURES, WORD, EXCEL = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}, {".docx", ".doc", ".rtf"}, {".xlsx", ".xls", ".xlsm"}
WRONG = ((0x80, "it's offline"), (0x10, "it's out of paper"), (0x8, "paper is jammed"), (0x40000, "it's out of ink or toner"), (0x400000, "its door is open"),
         (0x100000, "it needs someone to look at it"), (0x1, "it's paused"), (0x2, "it reports an error"))


def printers() -> list:
    import win32print
    usual = win32print.GetDefaultPrinter() if win32print.EnumPrinters(6, None, 1) else ""
    found = []
    for _, _, name, _ in win32print.EnumPrinters(6, None, 1):
        handle = win32print.OpenPrinter(name)
        try:
            info = win32print.GetPrinter(handle, 2)
        finally:
            win32print.ClosePrinter(handle)
        wrong = next((words for bit, words in WRONG if info["Status"] & bit), "it's switched off or not connected" if info["Attributes"] & 0x400 else "")
        found.append({"name": name, "usual": name == usual, "virtual": any(v in f"{name} {info['pDriverName']}".casefold() for v in VIRTUAL), "ready": not wrong, "says": wrong or "ready"})
    return found


def choose(found: list) -> dict:
    """His usual printer, or the only real one."""
    real = [p for p in found if not p["virtual"]]
    pick = next((p for p in real if p["usual"]), None) or (real[0] if len(real) == 1 else None)
    if pick is None:
        raise JobError("No printer is set up on this PC." if not real else "There's more than one printer here and none is the usual one. Choose one in Windows Settings, under Printers.")
    return pick


def the_one(candidates: list) -> dict | None:
    """The file he means, when nothing else comes close."""
    if not candidates:
        return None
    first, second = candidates[0], candidates[1] if len(candidates) > 1 else None
    return first if second is None or first["score"] >= second["score"] * CLEARLY else None


def as_pdf(path: Path, folder: Path) -> Path:
    """Office itself makes the PDF, from the file opened read-only."""
    import pythoncom
    import win32com.client
    out = folder / "print.pdf"
    pythoncom.CoInitialize()
    try:
        if path.suffix.lower() in WORD:
            app = win32com.client.DispatchEx("Word.Application")
            try:
                app.Visible, app.DisplayAlerts, app.AutomationSecurity = False, 0, 3        # no macros
                document = app.Documents.Open(str(path), ConfirmConversions=False, ReadOnly=True, AddToRecentFiles=False)
                document.ExportAsFixedFormat(str(out), 17)
                document.Close(False)
            finally:
                app.Quit(0)
        else:
            app = win32com.client.DispatchEx("Excel.Application")
            try:
                app.DisplayAlerts, app.AutomationSecurity = False, 3
                book = app.Workbooks.Open(str(path), UpdateLinks=0, ReadOnly=True)
                book.ExportAsFixedFormat(0, str(out))
                book.Close(False)
            finally:
                app.Quit()
    except pythoncom.com_error:
        raise JobError("Office couldn't open that file for printing.") from None
    finally:
        pythoncom.CoUninitialize()
    return out


class Pages:
    """The pages as pictures, one at a time, at the printer's own fineness (300 dots an inch at most)."""

    def __init__(self, path: Path):
        self.document = None
        if path.suffix.lower() == ".pdf":
            import pypdfium2
            try:
                self.document = pypdfium2.PdfDocument(str(path))
                self.count = len(self.document)
            except pypdfium2.PdfiumError:
                raise JobError("I can't open that PDF. It may have a password or be damaged.") from None
        else:
            from PIL import Image
            self.picture = Image.open(path)
            self.count = getattr(self.picture, "n_frames", 1)

    def image(self, n: int, dpi: int):
        if self.document is not None:
            return self.document[n].render(scale=min(dpi, 300) / 72).to_pil().convert("RGB")
        from PIL import ImageOps
        self.picture.seek(n)
        return ImageOps.exif_transpose(self.picture).convert("RGB")

    def close(self):
        (self.document or self.picture).close()


def send(pages: Pages, printer: str, name: str, step=lambda text: None, to_file: str | None = None) -> int:
    """Hands the pages to Windows and returns the number of the print job. A page that lies on its side is turned to fit."""
    import win32con
    import win32ui
    from PIL import ImageWin
    page = win32ui.CreateDC()
    page.CreatePrinterDC(printer)
    try:
        wide, high = page.GetDeviceCaps(win32con.HORZRES), page.GetDeviceCaps(win32con.VERTRES)
        dpi = page.GetDeviceCaps(win32con.LOGPIXELSX)
        job = page.StartDoc(name[:60], to_file) if to_file else page.StartDoc(name[:60])
        try:
            for n in range(pages.count):
                step(f"Printing page {n + 1} of {pages.count}")
                image = pages.image(n, dpi)
                if (image.width > image.height) != (wide > high):
                    image = image.rotate(90, expand=True)
                share = min(wide / image.width, high / image.height)
                size = round(image.width * share), round(image.height * share)
                left, top = (wide - size[0]) // 2, (high - size[1]) // 2
                page.StartPage()
                ImageWin.Dib(image).draw(page.GetHandleOutput(), (left, top, left + size[0], top + size[1]))
                page.EndPage()
            page.EndDoc()
        except BaseException:
            page.AbortDoc()
            raise
        return job if isinstance(job, int) else 0
    finally:
        page.DeleteDC()


def _said(job_id, text, status="completed", **more):
    return {"job_id": job_id, "kind": KIND, "job_status": status, "headline": text, "summary": {"action": KIND, "headline": text, **more}}


def run(job_id, params, ctx):
    query, everything = _text(params, "query", required=True), params.get("everything") is True
    ctx.step("Looking at the printer")
    printer = choose(printers())
    if not printer["ready"]:
        return _said(job_id, f"I haven't printed it. The {printer['name']}: {printer['says']}. Ask me again when that's sorted.", "partial")
    ctx.step("Finding the file")
    if not docsearch.roots():
        raise JobError("No approved folders are registered on this PC")
    report = finder.search(docsearch, query)
    candidates = report["candidates"]
    pick = the_one(candidates)
    if pick is None:
        names = ", or ".join(Path(c["path"]).name for c in candidates)
        return _said(job_id, f"I haven't printed yet. Do you mean {names}?" if names else
                     (f"{why} I haven't printed anything." if (why := reach.cannot_use(report, query)) else "I couldn't find that file, so I haven't printed anything."), "partial", candidates=[c["path"] for c in candidates])
    found = docsearch.retrieve(pick["ref"])
    if found.get("status") != "ok":
        raise JobError(found.get("message") or "That file has changed or gone.")
    path = Path(found["absolute_path"])
    kind = path.suffix.lower()
    if kind not in {".pdf"} | PICTURES | WORD | EXCEL:
        return _said(job_id, f"I can't print a {kind or 'nameless'} file. I can print PDFs, Word, Excel and pictures.", "partial")
    with tempfile.TemporaryDirectory(dir=paths.data_dir(), ignore_cleanup_errors=True) as folder:
        # A copy, checked: what prints is the file that was found, even when somebody saves it meanwhile.
        data = path.read_bytes()
        if found.get("sha256") and hashlib.sha256(data).hexdigest() != found["sha256"]:
            raise JobError("That file has just been changed. Please ask me again.")
        copy = Path(folder) / ("print-me" + kind)
        copy.write_bytes(data)
        if kind in WORD | EXCEL:
            ctx.step("Getting it ready for the printer")
            copy = as_pdf(copy, Path(folder))
        pages = Pages(copy)
        try:
            if pages.count > MOST_PAGES and not everything:
                return _said(job_id, f"{path.name} is {pages.count} pages, so I haven't printed it yet. Say “print all of {path.stem}” if you want all of it.", "partial", pages=pages.count)
            send(pages, printer["name"], path.name, ctx.step)
        finally:
            pages.close()
    return _said(job_id, f"{path.name} is at the {printer['name']}, {pages.count} page{'' if pages.count == 1 else 's'}.", pages=pages.count, path=found.get("path"))
