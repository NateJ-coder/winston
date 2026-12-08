"""Offline Craig file-catalog, evidence and export checks."""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import openpyxl  # noqa: E402
from docx import Document  # noqa: E402
from PIL import Image  # noqa: E402
from winston import fileindex  # noqa: E402


RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" — {detail}" if detail else ""), flush=True)


def build(root):
    doc = root / "Fuzio" / "Genesis BC"
    doc.mkdir(parents=True)
    note = doc / "Genesis 2022 COJ note.docx"
    d = Document()
    d.add_paragraph("Genesis BC paid no COJ levy for 2022.")
    d.add_paragraph("The amount was charged by head office in January 2023.")
    d.save(note)
    wb = doc / "Genesis payments 2022.xlsx"
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Payments"
    sheet.append(["Entity", "Year", "COJ", "Evidence"])
    sheet.append(["Genesis BC", 2022, 0, "No payment recorded"])
    book.save(wb)
    scanned = doc / "Genesis COJ scan 2022.pdf"
    Image.new("RGB", (120, 160), "white").save(scanned, "PDF")
    unsupported = root / "Fuzio" / "Genesis archive.msg"
    unsupported.write_text("Message-store placeholder; metadata only.", encoding="utf-8")
    excluded = root / "Fuzio" / "Apps" / "cache.txt"
    excluded.parent.mkdir(parents=True)
    excluded.write_text("Genesis 2022 COJ hidden application cache", encoding="utf-8")
    personal = root / "CJ Personal" / "private.txt"
    personal.parent.mkdir(parents=True)
    personal.write_text("Genesis personal note", encoding="utf-8")
    return {"note": note, "workbook": wb, "scanned": scanned, "unsupported": unsupported,
            "excluded": excluded, "personal": personal}


def main():
    temp = Path(tempfile.mkdtemp(prefix="winston-fileindex-"))
    build(temp / "roots")
    db = temp / "catalog.sqlite"
    fileindex.register_roots({"craig-fuzio": str(temp / "roots" / "Fuzio")}, db)
    result = fileindex.refresh("win-craig-test", db_path=db)
    con = sqlite3.connect(str(db))
    rows = {r[0]: r for r in con.execute("SELECT rel,status,detail FROM files")}
    check("approved root is indexed from source files", len(rows) == 4 and result["files_seen"] == 4,
          json.dumps(result, sort_keys=True))
    check("excluded Apps tree is not catalogued", all(not key.startswith("Apps/") for key in rows))
    check("unsupported file remains searchable as metadata",
          rows["Genesis archive.msg"][1] == "metadata")
    check("workbook and Word evidence are extracted",
          rows["Genesis BC/Genesis 2022 COJ note.docx"][1] == "ok"
          and rows["Genesis BC/Genesis payments 2022.xlsx"][1] == "ok")
    check("unreadable document is explicit",
          rows["Genesis BC/Genesis COJ scan 2022.pdf"][1] in ("image_only", "unreadable"))
    registry = dict(con.execute("SELECT name,code FROM tool_registry"))
    check("filepath tool is recorded inside the catalog",
          registry[fileindex.TOOL_NAME] == "winston.jobs.files:run_search")
    con.close()

    broad = fileindex.search("What did Genesis BC pay the COJ in 2022?", db_path=db, limit=10)
    paths = [c["path"] for c in broad["candidates"]]
    check("broad question finds note and workbook evidence",
          "Genesis BC/Genesis 2022 COJ note.docx" in paths
          and "Genesis BC/Genesis payments 2022.xlsx" in paths)
    check("path hits do not claim content truth",
          broad["coverage"]["complete"] is False
          and "evidence" in broad["coverage"]["caveat"].casefold()
          and any("No payment recorded" in c["evidence"] for c in broad["candidates"]))
    check("candidates include located evidence units for broader reasoning",
          any(c["evidence_units"] for c in broad["candidates"]
              if c["path"].endswith("Genesis payments 2022.xlsx")))

    narrow = fileindex.search("Genesis BC 2022 COJ", db_path=db, limit=10)
    first = {c["path"]: c for c in narrow["candidates"]}
    check("stable refs use hashes for extracted documents",
          "#sha256=" in first["Genesis BC/Genesis 2022 COJ note.docx"]["ref"])
    again = fileindex.refresh("win-craig-test", db_path=db)
    check("unchanged files are not re-read", again["files_indexed"] == 4 and again["complete"])

    exported = fileindex.export_catalog(temp / "pi-copy.sqlite", db)
    pi = sqlite3.connect(str(temp / "pi-copy.sqlite"))
    check("Pi export is integrity-checked and complete",
          exported["integrity"] == "ok" and pi.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
          and pi.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 4)
    pi.close()

    whole_db = temp / "whole-pc.sqlite"
    drive = temp / "drive"
    (drive / "Users" / "Craig" / "Downloads").mkdir(parents=True)
    identity = drive / "Users" / "Craig" / "Downloads" / "Identity document.png"
    identity.write_bytes(b"not-a-real-image")
    hidden = drive / "Users" / "Craig" / "Downloads" / ".private.pdf"
    hidden.write_bytes(b"metadata")
    app_cache = drive / "Users" / "Craig" / "AppData" / "Local" / "Cache" / "debug.txt"
    app_cache.parent.mkdir(parents=True)
    app_cache.write_text("not a document area", encoding="utf-8")
    fileindex.register_roots({"local-disk-c": str(drive)}, whole_db, scope="whole_pc")
    progress = []
    whole = fileindex.refresh(
        "win-craig-test", db_path=whole_db, extract_content=True,
        progress=lambda state: progress.append(state),
    )
    whole_rows = {}
    with sqlite3.connect(str(whole_db)) as con:
        whole_rows = {row[0]: row[1] for row in con.execute(
            "SELECT rel,sensitivity FROM files WHERE root='local-disk-c'"
        )}
    check("whole-PC scope indexes hidden and application paths as metadata",
          whole["files_seen"] == 3
          and "Users/Craig/Downloads/.private.pdf" in whole_rows
          and "Users/Craig/AppData/Local/Cache/debug.txt" in whole_rows)
    check("whole-PC candidates carry sensitivity classification",
          whole_rows["Users/Craig/Downloads/Identity document.png"] == "sensitive")
    broad_id = fileindex.search("find my ID document somewhere on my PC", db_path=whole_db)
    check("broad ID request expands to identity-document candidates",
          any(c["path"].endswith("Identity document.png") for c in broad_id["candidates"]))
    bound = fileindex.bind_reference(
        "local-disk-c", "Users/Craig/Downloads/Identity document.png", whole_db
    )
    check("metadata-only file can be bound to a hash-verified opening reference",
          "#sha256=" in bound["ref"] and len(bound["sha256"]) == 64)
    check("whole-PC scans report live progress", bool(progress))

    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"RESULTS: {passed}/{len(RESULTS)} PASS")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
