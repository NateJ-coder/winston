"""Small PDFs made up for the signing tests, with pypdf alone."""
from __future__ import annotations

import io

from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject, TextStringObject


def n(text):
    return NameObject("/" + text)


def pdf(pages, field=None, signed=False, password="", rotate=0) -> bytes:
    """`pages` is a list of pages, each a list of (x, y, text). `field` is (page, [x0, y0, x1, y1]) for a signature field."""
    writer = PdfWriter()
    font = writer._add_object(DictionaryObject({n("Type"): n("Font"), n("Subtype"): n("Type1"), n("BaseFont"): n("Helvetica")}))
    for lines in pages:
        page = writer.add_blank_page(595, 842)
        drawn = DecodedStreamObject()
        drawn.set_data("".join(f"BT /F1 11 Tf {x} {y} Td ({text}) Tj ET\n" for x, y, text in lines).encode("latin-1"))
        page[n("Contents")] = writer._add_object(drawn)
        page[n("Resources")] = DictionaryObject({n("Font"): DictionaryObject({n("F1"): font})})
        if rotate:
            page[n("Rotate")] = NumberObject(rotate)
    if field:
        number, box = field
        widget = DictionaryObject({n("Type"): n("Annot"), n("Subtype"): n("Widget"), n("FT"): n("Sig"), n("T"): TextStringObject("Signature1"),
                                   n("Rect"): ArrayObject([FloatObject(v) for v in box]), n("F"): NumberObject(4)})
        if signed:
            widget[n("V")] = DictionaryObject({n("Type"): n("Sig"), n("Filter"): n("Adobe.PPKLite")})
        ref = writer._add_object(widget)
        writer.pages[number][n("Annots")] = ArrayObject([ref])
        writer._root_object[n("AcroForm")] = DictionaryObject({n("Fields"): ArrayObject([ref]), n("SigFlags"): NumberObject(3 if signed else 0)})
    if password:
        writer.encrypt(password)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def signature_png(wide=300, high=120) -> bytes:
    """A made-up signature: a dark scribble on a clear background, as the pen pad gives."""
    from PIL import Image, ImageDraw
    image = Image.new("RGBA", (wide, high), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.line([(40, 80), (90, 30), (130, 90), (180, 40), (250, 70)], fill=(20, 20, 60, 255), width=5)
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()
