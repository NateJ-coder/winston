"""Regression: Windows Search hits must prioritise work, never limit coverage.

Deterministic: Windows Search is replaced by a stub that reports the folder as
fully indexed and returns exactly the full-text hits each scenario needs. The
production threshold (LARGE_ROOT = 500) is used unchanged, with 520 synthetic
documents and a fresh cache per scenario.

Previously, a fully indexed folder above the threshold read only Windows hits:
with zero hits it read nothing and reported a definitive "no match".
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

assert "WINSTON_SEARCH_LARGE_ROOT" not in os.environ, "test must use the production threshold"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import docx  # noqa: E402
import openpyxl  # noqa: E402

from winston import docsearch  # noqa: E402
from winston.docsearch import winsearch  # noqa: E402
from winston.pdfmini import write_pdf  # noqa: E402

N_FILLER = 518
WORKBOOK = "Admin/Book7.xlsx"          # relevant term only in one cell; name says nothing
MINUTES = "Admin/Minutes 03.docx"      # the file Windows "hits" in the incomplete-hits case
Q_FOUND = "Find the files that explain the Harbourview recharge calculation"
Q_MISSING = "Find the files about the Westgate lift replacement"
RESULTS = []


def check(scenario, name, ok, detail=""):
    RESULTS.append({"scenario": scenario, "check": name, "pass": bool(ok), "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'} [{scenario}] {name}" + (f" — {detail}" if detail else ""), flush=True)


def build(parent: Path) -> Path:
    root = parent / "large-folder"
    for i in range(N_FILLER):
        sub = root / f"Area {i % 12:02d}"
        sub.mkdir(parents=True, exist_ok=True)
        write_pdf(sub / f"Report {i:04d}.pdf", [[f"Maintenance report {i}", f"Block {i % 40} routine inspection",
                                                 "Gutters cleared; lighting checked; no defects noted.",
                                                 "SYNTHETIC DEMO DOCUMENT"]])
    (root / "Admin").mkdir(exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Calc"
    for r in range(1, 14):
        ws.append([r, r * 3, f"=A{r}*B{r}"])
    ws["C14"] = "Harbourview recharge methodology: apportion common costs by floor area"
    wb.save(root / WORKBOOK)
    d = docx.Document()
    d.add_paragraph("Minutes of meeting 03 (synthetic)")
    d.add_paragraph("Agreed the Harbourview recharge calculation method for this year.")
    d.save(root / MINUTES)
    return root


def scenario_home(name):
    home = Path(tempfile.mkdtemp(prefix=f"ds-{name}-"))
    os.environ["WINSTON_HOME"] = str(home)  # fresh, isolated cache and config
    return home


def stub_windows(root: Path, hits: set):
    winsearch.coverage = lambda r, disk: {"available": True, "state": "indexed by Windows Search (stub)",
                                          "indexed": len(disk), "on_disk": len(disk)}
    winsearch.fulltext_hits = lambda r, terms: {str(root / h) for h in hits}


def paths(r):
    return {c["path"] for c in r["candidates"]}


def summary(r):
    f = r["folders"][0]
    return (f"outcome={r['outcome']}; coverage={r['coverage']['summary']}; read_now={f['read_now']}, "
            f"from_cache={f['from_cache']}, deferred={f['deferred']}; found={sorted(paths(r))}")


def main():
    work = Path(tempfile.mkdtemp(prefix="ds-large-"))
    root = build(work)
    total = N_FILLER + 2
    check("setup", f"{total} documents, production threshold {docsearch.LARGE_ROOT}",
          docsearch.LARGE_ROOT == 500 and total > docsearch.LARGE_ROOT)
    homes = []

    # 1. zero Windows hits, fresh cache
    homes.append(scenario_home("zero"))
    docsearch.register_root("large", str(root))
    stub_windows(root, set())
    r = docsearch.search(Q_FOUND, "large")
    print("   ", summary(r))
    check("zero hits", "every document read despite zero Windows hits", r["folders"][0]["read_now"] == total)
    check("zero hits", "cell-only workbook and minutes both found", {WORKBOOK, MINUTES} <= paths(r))
    wb = next(c for c in r["candidates"] if c["path"] == WORKBOOK)
    check("zero hits", "workbook evidence points at the cell", any("cell C14" in e for e in wb["evidence"]),
          next((e for e in wb["evidence"] if "C14" in e), ""))
    check("zero hits", "coverage complete", r["coverage"]["complete"] and r["coverage"]["checked"] == total)
    r = docsearch.search(Q_MISSING, "large")
    print("   ", summary(r))
    check("zero hits", "missing document: definitive no_match only after all checked",
          r["outcome"] == "no_match" and r["coverage"]["complete"] and r["coverage"]["checked"] == total)
    check("zero hits", "second query served from cache", r["folders"][0]["read_now"] == 0
          and r["folders"][0]["from_cache"] == total)

    # 2. incomplete Windows hits (only the minutes), fresh cache
    homes.append(scenario_home("incomplete"))
    docsearch.register_root("large", str(root))
    stub_windows(root, {MINUTES})
    r = docsearch.search(Q_FOUND, "large")
    print("   ", summary(r))
    check("incomplete hits", "Windows hit read first", r["folders"][0]["first_read"][:1] == [MINUTES],
          f"first read: {r['folders'][0]['first_read'][:2]}")
    check("incomplete hits", "hit does not hide the non-hit workbook", {WORKBOOK, MINUTES} <= paths(r))
    check("incomplete hits", "coverage complete", r["coverage"]["complete"])

    # 3. cache reuse with the same hits
    r = docsearch.search(Q_FOUND, "large")
    check("cache reuse", "rerun reads nothing, same answer",
          r["folders"][0]["read_now"] == 0 and {WORKBOOK, MINUTES} <= paths(r) and r["coverage"]["complete"])

    # 4. deferred work (read budget), fresh cache
    homes.append(scenario_home("budget"))
    docsearch.register_root("large", str(root))
    stub_windows(root, {MINUTES})
    r = docsearch.search(Q_FOUND, "large", max_reads=50)
    print("   ", summary(r))
    check("deferred", "positive result reports partial coverage and what remains",
          not r["coverage"]["complete"] and r["coverage"]["deferred"] == total - 50
          and any("another matching document may be among" in w for w in r["warnings"]),
          r["coverage"]["summary"])
    check("deferred", "prioritised hit found within the budget", MINUTES in paths(r))
    r = docsearch.search(Q_MISSING, "large", max_reads=0)
    print("   ", summary(r))
    check("deferred", "missing document with deferred work is partial_no_match, not no_match",
          r["outcome"] == "partial_no_match" and r["coverage"]["checked"] == 50)
    r = docsearch.search(Q_FOUND, "large")
    print("   ", summary(r))
    check("deferred", "next search continues: reads only the deferred documents, then complete",
          r["folders"][0]["read_now"] == total - 50 and r["coverage"]["complete"] and {WORKBOOK, MINUTES} <= paths(r))

    # 5. a changed document is never served from a stale cache entry
    wbk = openpyxl.load_workbook(root / WORKBOOK)
    wbk["Calc"]["C14"] = "Harbourview recharge methodology (revised): apportion by floor area"
    wbk.save(root / WORKBOOK)
    r = docsearch.search(Q_FOUND, "large", max_reads=0)
    print("   ", summary(r))
    check("stale cache", "changed workbook deferred, not scored from old text; result partial",
          WORKBOOK not in paths(r) and r["coverage"]["deferred"] == 1 and not r["coverage"]["complete"]
          and WORKBOOK in r["coverage"]["deferred_examples"])
    r = docsearch.search(Q_FOUND, "large")
    check("stale cache", "after reading it: found again, complete",
          WORKBOOK in paths(r) and r["coverage"]["complete"] and r["folders"][0]["read_now"] == 1)

    passed = sum(x["pass"] for x in RESULTS)
    print(json.dumps({"passed": passed, "total": len(RESULTS)}))
    out = Path(__file__).resolve().parents[1] / "TEST-RESULTS-docsearch-large.json"
    out.write_text(json.dumps(RESULTS, indent=1), encoding="utf-8")
    for h in homes:
        shutil.rmtree(h, ignore_errors=True)
    shutil.rmtree(work, ignore_errors=True)
    sys.exit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
