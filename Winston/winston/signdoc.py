"""Putting his saved signature on a PDF.

Always on a copy, beside the original: "<name> (signed).pdf". The original is never changed. Each use needs his fingerprint
straight before it (signature.release asks Windows Hello every time), the spot is the one he pointed at on the page, and
every use is written down: which document, where the copy went, when, and that he approved it with Windows Hello.

Some documents are not valid with a signature like this in South Africa (the Electronic Communications and Transactions Act
leaves them out): a sale of land or a home, a lease of twenty years or more, a will, a bill of exchange. For those Winston
says so and offers to print it for a pen. The check goes by the words in the name and the first pages, so it can miss one:
the page that shows the document says that he decides.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import time
from pathlib import Path

from . import paths

MOST_BYTES, MOST_PAGES = 60_000_000, 400
INK = (
    ("a sale of land or a home", r"deed of sale|offer to purchase|agreement of sale|sale of (?:immovable|fixed) property|sale of land|alienation of (?:land|immovable)|purchase of (?:immovable|fixed) property"),
    ("a will", r"last will|will and testament|\btestament\b|\bcodicil\b|\btestator\b|\btestatrix\b"),
    ("a lease of twenty years or more", r"notarial(?:ly)? (?:deed of )?lease|long[- ](?:term )?lease|lease[^.]{0,200}?\b(?:[2-9]\d)\s*(?:\(\w[\w -]*\)\s*)?years|(?:twenty|thirty|forty|fifty|ninety[- ]nine)\s*(?:\(\d+\)\s*)?years?[^.]{0,80}lease"),
    ("a bill of exchange", r"bill of exchange|promissory note"),
)


class SignProblem(Exception):
    """Something he can be told in plain words."""


def _open(path):
    import pypdfium2
    path = Path(path)
    if path.suffix.lower() != ".pdf" or not path.is_file():
        raise SignProblem("I can only sign a PDF, and I can't find that one")
    if path.stat().st_size > MOST_BYTES:
        raise SignProblem("That PDF is too big for me to sign")
    try:
        document = pypdfium2.PdfDocument(str(path))
    except pypdfium2.PdfiumError:
        raise SignProblem("I can't open that PDF. It may be locked with a password") from None
    if not 0 < len(document) <= MOST_PAGES:
        document.close()
        raise SignProblem("That PDF has too many pages for me to sign")
    return document


def needs_ink(name: str, text: str) -> str:
    """What kind of document it looks like, if it is one that needs a pen. "" when it doesn't look like one."""
    words = " ".join(f"{name} {text}".lower().replace("_", " ").split())
    return next((kind for kind, pattern in INK if re.search(pattern, words)), "")


def look(path) -> dict:
    """What he is about to sign: its name, how many pages, and whether it looks like one that needs ink."""
    document = _open(path)
    try:
        text = ""
        for at in range(min(3, len(document))):
            page = document[at]
            words = page.get_textpage()
            text += " " + words.get_text_bounded()[:6000]
            words.close()
            page.close()
        return {"name": Path(path).name, "pages": len(document), "ink": needs_ink(Path(path).stem, text)}
    finally:
        document.close()


def page_picture(path, page: int, wide: int = 900) -> bytes:
    """One page as a PNG for him to point at. Made in memory; nothing is written."""
    document = _open(path)
    try:
        if not 0 <= page < len(document):
            raise SignProblem("That page isn't in the document")
        sheet = document[page]
        picture = sheet.render(scale=wide / sheet.get_width()).to_pil().convert("RGB")
        out = io.BytesIO()
        picture.save(out, "PNG")
        return out.getvalue()
    finally:
        document.close()


def copy_name(path) -> Path:
    """Beside the original, never over anything: "<name> (signed).pdf", then "(signed 2)" and so on."""
    path = Path(path)
    for n in range(1, 200):
        out = path.with_name(f"{path.stem} (signed{'' if n == 1 else f' {n}'}).pdf")
        if not out.exists():
            return out
    raise SignProblem("There are too many signed copies of that document already")


def place(path, page: int, x: float, y: float, wide: float, picture: bytes) -> Path:
    """Writes the signed copy. x and y are the top-left corner of the signature and `wide` its width, each as a part of the
    page (0 to 1, from the top left, as he sees it). Returns where the copy is."""
    import pypdfium2
    from PIL import Image

    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (x, y, wide)) or not (0 <= x <= 1 and 0 <= y <= 1 and 0.05 <= wide <= 0.8):
        raise SignProblem("I don't know where on the page you want it")
    try:
        drawn = Image.open(io.BytesIO(picture)).convert("RGBA")
    except Exception:
        raise SignProblem("Your saved signature can't be read") from None
    box = drawn.getbbox()
    if box:
        drawn = drawn.crop(box)                                # no empty margin around the strokes
    document = _open(path)
    try:
        if not isinstance(page, int) or isinstance(page, bool) or not 0 <= page < len(document):
            raise SignProblem("That page isn't in the document")
        sheet = document[page]
        across, down = sheet.get_width(), sheet.get_height()
        width = min(wide, 1 - x) * across
        height = width * drawn.height / drawn.width
        if height > down * 0.4:
            height, width = down * 0.4, down * 0.4 * drawn.width / drawn.height
        left, bottom = x * across, max(0.0, down - y * down - height)
        image = pypdfium2.PdfImage.new(document)
        image.set_bitmap(pypdfium2.PdfBitmap.from_pil(drawn))
        image.set_matrix(pypdfium2.PdfMatrix().scale(width, height).translate(left, bottom))
        sheet.insert_obj(image)
        sheet.gen_content()
        out = copy_name(path)
        part = out.with_name(out.name + ".part")
        document.save(str(part))
    finally:
        document.close()
    part.replace(out)
    return out


def _mark(path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for piece in iter(lambda: file.read(1 << 20), b""):
            digest.update(piece)
    return digest.hexdigest()


class Signer:
    """One signing, start to finish, and the list of every one there has been."""

    def __init__(self, signature, hello, folder=None, clock=time.time):
        self.signature, self.hello, self._folder, self.clock = signature, hello, folder, clock

    @property
    def record(self) -> Path:
        return Path(self._folder or paths.sub("signature")) / "used.jsonl"

    def uses(self, most: int = 20) -> list:
        try:
            lines = self.record.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        out = []
        for line in lines[-most:]:
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
        return out

    def sign(self, path, page, x, y, wide) -> dict:
        """Asks for his fingerprint, signs a copy and writes it down. Nothing is written unless all of it worked."""
        path = Path(path)
        seen = look(path)
        if seen["ink"]:
            raise SignProblem(f"This looks like {seen['ink']}. A signature like mine isn't valid on that: it needs your pen. I can print it for you")
        if not self.signature.saved():
            raise SignProblem("I don't have your signature yet. You can sign on the pen pad in Welcome")
        before = _mark(path)
        picture = self.signature.release(self.hello, f"sign {seen['name']}")        # his fingerprint, every time
        try:
            out = place(path, page, x, y, wide, picture)
        finally:
            del picture
        if _mark(path) != before:                               # never: the original is only read
            out.unlink(missing_ok=True)
            raise SignProblem("The original changed while I was signing, so I stopped and kept nothing")
        entry = {"at": self.clock(), "document": seen["name"], "folder": str(path.parent), "copy": out.name, "page": page + 1,
                 "original_sha256": before, "approved": "Windows Hello, for this document"}
        self.record.parent.mkdir(parents=True, exist_ok=True)
        with open(self.record, "a", encoding="utf-8") as file:
            file.write(json.dumps(entry) + "\n")
        return {"copy": str(out), "name": out.name, "page": page + 1}
