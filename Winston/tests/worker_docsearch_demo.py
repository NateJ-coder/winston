"""Packaged Winston.exe + document search/retrieval jobs, isolated profile.

SIMULATED: the Pi (job queue, result records) and the network link.
REAL: Winston.exe worker, tray process, job store, docsearch over synthetic
files on disk, hashing, retry/backoff, single-instance handling.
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
EXE = PROJ / "App" / "Winston" / "Winston.exe"
HOME = Path(tempfile.mkdtemp(prefix="winston-exe-docs-"))
os.environ.update(WINSTON_HOME=str(HOME), WINSTON_DRAFTS=str(HOME / "drafts"), WINSTON_TEST_API="1",
                  WINSTON_PORT="47820")
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(PROJ))
import openpyxl  # noqa: E402
from docsearch_fixtures import build  # noqa: E402
from drive import call, wait_for  # noqa: E402

from winston import docsearch, winutil  # noqa: E402
from winston.pdfmini import write_pdf  # noqa: E402

GENESIS = "Find the files that explain how we calculated the Genesis COJ bills in 2022 and 2023."
RESULTS = []


def check(step, name, ok, detail="", simulated=False):
    RESULTS.append({"step": step, "check": name, "pass": bool(ok), "detail": detail, "simulated": simulated})
    print(f"{'PASS' if ok else 'FAIL'} [{step}]{' [SIMULATED]' if simulated else ''} {name}"
          + (f" — {detail}" if detail else ""), flush=True)


def submit(kind, params, key):
    return call("demo-submit-job", {"kind": kind, "params": params, "request_key": key})["job_id"]


def job(s, jid):
    return next((j for j in s["jobs"] if j["id"] == jid), None)


def pi_job(s, jid):
    return next((j for j in s["demo"]["jobs"] if j["id"] == jid), None)


def wait_done(jid, timeout=90):
    return wait_for(lambda s: (j := job(s, jid)) and j["status"] in ("completed", "partial", "failed", "rejected")
                    and j["reported"], timeout)


def no_window():
    return not winutil.find_windows()


def main():
    assert not subprocess.run(["powershell", "-NoProfile", "-Command", "Get-Process Winston -EA SilentlyContinue"],
                              capture_output=True, text=True).stdout.strip(), "quit Winston first"
    files = build(HOME / "files")
    docsearch.register_root("work-documents", str(files))  # writes the isolated profile's config.json

    proc = subprocess.Popen([str(EXE)])
    end = time.time() + 30
    while not (HOME / "instance.json").exists() and time.time() < end:
        time.sleep(0.2)
    s = wait_for(lambda s: s["worker"]["code"] == "connected", 40)
    pid = s["pid"]
    opened = bool(wait_for(lambda s: winutil.find_windows(), 20))
    winutil.close_windows()
    time.sleep(2)
    check("setup", "packaged exe started in isolated profile; window then closed, worker still running",
          opened and no_window() and call("status")["pid"] == pid, f"pid {pid}, profile {HOME}")
    check("setup", "folder registry shared with docsearch", "work-documents" in call("status")["roots"])

    # 1 ------------------------------------------------------------ search + retrieve, window closed
    jid = submit("doc_search", {"description": GENESIS, "folder": "work-documents"}, "s1")
    s = wait_done(jid)
    j, pj = job(s, jid), pi_job(s, jid)
    summ = j["result"]["summary"]
    paths = [c["path"] for c in summ["candidates"]]
    check("1", "Genesis COJ search ran with the window closed", no_window() and j["status"] in ("completed", "partial"),
          f"status {j['status']}; {j['result']['headline']}")
    check("1", "result keeps evidence, ruled-out reasons and coverage",
          "Admin/Notes from call 14 Feb.docx" in paths and summ["ruled_out"] and summ["coverage"]["summary"]
          and all(c["why"] for c in summ["candidates"]), summ["coverage"]["summary"])
    check("1", "simulated Pi recorded the same summary", pj["recorded_result"]["result"]["candidates"] == summ["candidates"],
          simulated=True)
    wb = next(c for c in summ["candidates"] if c["path"].endswith(".xlsx"))
    rid = submit("doc_retrieve", {"ref": wb["ref"]}, "r1")
    s = wait_done(rid)
    rs = job(s, rid)["result"]["summary"]
    disk = files / wb["path"]
    real_sha = hashlib.sha256(disk.read_bytes()).hexdigest()
    check("1", "retrieved workbook identity verified",
          rs["retrieval_status"] == "ok" and rs["sha256"] == wb["ref"].split("sha256=")[1] == real_sha
          and rs["size"] == disk.stat().st_size, f"{wb['path']} sha256 {real_sha[:16]}…, {rs['size']} bytes")

    # 2 ------------------------------------------------------------ changed after search
    w = openpyxl.load_workbook(disk)
    w["Bills"]["C3"] = 0.33
    w.save(disk)
    rid2 = submit("doc_retrieve", {"ref": wb["ref"]}, "r2")
    s = wait_done(rid2)
    rs2, pr2 = job(s, rid2)["result"]["summary"], pi_job(s, rid2)["recorded_result"]["result"]
    check("2", "old reference reports changed_since_search", rs2["retrieval_status"] == "changed_since_search",
          f"selected {rs2['selected_sha256'][:12]}… now {rs2['sha256'][:12]}…")
    check("2", "simulated Pi received the changed status", pr2["retrieval_status"] == "changed_since_search",
          simulated=True)

    # 3 ------------------------------------------------------------ incomplete coverage
    for i in range(12):
        write_pdf(files / "Admin" / f"Meter note {i:02d}.pdf", [[f"Meter note {i}", "Synthetic, unrelated"]])
    jid3 = submit("doc_search", {"description": GENESIS, "folder": "work-documents", "max_reads": 5}, "s3")
    s = wait_done(jid3)
    j3, p3 = job(s, jid3), pi_job(s, jid3)["recorded_result"]
    cov = p3["result"]["coverage"]
    check("3", "search with deferred work is PARTIAL", j3["status"] == "partial", j3["result"]["headline"])
    check("3", "simulated Pi received partial status and pending count",
          p3["status"] == "partial" and cov["pending"] == 8 and not cov["complete"],
          f"Pi status={p3['status']}, pending={cov['pending']}, checked={cov['checked']}/{cov['eligible']}, "
          f"unreadable={cov['unreadable']}", simulated=True)

    # 4 ------------------------------------------------------------ link lost after local finish; redelivery
    jid4 = submit("doc_search", {"description": GENESIS, "folder": "work-documents"}, "s4")
    wait_for(lambda s: s["worker"]["current"] and s["worker"]["current"]["id"] == jid4
             and s["worker"]["current"]["step"] == "Prepare result", 60, every=0.1)
    call("demo-link", {"up": False})
    s = wait_for(lambda s: (j := job(s, jid4)) and j["status"] in ("completed", "partial"), 30)
    s = wait_for(lambda s: s["worker"]["code"] == "reconnecting", 20)
    j4 = job(s, jid4)
    check("4", "job finished locally while link down; result held",
          not j4["reported"] and "recorded_result" not in pi_job(s, jid4),
          f"local status {j4['status']}, reported={j4['reported']}", simulated=True)
    call("demo-link", {"up": True})
    s = wait_for(lambda s: job(s, jid4)["reported"] and s["worker"]["code"] == "connected", 90)
    first = pi_job(s, jid4)["recorded_result"]
    check("4", "after restore the held result was delivered", first["status"] == j4["status"], simulated=True)
    call("demo-redeliver", {"job_id": jid4})
    s = wait_for(lambda s: job(s, jid4)["deliveries"] >= 2 and job(s, jid4)["reported"]
                 and pi_job(s, jid4).get("duplicate_reports", 0) >= 1, 30)
    pj4 = pi_job(s, jid4)
    store_rows = [j for j in call("status")["jobs"] if j["id"] == jid4]
    ev = [e["text"] for e in s["events"] if jid4 in e["text"] and "delivered again" in e["text"]]
    check("4", "same job ID redelivered: not rerun, one local record",
          len(store_rows) == 1 and store_rows[0]["deliveries"] == 2 and ev, ev[0] if ev else "")
    check("4", "simulated Pi holds one recorded result; duplicate report ignored",
          pj4["recorded_result"] == first and pj4["duplicate_reports"] == 1 and pj4["state"] == "done",
          f"duplicate_reports={pj4['duplicate_reports']}", simulated=True)

    # Azores draft still works in the rebuilt exe
    call("create-sample", {"path": str(HOME)})
    az = call("demo-submit")["job_id"]
    s = wait_done(az)
    r = job(s, az)["result"]
    check("azores", "Unit 3 Azores draft still completes", job(s, az)["status"] == "completed"
          and r["attachment"]["pages"] == 5 and Path(r["draft_file"]).is_file(), r["draft_file"])
    check("all", "window stayed closed throughout", no_window())

    call("quit")
    proc.wait(timeout=20)
    check("all", "Quit stops the worker", proc.returncode == 0)
    out = PROJ / "TEST-RESULTS-worker-docsearch.json"
    out.write_text(json.dumps({"exe": str(EXE), "profile": str(HOME), "results": RESULTS}, indent=1), encoding="utf-8")
    print(json.dumps({"passed": sum(x["pass"] for x in RESULTS), "total": len(RESULTS)}))


if __name__ == "__main__":
    main()
