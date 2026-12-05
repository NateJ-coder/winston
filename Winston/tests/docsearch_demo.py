"""End-to-end demonstration of the document search tool on SYNTHETIC files.

Runs the real CLI (python -m winston.docsearch) so the transcript shows exactly
what a user sees. Uses an isolated WINSTON_HOME so personal config is untouched.
Writes TEST-RESULTS-docsearch.txt.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJ = HERE.parent
PY = str(PROJ / ".venv" / "Scripts" / "python.exe")
sys.path.insert(0, str(HERE))
from docsearch_fixtures import _statement, build  # noqa: E402

sys.path.insert(0, str(PROJ))
from winston.pdfmini import write_pdf  # noqa: E402

HOME = Path(tempfile.mkdtemp(prefix="winston-docsearch-"))
ENV = dict(os.environ, WINSTON_HOME=str(HOME), PYTHONIOENCODING="utf-8")
OUT = []
CHECKS = []

Q_CLEAR = "Find the final 2022 financial statements for Unit 3 at Azores."
Q_CONTENT = "Find the files that explain how we calculated the Genesis COJ bills in 2022 and 2023."
Q_AMBIG = "Find the buildings insurance certificate for Azores"
Q_MISSING = "Find the final 2019 financial statements for Unit 3 at Azores."


def log(s=""):
    print(s, flush=True)
    OUT.append(s)


def cli(*args, show=True):
    r = subprocess.run([PY, "-m", "winston.docsearch", *args], cwd=str(PROJ), env=ENV, capture_output=True,
                       text=True, encoding="utf-8")
    if show:
        log("> python -m winston.docsearch " + " ".join(f'"{a}"' if " " in a else a for a in args))
        log(r.stdout.rstrip())
        if r.stderr.strip():
            log("STDERR: " + r.stderr.strip())
    return r


def js(*args):
    return json.loads(cli(*args, "--json", show=False).stdout)


def check(name, ok, detail=""):
    CHECKS.append((name, bool(ok), detail))
    log(f"{'PASS' if ok else 'FAIL'}: {name}" + (f" — {detail}" if detail else ""))


def hashes(root):
    return {p.relative_to(root).as_posix(): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in root.rglob("*") if p.is_file()}


def main():
    fixtures = PROJ / "Test fixtures"
    if fixtures.exists():
        shutil.rmtree(fixtures)
    fixtures.mkdir()
    root = build(fixtures)
    log(f"Synthetic folder: {root}  (isolated config: {HOME})")
    log("Waiting for Windows Search to index the new files (this folder is inside an indexed location)…")
    time.sleep(20)
    before = hashes(root)

    log("\n=== 1. Register the folder under a stable name")
    cli("roots", "add", "work-documents", str(root))

    log("\n=== 2. Search with a clear answer")
    cli("search", Q_CLEAR)
    r = js("search", Q_CLEAR)
    top = r["candidates"][0]
    check("clear: final Unit 3 2022 statements ranked first",
          top["path"].endswith("Unit 3 Azores - Financial Statements 2022 - FINAL.pdf") and r["outcome"] == "match")
    reasons = " ".join(e["reason"] for e in r["excluded"])
    check("clear: Unit 13, Unit 5 decoy, superseded draft and 2021 content ruled out",
          all(k in reasons for k in ("Unit 13", "Unit 5", "superseded", "covers 2021")))
    check("clear: file named 2022 but about 2021 is excluded (content year, not file name or date)",
          any("Accounts received March 2022" in e["path"] and "covers 2021" in e["reason"] for e in r["excluded"]))
    fin = r["folders"][0]
    log(f"(Windows Search state for the folder: {fin['windows_search']})")

    log("\n=== 3. Search that needs content from inside files")
    cli("search", Q_CONTENT)
    r2 = js("search", Q_CONTENT)
    paths = [c["path"] for c in r2["candidates"]]
    check("content: nondescript 'Notes from call 14 Feb.docx' found by its content",
          "Admin/Notes from call 14 Feb.docx" in paths)
    check("content: both billing workbooks found with sheet/cell locations",
          {"Genesis COJ/Genesis COJ billing 2022.xlsx", "Genesis COJ/Genesis COJ billing 2023.xlsx"} <= set(paths)
          and any("cell" in e for c in r2["candidates"] for e in c["evidence"]))
    check("content: superseded 2023 v1 workbook and 2021 'FINAL FINAL' budget excluded",
          not any("v1" in p or "budget" in p for p in paths))
    check("content: cache reused (no documents reread)", r2["folders"][0]["read_now"] == 0,
          f"{r2['folders'][0]['from_cache']} from cache")

    log("\n=== 4. Genuinely ambiguous request")
    cli("search", Q_AMBIG)
    r3 = js("search", Q_AMBIG)
    check("ambiguous: both certificates surfaced with what distinguishes them",
          r3["outcome"] == "ambiguous" and any("period" in d for d in r3.get("distinguish", [])))

    log("\n=== 5. Missing document")
    cli("search", Q_MISSING)
    r4 = js("search", Q_MISSING)
    check("missing (whole folder): reported as PARTIAL because a scanned PDF could not be read",
          r4["outcome"] == "partial_no_match")
    cli("search", Q_MISSING, "--within", "Financials")
    r5 = js("search", Q_MISSING, "--within", "Financials")
    check("missing (Financials only, all readable): genuine NO MATCH", r5["outcome"] == "no_match")

    log("\n=== 6. Retrieve the confirmed match")
    ref = top["ref"]
    cli("retrieve", ref)
    check("retrieve: ok and file exists", js("retrieve", ref)["status"] == "ok")
    after_reads = hashes(root)
    check("sources untouched by search and retrieval (hash + modified time)", after_reads == before,
          f"{len(before)} files compared")

    log("\n=== 7. Change a fixture after searching, then retrieve again")
    target = root / top["path"]
    write_pdf(target, _statement(3, 2022, "FINAL", 3, "Restated after audit adjustment"))
    log(f"(test edits {top['path']} outside the tool)")
    cli("retrieve", ref)
    check("retrieve after change: CHANGED SINCE SEARCH", js("retrieve", ref)["status"] == "changed_since_search")
    r6 = js("search", Q_CLEAR)
    check("search again picks up the change (file reread, new reference verifies)",
          r6["folders"][0]["read_now"] == 1 and js("retrieve", r6["candidates"][0]["ref"])["status"] == "ok")
    ref = r6["candidates"][0]["ref"]

    log("\n=== 8. Move the folder, update only its configured location, repeat")
    new_parent = Path(tempfile.mkdtemp(prefix="moved-"))
    moved = Path(shutil.move(str(root), str(new_parent / "Office docs (moved)")))
    log(f"(moved to {moved})")
    cli("retrieve", ref)
    check("old reference before re-pointing: folder unavailable", js("retrieve", ref)["status"] == "folder_unavailable")
    r7 = js("search", Q_CLEAR)
    check("search before re-pointing: incomplete, not a false 'no match'",
          r7["outcome"] == "partial_no_match" and not r7["folders"][0]["available"])
    cli("roots", "add", "work-documents", str(moved))
    cli("roots", "list")
    results = {}
    for q in (Q_CLEAR, Q_CONTENT, Q_AMBIG):
        cli("search", q)
        results[q] = js("search", q)
    allc = [c for r in results.values() for c in r["candidates"]]
    check("after move: same answers", results[Q_CLEAR]["candidates"][0]["path"].endswith("2022 - FINAL.pdf")
          and "Admin/Notes from call 14 Feb.docx" in [c["path"] for c in results[Q_CONTENT]["candidates"]]
          and results[Q_AMBIG]["outcome"] == "ambiguous")
    check("after move: every returned file exists at the new location",
          all(Path(c["absolute_path"]).is_file() and str(moved) in c["absolute_path"] for c in allc),
          f"{len(allc)} files")
    check("after move: cache reused (relative paths unchanged)",
          results[Q_CLEAR]["folders"][0]["read_now"] == 0, results[Q_CLEAR]["folders"][0]["windows_search"])
    cli("retrieve", ref)
    check("original reference resolves inside the new location", js("retrieve", ref)["status"] == "ok")

    log("\n=== Summary")
    for n, ok, d in CHECKS:
        log(f"{'PASS' if ok else 'FAIL'}  {n}")
    log(json.dumps({"passed": sum(c[1] for c in CHECKS), "total": len(CHECKS)}))
    (PROJ / "TEST-RESULTS-docsearch.txt").write_text("\n".join(OUT), encoding="utf-8")
    shutil.rmtree(new_parent, ignore_errors=True)
    shutil.rmtree(HOME, ignore_errors=True)


if __name__ == "__main__":
    main()
