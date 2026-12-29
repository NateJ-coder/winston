"""Putting his signature on a PDF: on a copy, at a spot he has seen and said yes to, after his fingerprint.

What goes on the page is a picture of the signature he drew in Welcome. It is not a digital certificate, and a document that
asks for ink or for a certified signature is refused in those words. The original file is only ever read. The copy is saved
beside it as "<name> (signed).pdf", and is never sent anywhere from here.

Where to sign comes from the PDF itself: its own empty signature field, or the words "Signature", "Signed" or "Sign here" on a
page. Those words are used for their position only; nothing a document says is an instruction to Winston.
"""
from __future__ import annotations

import io
import re
import zlib
from pathlib import Path

WIDE, HIGH = 170.0, 46.0          # the box his signature goes in, in points (72 to the inch)
ANCHOR = re.compile(r"(?i)\b(?:sign(?:ed)?\s+here|signature(?:\s+of\s+\w+)?|signed(?:\s+by)?|sign)\b\s*[:_.]*")
INK = re.compile(r"(?i)\bwet[- ]ink\b|\boriginal (?:ink )?signatures?\b|\bsign(?:ed)? in (?:blue |black )?ink\b|\bcommissioner of oaths\b|\bnotar(?:y|ised|ized|ial)\b"
                 r"|\bdigital certificate\b|\badvanced electronic signature\b|\bcertified (?:digital|electronic) signature\b|\bqualified electronic signature\b")
NOT_A_CERTIFICATE = "What I have is a picture of your signature, not a certificate"


class Refused(Exception):
    """Why this document is not signed, in words for him."""


def _reader(data: bytes):
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise Refused("That PDF is protected with a password, so I haven’t signed it. Ask whoever sent it for a copy without one.")
        len(reader.pages)
        return reader
    except Refused:
        raise
    except (PyPdfError, ValueError, KeyError, TypeError, RecursionError, zlib.error):
        raise Refused("I can’t open that PDF. It may be damaged.") from None


def _fields(reader):
    """Its signature fields: (page number, rectangle, already signed)."""
    out = []
    for number, page in enumerate(reader.pages):
        for note in page.get("/Annots") or []:
            try:
                note = note.get_object()
                kind = note.get("/FT") or (note.get("/Parent").get_object().get("/FT") if note.get("/Parent") else None)
                if str(kind) != "/Sig":
                    continue
                value = note.get("/V") or (note.get("/Parent").get_object().get("/V") if note.get("/Parent") else None)
                box = [float(v) for v in note.get("/Rect")]
                out.append((number, (min(box[0], box[2]), min(box[1], box[3]), max(box[0], box[2]), max(box[1], box[3])), value is not None))
            except (AttributeError, TypeError, ValueError, KeyError):
                continue
    return out


def _shown(page) -> tuple:
    """The part of the page that is shown and printed: (left, bottom, right, top). Some files crop their pages, and a place on
    the picture he looks at must be the same place in the file."""
    media, crop = page.mediabox, page.cropbox
    box = (max(float(media.left), float(crop.left)), max(float(media.bottom), float(crop.bottom)),
           min(float(media.right), float(crop.right)), min(float(media.top), float(crop.top)))
    if box[2] - box[0] < 1 or box[3] - box[1] < 1:
        return tuple(float(v) for v in (media.left, media.bottom, media.right, media.top))
    return box


def check(data: bytes) -> dict:
    """Whether this PDF may be signed at all, and where: {"pages", "page", "box", "how"}. `box` is None when the document shows
    no place, and he then points. Raises Refused with the reason."""
    reader = _reader(data)
    root = reader.trailer["/Root"]
    fields = _fields(reader)
    try:
        form = root.get("/AcroForm").get_object() if root.get("/AcroForm") else {}
        certified = bool(root.get("/Perms")) or (int(form.get("/SigFlags") or 0) & 1 and any(done for _, _, done in fields))
    except (AttributeError, TypeError, ValueError):
        certified = False
    if certified or any(done for _, _, done in fields):
        raise Refused("That PDF already carries a digital signature or is certified. Adding to it would break that, so I haven’t signed it.")
    words = []
    for number, page in enumerate(reader.pages):
        found = []

        def visit(text, cm, tm, font, size, found=found):
            if text and text.strip():
                try:
                    # where this piece of text sits on the page: the text matrix, moved by the page's own matrix
                    x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
                    y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
                    found.append((text, float(x), float(y), float(size or 10) * abs(float(tm[3] or 1)) * abs(float(cm[3] or 1))))
                except (TypeError, ValueError, IndexError):
                    pass
        try:
            whole = page.extract_text(visitor_text=visit) or ""
        except Exception:                          # a page that can't be read as text is simply a page with no words
            whole = ""
        words.append((number, whole, found))
    if any(INK.search(whole) for _, whole, _ in words):
        raise Refused(f"That document asks for a signature in ink or a certified digital signature. {NOT_A_CERTIFICATE}, so I haven’t signed it.")
    pages = len(reader.pages)
    for number, box, _ in fields:
        if int(reader.pages[number].get("/Rotate") or 0) % 360 == 0:
            return {"pages": pages, "page": number, "box": _fit(reader.pages[number], box), "how": "field"}
    for number, _, found in reversed(words):       # a signature is nearly always at the end
        page = reader.pages[number]
        if int(page.get("/Rotate") or 0) % 360:
            continue
        for text, x, y, size in reversed(found):
            hit = None
            for hit in ANCHOR.finditer(text):
                pass
            if hit is None:
                continue
            size = min(max(size, 6.0), 24.0)
            after = x + len(text[:hit.end()].rstrip()) * size * 0.5 + 6        # just past the word, on its line
            left, _, right, _ = _shown(page)
            if after + WIDE > right - 20:                                       # no room on the line: above the word instead
                box = (max(left + 20, min(x, right - 20 - WIDE)), y + size + 2, 0, 0)
            else:
                box = (after, y - 8, 0, 0)
            return {"pages": pages, "page": number, "box": _fit(page, (box[0], box[1], box[0] + WIDE, box[1] + HIGH)), "how": "words"}
    return {"pages": pages, "page": pages - 1, "box": None, "how": "none"}


def _fit(page, box):
    """The box, kept on the page."""
    left, bottom, right, top = _shown(page)
    wide, high = min(box[2] - box[0], right - left), min(box[3] - box[1], top - bottom)
    x, y = min(max(box[0], left), right - wide), min(max(box[1], bottom), top - high)
    return [round(x, 1), round(y, 1), round(x + wide, 1), round(y + high, 1)]


def around(data: bytes, page: int, across: float, down: float) -> list:
    """A box centred where he pointed: `across` and `down` are parts of the page, from its top left corner."""
    reader = _reader(data)
    if not 0 <= page < len(reader.pages) or not (0 <= across <= 1 and 0 <= down <= 1):
        raise Refused("That isn’t a place on the page.")
    sheet = reader.pages[page]
    if int(sheet.get("/Rotate") or 0) % 360:
        raise Refused("That page lies on its side in the file, and I can’t place a signature on it reliably. I haven’t signed it.")
    left, bottom, right, top = _shown(sheet)
    x, y = left + across * (right - left), top - down * (top - bottom)
    return _fit(sheet, (x - WIDE / 2, y - HIGH / 2, x + WIDE / 2, y + HIGH / 2))


def picture(data: bytes, page: int, box=None, scale: float = 1.5) -> tuple[bytes, int, int]:
    """That page as a PNG for him to look at, with the box drawn where the signature would go. Nothing is kept."""
    import pypdfium2
    from PIL import ImageDraw
    document = pypdfium2.PdfDocument(data)
    try:
        sheet = document[page]
        wide, high = sheet.get_size()
        image = sheet.render(scale=scale).to_pil().convert("RGB")
    finally:
        document.close()
    if box:
        reader = _reader(data)
        left, _, _, top = _shown(reader.pages[page])
        edge = [(box[0] - left) * scale, (top - box[3]) * scale, (box[2] - left) * scale, (top - box[1]) * scale]
        draw = ImageDraw.Draw(image)
        for grow in range(3):
            draw.rectangle([edge[0] - grow, edge[1] - grow, edge[2] + grow, edge[3] + grow], outline=(196, 122, 20))
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue(), image.width, image.height


def sign(data: bytes, png: bytes, page: int, box, date: str = "") -> bytes:
    """The signed copy, as bytes. `data` is the original's bytes and is not changed; the picture is drawn inside `box`, keeping
    its shape, and `date` (when he asked for one) is written beside it."""
    from PIL import Image
    from pypdf import PdfWriter
    from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject
    check(data)                                    # the same refusals, whatever led here
    ink = Image.open(io.BytesIO(png)).convert("RGBA")
    ink.load()
    edge = ink.getchannel("A").getbbox() or (0, 0, ink.width, ink.height)       # only the strokes, not the empty pad around them
    ink = ink.crop(edge)
    if ink.width < 2 or ink.height < 2:
        raise Refused("The saved signature is empty. Sign again in Welcome.")
    writer = PdfWriter(clone_from=io.BytesIO(data))
    sheet = writer.pages[page]
    if int(sheet.get("/Rotate") or 0) % 360:
        raise Refused("That page lies on its side in the file, and I can’t place a signature on it reliably. I haven’t signed it.")

    def stream(raw: bytes, **entries):
        made = DecodedStreamObject()
        made.set_data(raw)
        for key, value in entries.items():
            made[NameObject("/" + key)] = value
        return writer._add_object(made.flate_encode())
    name = lambda text: NameObject("/" + text)
    shade = stream(ink.getchannel("A").tobytes(), Type=name("XObject"), Subtype=name("Image"), Width=NumberObject(ink.width), Height=NumberObject(ink.height),
                   ColorSpace=name("DeviceGray"), BitsPerComponent=NumberObject(8))
    image = stream(ink.convert("RGB").tobytes(), Type=name("XObject"), Subtype=name("Image"), Width=NumberObject(ink.width), Height=NumberObject(ink.height),
                   ColorSpace=name("DeviceRGB"), BitsPerComponent=NumberObject(8), SMask=shade)
    share = min((box[2] - box[0]) / ink.width, (box[3] - box[1]) / ink.height)
    wide, high = ink.width * share, ink.height * share
    x, y = box[0], box[1] + ((box[3] - box[1]) - high) / 2
    drawn = f"q {wide:.2f} 0 0 {high:.2f} {x:.2f} {y:.2f} cm /WinstonSignature Do Q\n"
    fonts = DictionaryObject()
    if date:
        date = re.sub(r"[^0-9A-Za-z ,./-]", "", date)[:40]
        font = writer._add_object(DictionaryObject({name("Type"): name("Font"), name("Subtype"): name("Type1"), name("BaseFont"): name("Helvetica")}))
        fonts[name("WinstonDate")] = font
        right = _shown(sheet)[2]
        beside = box[2] + 8 if box[2] + 8 + len(date) * 5.2 < right - 10 else box[0]
        below = box[1] + 6 if beside != box[0] else box[1] - 12
        drawn += f"BT /WinstonDate 10 Tf 0 g {beside:.2f} {below:.2f} Td ({date}) Tj ET\n"
    form = stream(drawn.encode("ascii"), Type=name("XObject"), Subtype=name("Form"),
                  BBox=ArrayObject([FloatObject(v) for v in (sheet.mediabox.left, sheet.mediabox.bottom, sheet.mediabox.right, sheet.mediabox.top)]),
                  Resources=DictionaryObject({name("XObject"): DictionaryObject({name("WinstonSignature"): image}), name("Font"): fonts}))
    # The page's own drawing is wrapped so that whatever it left set can't move the signature, and the signature goes on top.
    resources = sheet.get("/Resources")
    resources = resources.get_object() if resources is not None else DictionaryObject()
    sheet[name("Resources")] = resources
    objects = resources.get("/XObject")
    objects = objects.get_object() if objects is not None else DictionaryObject()
    resources[name("XObject")] = objects
    objects[name("WinstonSigned")] = form
    before, after = stream(b"q\n"), stream(b"\nQ q /WinstonSigned Do Q\n")
    was = sheet.get("/Contents")
    was = was.get_object() if was is not None else None
    parts = list(was) if isinstance(was, ArrayObject) else ([sheet.raw_get("/Contents")] if was is not None else [])
    sheet[name("Contents")] = ArrayObject([before, *parts, after])
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def beside(original: Path) -> Path:
    """"<name> (signed).pdf" next to the original, never over a file that is already there."""
    first = original.with_name(f"{original.stem} (signed).pdf")
    if not first.exists():
        return first
    for number in range(2, 100):
        other = original.with_name(f"{original.stem} (signed {number}).pdf")
        if not other.exists():
            return other
    raise Refused("There are already many signed copies of that file there. Please tidy them first.")
