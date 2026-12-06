"""Create, edit and combine files from approved folders. Invented data in a temporary profile."""
import os
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="winston-filetools-"))
os.environ["WINSTON_HOME"] = str(TMP / "home")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import docx  # noqa: E402
import openpyxl  # noqa: E402
from openpyxl.chart import BarChart, Reference  # noqa: E402

from winston import docsearch, filetools as ft  # noqa: E402
from winston.docsearch.catalog import sha256  # noqa: E402
from winston.pdfmini import write_pdf  # noqa: E402

ROOT, OUT = TMP / "files", TMP / "out"
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" — {detail}" if detail else ""), flush=True)


def refused(call):
    try:
        call()
    except ft.FileToolError as e:
        return str(e)
    return ""


def ref(name):
    return docsearch.make_ref("docs", name, sha256(ROOT / name))


def main():
    ROOT.mkdir()
    docsearch.register_root("docs", str(ROOT))
    d = docx.Document()
    p = d.add_paragraph("Dear ")
    p.add_run("Al").bold = True             # the name is split over two formats
    p.add_run("ex Example")
    p.add_run(", thank you.").italic = True
    d.add_paragraph("Levy: R100. Levy due: Friday.")
    d.add_table(1, 1).cell(0, 0).text = "Unit 3"
    d.sections[0].header.paragraphs[0].text = "Draft for Unit 3"
    d.save(ROOT / "letter.docx")
    b = openpyxl.Workbook()
    b.active.title = "Bills"
    for row in (["Unit", "Amount"], ["Unit 3", 100], ["Total", "=SUM(B2:B2)"]):
        b.active.append(row)
    b.save(ROOT / "bills.xlsx")
    chart = BarChart()
    chart.add_data(Reference(b.active, min_col=2, min_row=1, max_row=2))
    b.active.add_chart(chart, "D2")
    b.save(ROOT / "chart.xlsx")
    write_pdf(ROOT / "2021.pdf", [["Year 2021"], ["2021 page two"]])
    write_pdf(ROOT / "2022.pdf", [["Year 2022"]])
    originals = {f.name: f.read_bytes() for f in ROOT.iterdir()}

    made = ft.create_document(OUT, "note.docx", "Meeting note", ["First.", "Second."], [["Item", "Who"], ["Roof", "Sam"]])
    check("word: a new document with a table reads back",
          docx.Document(made["path"]).tables[0].cell(1, 1).text == "Sam" and made["sha256"] == sha256(Path(made["path"])))
    check("files: an existing file is never overwritten",
          "already exists" in refused(lambda: ft.create_document(OUT, "note.docx", "X", ["Y"])))
    check("files: unsafe names are refused", all(refused(lambda n=n: ft.create_document(OUT, n, "X", ["Y"])) for n in (
        "../x.docx", "a/b.docx", "C:x.docx", "con.docx", "x.exe", ".docx", "x.docx ")))

    edited = docx.Document(ft.edit_document(ref("letter.docx"), OUT, "letter 2.docx", [
        {"find": "Alex Example", "replace": "Sam Sample"}, {"find": "Unit 3", "replace": "Unit 4", "count": 2}])["path"])
    runs = edited.paragraphs[0].runs
    check("word: an edit across mixed formatting keeps the formatting",
          edited.paragraphs[0].text == "Dear Sam Sample, thank you." and runs[1].bold and runs[3].italic)
    check("word: tables and headers are included", edited.tables[0].cell(0, 0).text == "Unit 4"
          and edited.sections[0].header.paragraphs[0].text == "Draft for Unit 4")
    check("word: a vague or missing phrase is refused, and nothing is saved",
          "found 2" in refused(lambda: ft.edit_document(ref("letter.docx"), OUT, "v.docx", [{"find": "Levy", "replace": "Fee"}]))
          and "found 0" in refused(lambda: ft.edit_document(ref("letter.docx"), OUT, "v.docx", [{"find": "Zed", "replace": ""}]))
          and not (OUT / "v.docx").exists())

    made = ft.create_workbook(OUT, "list.xlsx", {"A": [["Name", 5], ["=1+1", None]]})
    check("excel: copied text cannot become a formula",
          openpyxl.load_workbook(made["path"])["A"]["A2"].data_type == "s")
    change = {"sheet": "Bills", "cell": "B2", "expect": 100, "value": 120}
    book = openpyxl.load_workbook(ft.edit_workbook(ref("bills.xlsx"), OUT, "bills 2.xlsx", [change])["path"])
    check("excel: one cell changes and formulas stay", book["Bills"]["B2"].value == 120
          and book["Bills"]["B3"].value == "=SUM(B2:B2)")
    check("excel: an unexpected current value is refused",
          "contains 100" in refused(lambda: ft.edit_workbook(ref("bills.xlsx"), OUT, "b.xlsx", [change | {"expect": 99}])))
    check("excel: a workbook with charts is left for Excel",
          "charts" in refused(lambda: ft.edit_workbook(ref("chart.xlsx"), OUT, "c.xlsx", [change])))

    merged = ft.merge_pdfs([ref("2021.pdf"), ref("2022.pdf")], OUT, "both.pdf")
    check("pdf: combined in order with every page", merged["pages"] == 3
          and [s["path"] for s in merged["sources"]] == ["2021.pdf", "2022.pdf"])
    check("files: the originals are unchanged", originals == {f.name: f.read_bytes() for f in ROOT.iterdir()})

    stale = ref("2022.pdf")
    write_pdf(ROOT / "2022.pdf", [["Year 2022 revised"]])
    check("files: a source that changed after it was chosen is refused",
          "changed" in refused(lambda: ft.merge_pdfs([ref("2021.pdf"), stale], OUT, "late.pdf")))
    outside = docsearch.make_ref("docs", "../out/both.pdf", sha256(OUT / "both.pdf"))
    check("files: nothing outside an approved folder can be used",
          "outside" in refused(lambda: ft.merge_pdfs([ref("2021.pdf"), outside], OUT, "x.pdf")))


if __name__ == "__main__":
    main()
    print(f"RESULTS: {sum(RESULTS)}/{len(RESULTS)}")
    sys.exit(0 if all(RESULTS) else 1)
