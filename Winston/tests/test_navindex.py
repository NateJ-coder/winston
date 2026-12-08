"""Offline checks for the read-only navigation index (synthetic folders only)."""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from winston import navindex as nx  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" — {detail}" if detail else ""), flush=True)


def write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def build(base: Path) -> dict:
    lib = base / "OneDrive - Example Co"
    write(lib / "Reports" / "Monthly" / "Report.pdf", "synthetic monthly report")
    write(lib / "Archive" / "Report.pdf", "synthetic archived report, different text")
    write(lib / "Finance" / "Budget.xlsx", "synthetic budget")
    write(lib / "Finance" / "Levies cloud.xlsx", "synthetic online-only placeholder")
    write(lib / "Finance" / "Mystery.docx", "synthetic attribute-less file")
    write(lib / "Locked" / "Secret.txt", "synthetic, folder is made unreadable")
    write(lib / "~$Budget.xlsx", "office lock file")
    write(lib / "Filing Cabinet - Example" / "Minutes" / "AGM Minutes.pdf", "synthetic minutes")
    write(lib / "Personal shortcut" / "holiday.txt", "must never be listed")
    personal = base / "OneDrive"
    write(personal / "private.txt", "consumer OneDrive")
    return {"lib": lib, "cabinet": lib / "Filing Cabinet - Example", "personal": personal}


def snapshot(base: Path) -> dict:
    out = {}
    for dirpath, dirs, files in os.walk(base):
        for fn in files:
            p = Path(dirpath) / fn
            if p.suffix in (".sqlite", ".sqlite-wal", ".sqlite-shm", ".jsonl"):
                continue
            st = p.stat()
            out[str(p.relative_to(base))] = (p.read_bytes(), st.st_mtime_ns, st.st_size)
    return out


def attr_reader(path: str):
    name = Path(path).name.casefold()
    if "mystery" in name:
        return None
    attrs = 0x20
    if Path(path).is_dir():
        attrs = 0x10
    if "cloud" in name:
        attrs |= nx.REPARSE_POINT | nx.RECALL_ON_DATA_ACCESS | nx.OFFLINE
    return attrs


@contextlib.contextmanager
def unreadable(folder: Path):
    real = os.scandir

    def fake(p="."):
        if os.path.normcase(os.path.abspath(p)) == os.path.normcase(str(folder)):
            raise PermissionError(13, "Access is denied")
        return real(p)
    nx.os.scandir = fake
    try:
        yield
    finally:
        nx.os.scandir = real


def main():
    temp = Path(tempfile.mkdtemp(prefix="winston-navindex-"))
    try:
        run(temp)
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    return 1 if failed else 0


def run(temp: Path):
    t = build(temp / "sync")
    db = temp / "nav.sqlite"
    discovered = [
        {"key": "Business1", "path": str(t["lib"]), "library_url": "https://example.invalid/personal/user/Documents/",
         "library_type": "mysite", "personal": False},
        {"key": "abc", "path": str(t["cabinet"]), "library_url": "https://example.invalid/sites/cabinet/Docs/",
         "library_type": "teamsite", "personal": False},
        {"key": "Personal", "path": str(t["personal"]), "library_url": "https://d.docs.live.net",
         "library_type": "personal", "personal": True},
        {"key": "Personal2", "path": str(t["lib"] / "Personal shortcut"), "library_url": "https://d.docs.live.net/x",
         "library_type": "personal", "personal": True},
    ]
    kw = {"db_path": db, "discovered": discovered}
    before = snapshot(temp / "sync")

    # --- approval rules
    try:
        nx.approve_root("home", str(t["personal"]), **kw)
        check("personal OneDrive root is refused", False)
    except nx.NavIndexError:
        check("personal OneDrive root is refused", True)
    for bad in ("a:b", "a/b", "a#b", ""):
        try:
            nx.approve_root(bad, str(t["lib"]), **kw)
            check(f"invalid root name {bad!r} refused", False)
        except nx.NavIndexError:
            check(f"invalid root name {bad!r} refused", True)
    r = nx.approve_root("company", str(t["lib"]), label="Company OneDrive (synthetic)", **kw)
    check("approved root inherits library identity from the sync client",
          nx.list_roots(db_path=db)[0]["library_url"].endswith("/Documents/"), r)

    # --- first scan: cabinet NOT approved, so it is a boundary/gap, not silently merged
    with unreadable(t["lib"] / "Locked"):
        res = nx.refresh(attr_reader=attr_reader, **kw)
    cov = res["roots"][0]
    items = {i["rel"]: i for i in json.loads(json.dumps(
        [nx.lookup("company", rel, db_path=db) for rel in _all_rels(db)]))}
    check("files and folders listed with metadata", cov["files"] == 5 and "Finance/Budget.xlsx" in items, cov)
    b = items["Finance/Budget.xlsx"]
    check("record has size, ISO modified time, kind and extension",
          b["size"] == len("synthetic budget") and b["modified"] and b["kind"] == "file" and b["extension"] == ".xlsx")
    check("folders are recorded as folders", items["Finance"]["kind"] == "folder" and items["Finance"]["size"] is None)
    check("online-only placeholder classified cloud_only", items["Finance/Levies cloud.xlsx"]["availability"] == "cloud_only")
    check("local file classified local", b["availability"] == "local")
    check("missing attributes classified unknown", items["Finance/Mystery.docx"]["availability"] == "unknown")
    check("coverage counts availability", (cov["local"], cov["cloud_only"], cov["unknown"]) == (3, 1, 1), cov)
    check("Office lock files skipped", "~$Budget.xlsx" not in items)
    check("unreadable folder recorded as gap and coverage incomplete",
          cov["folders_unreadable"] == 1 and not cov["complete"] and "Locked/Secret.txt" not in items)
    check("unapproved nested library not walked through the outer root",
          not any(k.startswith("Filing Cabinet - Example/") for k in items))
    check("nested personal OneDrive not walked", not any(k.startswith("Personal shortcut") for k in items))
    gaps = {g["rel"]: g for g in nx.coverage(db_path=db)["roots"][0]["gaps"]}
    check("boundary gaps say why", "not approved" in gaps["Filing Cabinet - Example"]["detail"]
          and "personal" in gaps["Personal shortcut"]["detail"], gaps)
    check("Graph IDs empty until verified", b["drive_id"] is None and b["item_id"] is None and not b["graph_verified"])

    # --- the library also visible through sync: approve it as its own root
    nx.approve_root("cabinet", str(t["cabinet"]), label="Filing Cabinet (synthetic)", **kw)
    res = nx.refresh(attr_reader=attr_reader, **kw)
    by = {x["root"]: x for x in res["roots"]}
    check("nested library indexed once, under its own root",
          nx.lookup("cabinet", "Minutes/AGM Minutes.pdf", db_path=db) is not None
          and nx.lookup("company", "Filing Cabinet - Example/Minutes/AGM Minutes.pdf", db_path=db) is None
          and by["company"]["boundaries"] == 2, by)
    check("complete rescan with no gaps marks root complete", by["cabinet"]["complete"])
    dup = nx.approve_root("cabinet-again", str(t["cabinet"]), **kw)
    check("same library synced twice is marked duplicate", dup["duplicate_of"] == "cabinet", dup)
    res = nx.refresh(roots=["cabinet-again"], attr_reader=attr_reader, **kw)
    check("duplicate root is not listed twice",
          res["roots"][0]["files"] == 0 and nx.lookup("cabinet-again", "Minutes/AGM Minutes.pdf", db_path=db) is None)
    nx.remove_root("cabinet-again", db_path=db)

    # --- same filename in two folders
    found = nx.find("Report.pdf", **{"db_path": db})
    refs = sorted(lead["ref"] for lead in found["leads"])
    check("same-name documents both returned", refs == ["company:Archive/Report.pdf", "company:Reports/Monthly/Report.pdf"], refs)
    check("each same-name lead names its twin",
          all(len(lead["same_name_elsewhere"]) == 1 for lead in found["leads"]))
    check("leads require verification", all(lead["verification_required"] for lead in found["leads"])
          and "lead" in found["caveat"])
    check("find on a folder path narrows by folder",
          [lead["ref"] for lead in nx.find("monthly report", db_path=db)["leads"]][0] == "company:Reports/Monthly/Report.pdf")

    # --- Graph IDs, rename and move
    try:
        nx.record_graph_ids("company", "Finance/Budget.xlsx", "", "item", db_path=db)
        check("Graph IDs need both values", False)
    except nx.NavIndexError:
        check("Graph IDs need both values", True)
    rec = nx.record_graph_ids("company", "Finance/Budget.xlsx", "b!synthetic-drive", "01SYNTHETICITEM", db_path=db)
    check("verified Graph IDs stored", rec["drive_id"] == "b!synthetic-drive" and rec["graph_verified"])
    nx.refresh(attr_reader=attr_reader, **kw)
    check("unchanged item keeps verified Graph IDs", nx.lookup("company", "Finance/Budget.xlsx", db_path=db)["graph_verified"])

    os.rename(t["lib"] / "Finance" / "Budget.xlsx", t["lib"] / "Finance" / "Budget 2026.xlsx")
    os.rename(t["lib"] / "Archive", t["lib"] / "Archive 2025")
    res = nx.refresh(attr_reader=attr_reader, **kw)
    new = nx.lookup("company", "Finance/Budget 2026.xlsx", db_path=db)
    check("renamed file found at new path", new is not None and nx.lookup("company", "Finance/Budget.xlsx", db_path=db)
          .get("moved_to") == "company:Finance/Budget 2026.xlsx")
    check("rename carries Graph IDs but requires re-verification",
          new["item_id"] == "01SYNTHETICITEM" and not new["graph_verified"], new)
    lead = nx.check_lead("company:Finance/Budget.xlsx", db_path=db)
    check("old ref reports the move", lead["status"] == "moved" and lead["moved_to"].endswith("Budget 2026.xlsx"), lead)
    check("folder rename moves its contents", nx.lookup("company", "Archive 2025/Report.pdf", db_path=db) is not None
          and nx.lookup("company", "Archive/Report.pdf", db_path=db).get("moved_to") == "company:Archive 2025/Report.pdf")
    by = {x["root"]: x for x in res["roots"]}
    check("rename counted", by["company"]["renamed"] >= 2, by["company"])

    # --- pre-retrieval check never replaces verification
    lead = nx.check_lead("company:Reports/Monthly/Report.pdf", db_path=db)
    check("unchanged lead reported as indexed, still needs verification",
          lead["status"] == "as_indexed" and "verify" in lead["next_step"], lead)
    write(t["lib"] / "Reports" / "Monthly" / "Report.pdf", "synthetic monthly report, edited and longer")
    check("edited file reported changed since index",
          nx.check_lead("company:Reports/Monthly/Report.pdf", db_path=db)["status"] == "changed_since_index")
    (t["lib"] / "Finance" / "Mystery.docx").unlink()
    check("deleted file reported missing", nx.check_lead("company:Finance/Mystery.docx", db_path=db)["status"] == "missing")
    try:
        nx.resolve_path("company", "../OneDrive/private.txt", db_path=db)
        check("reference cannot escape its root", False)
    except nx.NavIndexError:
        check("reference cannot escape its root", True)

    # --- partial scans keep old entries; missing root is a gap
    res = nx.refresh(roots=["company"], max_items=2, attr_reader=attr_reader, **kw)
    check("item limit marks scan incomplete and keeps prior records",
          not res["roots"][0]["complete"] and nx.lookup("company", "Finance/Budget 2026.xlsx", db_path=db) is not None)
    shutil.move(str(t["cabinet"]), str(temp / "moved-away"))
    res = nx.refresh(roots=["cabinet"], attr_reader=attr_reader, **kw)
    check("unavailable root reported, not emptied",
          not res["roots"][0]["complete"] and nx.lookup("cabinet", "Minutes/AGM Minutes.pdf", db_path=db) is not None)
    shutil.move(str(temp / "moved-away"), str(t["cabinet"]))

    # --- interface: CLI JSON and JSONL export
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = nx.main(["--db", str(db), "find", "budget"])
    out = json.loads(buf.getvalue())
    check("CLI find prints JSON leads", code == 0 and out["leads"][0]["ref"] == "company:Finance/Budget 2026.xlsx")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        nx.main(["--db", str(db), "coverage"])
    cov = json.loads(buf.getvalue())
    check("coverage reports metadata-only and incomplete roots",
          cov["summary"]["content_indexed"] is False and "cabinet" in cov["summary"]["incomplete"], cov["summary"])
    exp = nx.export_jsonl(temp / "export" / "nav.jsonl", db_path=db)
    lines = (temp / "export" / "nav.jsonl").read_text(encoding="utf-8").splitlines()
    check("JSONL export one item per line", exp["items"] == len(lines) > 0 and "ref" in json.loads(lines[0]))

    # --- read-only: nothing the scanner touched changed (edits above were made by the test itself)
    after = snapshot(temp / "sync")
    untouched = {k for k in before if "Report.pdf" not in k and "Budget" not in k and "Mystery" not in k
                 and "Archive" not in k}
    check("source files unchanged by indexing", all(before[k] == after.get(k) for k in untouched),
          [k for k in untouched if before[k] != after.get(k)])


def _all_rels(db):
    conn = nx._connect(db)
    try:
        return [r["rel"] for r in conn.execute("SELECT rel FROM items WHERE root='company'")]
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
