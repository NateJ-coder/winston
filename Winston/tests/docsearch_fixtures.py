"""Synthetic 'work documents' folder for the document search tool.

Every organisation, person and figure is invented. Files are deliberately
messy: misleading names, a wrong-unit decoy, superseded versions, a scanned
image-only PDF, and a useful note whose file name says nothing.
All files get a 2025 modification date so the file date never equals the
year a document is about.
"""
import datetime as dt
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import docx  # noqa: E402
import openpyxl  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from winston.fixtures import _statement  # noqa: E402  (reuse the Azores statement generator)
from winston.pdfmini import write_pdf  # noqa: E402

MTIME = dt.datetime(2025, 3, 10, 9, 30).timestamp()


def _docx(path, paragraphs, title=""):
    d = docx.Document()
    if title:
        d.core_properties.title = title
    for p in paragraphs:
        d.add_paragraph(p)
    d.save(path)


def _billing_book(path, year, superseded=False, label="Genesis COJ"):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Readings"
    rows = []
    if superseded:
        rows.append(["SUPERSEDED - replaced by the revised workbook issued later. Do not use."])
    rows.append([f"{label} - billing period 1 Jan {year} to 31 Dec {year}"])
    rows.append(["Unit", "Opening reading", "Closing reading", "Consumption kWh"])
    first = len(rows) + 1
    for k, (o, c) in enumerate([(1200, 1830), (980, 1415), (2210, 3105)]):
        r = first + k
        rows.append([f"Unit {k + 1}", o, c, f"=C{r}-B{r}"])
    for row in rows:
        ws.append(row)
    b = wb.create_sheet("Bills")
    b.append([f"{label} bills {year} - calculation"])
    b.append(["Unit", "Consumption kWh", "Tariff per kWh", "Energy charge", "Floor area share",
              "Common area charge", "Bill total"])
    tariff = {2022: 0.31, 2023: 0.34}.get(year, 0.27)
    for k, share in enumerate([0.42, 0.25, 0.33]):
        r = 3 + k
        b.append([f"Unit {k + 1}", f"=Readings!D{first + k}", tariff, f"=B{r}*C{r}", share, f"=E{r}*2400",
                  f"=D{r}+F{r}"])
    b.append(["Method", "Energy charge = consumption x tariff; common area costs apportioned by floor area share"])
    wb.save(path)


def build(parent: Path) -> Path:
    root = Path(parent) / "work-documents"
    for sub in ("Financials", "Genesis COJ", "Insurance", "Scans", "Admin"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    fin, gen, ins = root / "Financials", root / "Genesis COJ", root / "Insurance"

    # Financial statements (PDF)
    write_pdf(fin / "Unit 3 Azores - Financial Statements 2022 - FINAL.pdf", _statement(3, 2022, "FINAL", 3))
    write_pdf(fin / "Unit 3 Azores - Financial Statements 2022 - DRAFT v1.pdf",
              _statement(3, 2022, "DRAFT", 3, "Superseded by the FINAL version"))
    write_pdf(fin / "Unit 13 Azores - Financial Statements 2022 - FINAL.pdf", _statement(13, 2022, "FINAL", 2))
    write_pdf(fin / "Unit 3 Azores - Financial Statements 2021 - FINAL.pdf", _statement(3, 2021, "FINAL", 2))
    # Misleading name: says Unit 3, pages are Unit 5
    write_pdf(fin / "Unit 3 Azores accounts 2022 - FINAL (agent copy).pdf", _statement(5, 2022, "FINAL", 2))
    # Misleading name: received in 2022, but these are the 2021 statements
    write_pdf(fin / "Accounts received March 2022.pdf", _statement(3, 2021, "FINAL", 2))
    _docx(fin / "Covering letter - accounts.docx", [
        "Dear owner,",
        "Please find enclosed the financial statements for Unit 3, Azores, for the year 2022.",
        "Kind regards, Managing agent (synthetic)"])

    # Genesis COJ billing
    _billing_book(gen / "Genesis COJ billing 2022.xlsx", 2022)
    _billing_book(gen / "Genesis COJ billing 2023.xlsx", 2023)
    _billing_book(gen / "Genesis COJ billing 2023 v1.xlsx", 2023, superseded=True)
    _billing_book(root / "Admin" / "Copy of budget FINAL FINAL.xlsx", 2021)  # misleading name, 2021 billing
    _docx(root / "Admin" / "Notes from call 14 Feb.docx", [  # useful, uninformative name
        "Call with Sandra Example (synthetic), 14 February",
        "Topic: Genesis COJ recharges",
        "How we calculated the bills for 2022 and 2023: each unit's energy charge is metered consumption "
        "multiplied by the supplier tariff (0.31 per kWh in 2022, 0.34 per kWh in 2023).",
        "Common area costs are apportioned by floor area share (42% / 25% / 33%).",
        "The 2023 workbook was revised after the tariff correction; the first version is superseded."])
    _docx(gen / "Genesis letterhead template.docx", [
        "Genesis COJ", "[Address line]", "[Date]", "Dear [Name],"])

    # Insurance: two plausible certificates
    write_pdf(ins / "Azores buildings insurance certificate.pdf", [[
        "Certificate of insurance - Buildings", "Insured property: Azores (all units)",
        "Policy number: SYN-AZ-4471", "Period of cover: 1 April 2023 to 31 March 2024",
        "Insurer: Example Mutual (synthetic)", "SYNTHETIC DEMO DOCUMENT"]])
    _docx(ins / "Azores insurance cert (renewal).docx", [
        "Certificate of insurance - Buildings", "Insured property: Azores (all units)",
        "Policy number: SYN-AZ-4471", "Period of cover: 1 April 2024 to 31 March 2025",
        "Insurer: Example Mutual (synthetic)", "SYNTHETIC DEMO DOCUMENT"])

    # Image-only scan (no text layer)
    im = Image.new("RGB", (1240, 1754), "white")
    ImageDraw.Draw(im).text((100, 100), "Scanned page - Unit 3 Azores (image only)", fill="black")
    im.save(root / "Scans" / "Scan_0042.pdf")
    (root / "Admin" / "phone list.txt").write_text("synthetic\n", encoding="utf-8")

    for p in root.rglob("*"):
        if p.is_file():
            os.utime(p, (MTIME, MTIME))
    return root


if __name__ == "__main__":
    print(build(Path(sys.argv[1])))
