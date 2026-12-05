"""Lifecycle demonstration against the BUILT app (App\\Winston\\Winston.exe), real user profile.

Demo mode: the Pi, its job queue and the network link are SIMULATED. The
window, tray worker, single-instance handling, local job store, folder
handling, PDF/email work and drafts on disk are real.

WINSTON_TEST_API=1 is set only so this script can hand folder paths to the
API instead of clicking the native folder picker.
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJ = HERE.parent
EXE = PROJ / "App" / "Winston" / "Winston.exe"
SAMPLES = PROJ / "Demo samples"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(PROJ))
from drive import call, wait_for  # noqa: E402
from winston import winutil  # noqa: E402

results = []
REPORT = PROJ / "TEST-RESULTS-lifecycle.json"


def check(area, name, ok, detail="", simulated=False):
    results.append({"area": area, "check": name, "pass": bool(ok), "detail": detail, "simulated": simulated})
    tag = "SIMULATED " if simulated else ""
    print(f"{'PASS' if ok else 'FAIL'} [{tag}{area}] {name}" + (f" — {detail}" if detail else ""), flush=True)


def ps(name="Winston"):
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          f"(Get-Process {name} -ErrorAction SilentlyContinue).Id -join ','"],
                         capture_output=True, text=True).stdout.strip()
    return [int(x) for x in out.split(",") if x]


def launch():
    env = dict(os.environ, WINSTON_TEST_API="1")
    return subprocess.Popen([str(EXE)], env=env)


def wait_window(present=True, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        if bool(winutil.find_windows()) == present:
            return True
        time.sleep(0.3)
    return False


def job(s, jid):
    return next((j for j in s["jobs"] if j["id"] == jid), None)


def drafts_for(jid):
    d = Path(os.environ.get("WINSTON_DRAFTS") or Path(os.environ["USERPROFILE"]) / "Documents" / "Winston Drafts") / jid
    return sorted(p.name for p in d.glob("*.eml")) if d.exists() else []


def main():
    assert not ps(), "Winston is already running; quit it first"
    if SAMPLES.exists():
        shutil.rmtree(SAMPLES)
    SAMPLES.mkdir()

    # ---------------------------------------------------------- 1 launch
    p1 = launch()
    ok = wait_window(True)
    s = wait_for(lambda s: s["worker"]["code"] == "connected", 30)
    pid = s["pid"]
    check("Launch", "double-click starts one worker and opens the window", ok and ps() == [pid],
          f"worker pid {pid}, window open={ok}")
    check("Launch", "runs as the signed-in user", s["user"] == os.environ["USERNAME"], s["user"])
    check("Launch", "demo mode clearly labelled", s["mode"] == "demo" and s["worker"]["simulated"],
          "banner + 'Simulated ·' state prefix", simulated=True)

    call("demo-reset")
    call("create-sample", {"path": str(SAMPLES)})
    root = call("status")["roots"]["sample"]
    check("Setup", "sample folder created and selected", root["available"], root["path"])

    # ---------------------------------------------------------- 2 close / reopen
    winutil.close_windows()
    gone = wait_window(False)
    time.sleep(2)
    s = call("status")
    check("Window", "closing the window leaves the worker running", gone and ps() == [pid]
          and s["worker"]["code"] == "connected", f"window closed={gone}, worker pid {ps()} still answering")
    p2 = launch()
    p2.wait(timeout=15)
    reopened = wait_window(True)
    check("Window", "reopening shows the existing worker (no second worker)",
          reopened and p2.returncode == 0 and ps() == [pid] and call("status")["pid"] == pid,
          f"second launch exited code {p2.returncode}; worker pid still {pid}")
    p3 = launch()
    p3.wait(timeout=15)
    time.sleep(1.5)
    n = len(winutil.find_windows())
    ev = [e["text"] for e in call("status")["events"]][-3:]
    check("Window", "launch while window open focuses it instead of a second window",
          n == 1 and any("brought it to the front" in e for e in ev), f"{n} window(s)")

    # ---------------------------------------------------------- 3 pause / resume
    call("pause")
    s = wait_for(lambda s: s["worker"]["code"] == "paused", 10)
    sub = call("demo-submit")
    jid = sub["job_id"]
    time.sleep(5)
    s = call("status")
    check("Pause", "paused worker does not take new work", job(s, jid) is None and s["worker"]["paused"],
          f"{jid} still waiting on simulated Pi after 5s")
    call("resume")
    s = wait_for(lambda s: (j := job(s, jid)) and j["status"] == "running", 20)
    check("Pause", "resume picks the job up", True, f"{jid} running")
    s = wait_for(lambda s: s["worker"]["current"] and s["worker"]["current"]["step"] == "Inspect documents", 20)
    call("pause")
    s = wait_for(lambda s: (j := job(s, jid)) and j["status"] == "paused", 15)
    step_at_pause = job(s, jid)["step"]
    time.sleep(4)
    s = call("status")
    check("Pause", "pause during a job holds it at a safe step", job(s, jid)["status"] == "paused"
          and job(s, jid)["step"] == step_at_pause, f"held at '{step_at_pause}' for 4s")
    call("resume")

    # ---------------------------------------------------------- 4 lose / restore link during the job
    s = wait_for(lambda s: s["worker"]["current"] and s["worker"]["current"]["step"] == "Combine PDFs in year order", 40)
    call("demo-link", {"up": False})
    t_drop = time.time()
    s = wait_for(lambda s: (j := job(s, jid)) and j["status"] == "completed", 60)
    j = job(s, jid)
    check("Connection", "job finishes locally while the link is down; result held", not j["reported"],
          "completed, 'result not yet reported'", simulated=True)
    s = wait_for(lambda s: s["worker"]["code"] == "reconnecting" and s["worker"]["attempt"] >= 3, 40)
    delays = [e["text"].split("next try in ")[-1].rstrip(")") for e in s["events"]
              if e["t"] >= t_drop and "next try in" in e["text"]]
    check("Connection", "shows 'Connection lost — retrying' with capped backoff", len(delays) >= 2,
          "delays: " + ", ".join(delays), simulated=True)
    call("demo-link", {"up": True})
    t_up = time.time()
    s = wait_for(lambda s: s["worker"]["code"] == "connected" and job(s, jid)["reported"], 30)
    check("Connection", "link restored: reconnects and reports the held result", True,
          f"connected {time.time() - t_up:.1f}s after restore (waited out current backoff)", simulated=True)
    draft1 = job(s, jid)["result"]["draft_file"]
    one = drafts_for(jid)

    # ---------------------------------------------------------- 5 no second output
    dup = call("demo-submit")
    check("Duplicates", "same request again maps to the same job", dup["job_id"] == jid and not dup["new"],
          dup["job_id"], simulated=True)
    call("demo-redeliver", {"job_id": jid})
    s = wait_for(lambda s: job(s, jid)["deliveries"] >= 2 and job(s, jid)["reported"], 20)
    time.sleep(2)
    check("Duplicates", "Pi re-sending the job creates no second output",
          drafts_for(jid) == one and len(one) == 1, f"deliveries={job(s, jid)['deliveries']}, drafts={one}",
          simulated=True)
    winutil.close_windows()
    wait_window(False)
    launch().wait(timeout=15)
    wait_window(True)
    call("demo-redeliver", {"job_id": jid})
    time.sleep(4)
    check("Duplicates", "reopening the app + redelivery: still one output", drafts_for(jid) == one, str(one),
          simulated=True)

    # ---------------------------------------------------------- 6 renamed folder
    call("demo-reset")
    renamed = Path(root["path"]).with_name("Winston sample - Azores (renamed)")
    Path(root["path"]).rename(renamed)
    sub = call("demo-submit")
    jid2 = sub["job_id"]
    s = wait_for(lambda s: (j := job(s, jid2)) and j["status"] == "waiting_folder", 30)
    check("Folder", "renamed folder: job waits and asks for the folder", True, job(s, jid2)["message"])
    time.sleep(3)
    check("Folder", "no partial draft while waiting", drafts_for(jid2) == [])
    call("choose-folder", {"path": str(renamed)})
    s = wait_for(lambda s: (j := job(s, jid2)) and j["status"] == "completed" and j["reported"], 60)
    r = job(s, jid2)["result"]
    rejected = {d["file"]: d["reason"] for d in r["documents_considered"] if not d["accepted"]}
    check("Draft", "unit + years verified, decoys rejected",
          [x["year"] for x in r["sources_in_order"]] == [2021, 2022] and len(rejected) == 3,
          "; ".join(f"{k.split(chr(92))[-1]}: {v}" for k, v in rejected.items()))
    check("Draft", "owner resolved from register (current, not previous)",
          r["recipient"] == "jane.sample@example.com", f"{r['owner']['name']} <{r['recipient']}>")
    check("Draft", "PDF order and actual attachment verified",
          r["attachment"]["page_years"] == [2021, 2021, 2022, 2022, 2022] and r["attachment"]["matches_combined_pdf"],
          f"{r['attachment']['name']}, {r['attachment']['pages']} pages, sha256 {r['attachment']['sha256'][:12]}…")
    draft2 = r["draft_file"]

    # ---------------------------------------------------------- 7 identity change (simulated)
    call("demo-identity", {"changed": True})
    s = wait_for(lambda s: s["worker"]["code"] == "identity_changed", 30)
    check("Identity", "changed host key stops and shows the setup message",
          s["worker"]["label"] == "Device identity changed — setup required", s["worker"]["label"], simulated=True)
    call("demo-identity", {"changed": False})
    wait_for(lambda s: s["worker"]["code"] == "connected", 30)

    # ---------------------------------------------------------- 8 start at sign-in
    call("start-at-sign-in", {"enabled": True})
    val = winutil.get_start_at_sign_in()
    check("Sign-in", "start-at-sign-in writes the per-user Run entry", val and str(EXE) in val
          and "--background" in val, val)
    call("start-at-sign-in", {"enabled": False})
    check("Sign-in", "turning it off removes it again", winutil.get_start_at_sign_in() is None)

    # ---------------------------------------------------------- 9 quit
    call("quit")
    end = time.time() + 15
    while ps() and time.time() < end:
        time.sleep(0.3)
    inst = Path(os.environ.get("WINSTON_HOME") or Path(os.environ["LOCALAPPDATA"]) / "Winston" / "Companion") / "instance.json"
    check("Quit", "Quit stops the worker and closes the window", not ps() and not winutil.find_windows()
          and not inst.exists())

    REPORT.write_text(json.dumps({"run_at": time.strftime("%Y-%m-%d %H:%M:%S"), "first_draft": draft1,
                                  "renamed_folder_draft": draft2, "results": results}, indent=1), encoding="utf-8")
    print(json.dumps({"passed": sum(r["pass"] for r in results), "total": len(results),
                      "draft_after_rename": draft2}))


if __name__ == "__main__":
    main()
