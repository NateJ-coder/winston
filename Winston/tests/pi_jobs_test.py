"""Pi operator tool (pi/winston_jobs.py) against the committed gate and the real worker loop.

Isolated: temporary WINSTON_HOME, drafts and gate state directory; synthetic documents only.

REAL:  pi/winston_job_gate.py run as a subprocess speaking its stdin/stdout protocol (the forced
       command); pi/winston_jobs.py through its CLI and functions; the Windows worker loop
       (winston.worker.Worker), its SQLite job store and the doc_search / doc_retrieve runners.
LOCAL PIPE (not SSH): the worker's transport starts the gate directly instead of through ssh.exe.
INJECTED (labelled in the output): a lease expiry forced by editing the queue file, a link drop
       made by killing the gate process, and a NeedsInput answer raised in place of a real one.
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJ = HERE.parent
TMP = Path(tempfile.mkdtemp(prefix="winston-pi-jobs-"))
STATE = TMP / "gate-state"
os.environ.update(WINSTON_HOME=str(TMP / "home"), WINSTON_DRAFTS=str(TMP / "drafts"),
                  WINSTON_BACKOFF_BASE="0.3", WINSTON_BACKOFF_CAP="2")
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(PROJ))
sys.path.insert(0, str(PROJ.parent / "pi"))

import openpyxl  # noqa: E402
from docsearch_fixtures import build  # noqa: E402

import winston_job_gate  # noqa: E402
import winston_jobs as wj  # noqa: E402
import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston import docsearch, worker as wmod  # noqa: E402
from winston.config import Config  # noqa: E402
from winston.jobs import azores  # noqa: E402
from winston.pdfmini import write_pdf  # noqa: E402
from winston.transport import SshTransport  # noqa: E402

GATE = PROJ.parent / "pi" / "winston_job_gate.py"
TOOL = PROJ.parent / "pi" / "winston_jobs.py"
GENESIS = "Find the files that explain how we calculated the Genesis COJ bills in 2022 and 2023."
RESULTS = []


def check(name, ok, detail="", label="REAL"):
    RESULTS.append({"check": name, "pass": bool(ok), "detail": detail, "label": label})
    print(f"{'PASS' if ok else 'FAIL'} [{label}] {name}" + (f" — {detail}" if detail else ""), flush=True)


def cli(*args):
    p = subprocess.run([sys.executable, str(TOOL), "--state-dir", str(STATE), *args],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p.returncode, p.stdout, p.stderr


def cli_json(*args):
    code, out, err = cli("--json", *args)
    return code, json.loads(out) if out.strip() else None, err


def dump_worker_stack(why):
    """Where every non-main thread is waiting (printed before the test gives up)."""
    import traceback
    print(f"--- {why}: thread stacks", flush=True)
    names = {t.ident: t.name for t in threading.enumerate()}
    for ident, frame in sys._current_frames().items():
        if names.get(ident) in (None, "MainThread"):
            continue
        print(f"[{names.get(ident)}]\n" + "".join(traceback.format_stack(frame)[-6:]), flush=True)


def wait(pred, timeout=60, every=0.2, why="condition"):
    end = time.time() + timeout
    while time.time() < end:
        v = pred()
        if v:
            return v
        time.sleep(every)
    dump_worker_stack(f"timed out waiting for {why}")
    raise AssertionError(f"timed out waiting for {why}")


def status(jid):
    return wj.job_status(STATE, jid)


def done(jid):
    t0 = time.time()
    s = wait(lambda: (s := status(jid))["state"] in wj.TERMINAL and s, why=f"{jid} to finish")
    print(f"      timing: {jid} terminal after {time.time() - t0:.1f}s of waiting", flush=True)
    return s


# Job order control (PI_JOBS_ORDER=tariff-first | genesis-first | random). The gate offers queued jobs in
# file-name order and job IDs end in random hex, so without this the order of the first two jobs is chance.
ORDER = os.environ.get("PI_JOBS_ORDER", "random")
_real_uuid4 = wj.uuid.uuid4
_next_prefix = []


class _UuidShim:
    @staticmethod
    def uuid4():
        u = _real_uuid4()
        if _next_prefix:
            class U:
                hex = _next_prefix.pop() * 3 + u.hex[3:]
            return U
        return u


wj.uuid = _UuidShim


def order_tariff():
    """Make the tariff job ID (submitted in-process) sort before or after the Genesis job when ORDER asks."""
    if ORDER != "random":
        _next_prefix.append("0" if ORDER == "tariff-first" else "f")


# ------------------------------------------------------------- worker wiring (local pipe, no SSH)

DEVICE = None
GATES = []


class PipeTransport(SshTransport):
    label = "Local pipe to winston_job_gate.py (no SSH)"

    def connect(self):
        self.close()
        import queue as _q
        self.proc = subprocess.Popen([sys.executable, str(GATE), "--device", DEVICE, "--state-dir", str(STATE)],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True, encoding="utf-8", bufsize=1)
        GATES.append(self.proc)
        self._lines, self._stderr = _q.Queue(), []
        threading.Thread(target=self._pump, args=(self.proc.stdout, self._lines), daemon=True).start()
        threading.Thread(target=self._pump_err, args=(self.proc.stderr,), daemon=True).start()
        return self.request({"op": "hello", "device": self.device_id, "version": "0.1.0"}, timeout=20)


RUNS = {}          # job id -> number of times a runner actually executed
HOLD = {}          # job id -> threading.Event: runner waits until set
ASK_TEXT = "Genesis COJ folder notes"   # searches with this text are answered with NeedsInput


def counted(fn):
    def run(job_id, params, ctx):
        RUNS[job_id] = RUNS.get(job_id, 0) + 1
        if job_id in HOLD:
            HOLD[job_id].wait(30)
        if params.get("description") == ASK_TEXT:
            ctx.step("Check approved folders")
            raise azores.NeedsInput("Two Genesis COJ folders exist (2022 and 2022-old). Which one should I search?")
        return fn(job_id, params, ctx)
    return run


def main():
    global DEVICE
    files = build(TMP / "files")
    docsearch.register_root("work-documents", str(files))
    cfg = Config()
    cfg.set("mode", "pi")
    cfg.update_pi(host="local-pipe", port=22, user="winston-worker", enrolled=True)
    DEVICE = cfg.get("device_id")
    wmod.SshTransport = PipeTransport
    for k in list(wmod.JOB_KINDS):
        wmod.JOB_KINDS[k] = counted(wmod.JOB_KINDS[k])
    print(f"temp state: {TMP}  device: {DEVICE}", flush=True)

    # ---------------------------------------------------------------- devices and validation
    code, out, _ = cli("device-add", DEVICE, "--root", "work-documents", "--label", "synthetic test PC")
    check("device-add records the enrolled device and approved root", code == 0, out.strip())
    code, _, err = cli("search", GENESIS, "--device", "win-unknown", "--root", "work-documents")
    check("unknown device refused", code == 2 and "not enrolled" in err, err.strip())
    code, _, err = cli("search", GENESIS, "--device", DEVICE, "--root", "private-mail")
    check("root not approved for that device refused", code == 2 and "not approved" in err, err.strip())

    # ---------------------------------------------------------------- 1 pending, before the worker exists
    t0 = time.time()
    code, s1, _ = cli_json("search", GENESIS, "--device", DEVICE, "--root", "work-documents",
                           "--request-id", "genesis-1")
    j1 = s1["job_id"]
    check("search returns a job ID immediately", code == 0 and j1.startswith("job-") and time.time() - t0 < 5,
          f"{j1} in {time.time() - t0:.2f}s")
    st = status(j1)
    check("pending: queued, never delivered, device never seen",
          st["state"] == "queued" and st["deliveries"] == 0 and st["device_last_seen"] is None, st["state"])
    code, txt, _ = cli("status", j1)
    check("status text explains pending", "has not collected it yet" in txt and "last seen: never" in txt)

    # ---------------------------------------------------------------- 2 idempotent request IDs
    code, again, _ = cli_json("search", GENESIS, "--device", DEVICE, "--root", "work-documents",
                              "--request-id", "genesis-1")
    queue_files = list((STATE / "queue").glob("*.json"))
    check("same request ID + payload returns the existing job, no second queue file",
          code == 0 and again["job_id"] == j1 and again["existing"] and len(queue_files) == 1, again["job_id"])
    code, out, err = cli("search", GENESIS + " Include 2021.", "--device", DEVICE, "--root", "work-documents",
                         "--request-id", "genesis-1")
    check("same request ID with a different payload is a clear error",
          code == 2 and "already used for a different request" in err and j1 in err, err.strip())
    check("no temporary or partial files left in queue/",
          not [p for p in (STATE / "queue").iterdir() if not p.name.endswith(".json")])

    # Interrupted submission: request claimed, queue publish fails once; the retry completes the same job.
    orig = wj.State.publish_new
    calls = {"n": 0}

    def flaky(self, folder, name, data):
        if folder == "queue" and calls["n"] == 0:
            calls["n"] += 1
            raise OSError("injected: power lost before the job was published")
        return orig(self, folder, name, data)
    wj.State.publish_new = flaky
    order_tariff()
    try:
        wj.submit_search(STATE, DEVICE, "work-documents", "Genesis COJ tariff letter", request_id="tariff-1")
        crashed = False
    except OSError:
        crashed = True
    wj.State.publish_new = orig
    rec = wj.submit_search(STATE, DEVICE, "work-documents", "Genesis COJ tariff letter", request_id="tariff-1")
    check("retry after an interrupted submission completes the same job (not a new one)",
          crashed and rec["existing"] and (STATE / "queue" / f"{rec['job_id']}.json").exists(), rec["job_id"],
          label="INJECTED failure")
    j_tariff = rec["job_id"]

    # Gate ignores a half-written file (the name pattern the tool writes before linking).
    (STATE / "queue" / ".job-half.1234.part").write_text('{"id": "job-half", "kind": "doc_se')
    g = winston_job_gate.Gate(STATE, "probe-device")
    check("gate never offers a half-written request", g._next_job() is None)
    (STATE / "queue" / ".job-half.1234.part").unlink()

    event_id = "touch-test-0001"
    (STATE / "events").mkdir(exist_ok=True)
    (STATE / "events" / f"{event_id}.json").write_text(json.dumps({
        "id": event_id, "kind": "touch_pressed", "at": time.time(), "device": DEVICE,
        "state": "pending", "acked_by": [], "payload": {"gpio": 17, "gesture": "one"},
    }))
    other_gate = winston_job_gate.Gate(STATE, "win-other-touch")
    check("touch event is visible only to its enrolled worker",
          not any(e["id"] == event_id for e in other_gate._next_events()))

    # ---------------------------------------------------------------- 3 run the worker; search result
    w = wmod.Worker(cfg)
    first = "tariff" if j_tariff < j1 else "genesis"
    print(f"      order: gate offers {first} first (PI_JOBS_ORDER={ORDER}); worker starting", flush=True)
    w.start()
    # Two jobs are queued before the worker starts and it runs one job at a time, in the gate's job-ID order.
    # Wait for each in that order so each job's budget covers only that job, not the one queued ahead of it.
    finished = {jid: done(jid) for jid in sorted([j1, j_tariff])}
    touch_requests = w.store.desktop_requests()
    touch_record = json.loads((STATE / "events" / f"{event_id}.json").read_text())
    check("Pi touch event is durably queued on the PC and acknowledged",
          len(touch_requests) == 1 and touch_requests[0]["id"] == f"pi-event:{event_id}"
          and touch_requests[0]["kind"] == "touch_listen_toggle"
          and DEVICE in touch_record["acked_by"])
    touch_record["acked_by"] = []
    (STATE / "events" / f"{event_id}.json").write_text(json.dumps(touch_record))
    wait(lambda: DEVICE in json.loads((STATE / "events" / f"{event_id}.json").read_text())["acked_by"],
         why="redelivered touch event to be acknowledged")
    check("redelivered touch event does not create a second PC action request",
          len(w.store.desktop_requests()) == 1)
    st = finished[j1]
    local = w.store.get(j1)
    local_summary = json.loads(local["result"])["summary"] if isinstance(local["result"], str) else local["result"]["summary"]
    r = st["result"]
    check("submit → poll → run → report → inspect through the committed gate",
          st["state"] in ("completed", "partial") and st["deliveries"] == 1, f"state {st['state']}")
    check("Pi result is exactly the worker's summary (evidence, ruled-out, coverage, warnings)",
          r == local_summary and r["candidates"] and all(c["why"] for c in r["candidates"]))
    paths = [c["path"] for c in r["candidates"]]
    cov = r["coverage"]
    check("Genesis evidence kept, including the note with an uninformative name",
          "Admin/Notes from call 14 Feb.docx" in paths, "; ".join(paths))
    check("coverage reported: unreadable scan makes the search PARTIAL with 0 pending",
          st["state"] == "partial" and cov["unreadable"] == 1 and cov["pending"] == 0 and not cov["complete"],
          cov["summary"])
    code, txt, _ = cli("status", j1)
    check("status text shows coverage, candidates and how to retrieve",
          "Coverage: PARTIAL" in txt and "[1]" in txt and "retrieve --from-job" in txt)
    st_t = finished[j_tariff]
    check("the recovered submission ran once", RUNS.get(j_tariff) == 1, st_t["state"])

    # ---------------------------------------------------------------- 4 partial coverage with pending documents
    for i in range(12):
        write_pdf(files / "Admin" / f"Meter note {i:02d}.pdf", [[f"Meter note {i}", "Synthetic, unrelated"]])
    code, s3, _ = cli_json("search", GENESIS, "--device", DEVICE, "--root", "work-documents",
                           "--request-id", "genesis-limited", "--max-reads", "5")
    st3 = done(s3["job_id"])
    c3 = st3["result"]["coverage"]
    check("read limit gives PARTIAL coverage with a pending count",
          st3["state"] == "partial" and c3["pending"] > 0 and not c3["complete"]
          and c3["checked"] + c3["pending"] + c3["unreadable"] == c3["eligible"],
          f"checked {c3['checked']}/{c3['eligible']}, pending {c3['pending']}, unreadable {c3['unreadable']}")
    code, txt, _ = cli("status", s3["job_id"])
    check("status text warns that pending documents were not read", f"{c3['pending']} document(s) were not read" in txt)

    # ---------------------------------------------------------------- 5 retrieval on the same device
    wb = next(i for i, c in enumerate(r["candidates"], 1) if c["path"].endswith(".xlsx"))
    cand = r["candidates"][wb - 1]
    disk = files / cand["path"]
    code, rq, _ = cli_json("retrieve", "--from-job", j1, "--pick", str(wb), "--request-id", "genesis-1-get-wb")
    stq = done(rq["job_id"])
    rr = stq["result"]
    real = hashlib.sha256(disk.read_bytes()).hexdigest()
    check("retrieval goes to the device that ran the search", stq["device"] == DEVICE and stq["source_job"] == j1)
    check("worker verified the file on Windows; Pi got metadata that matches the file",
          rr["retrieval_status"] == "ok" and rr["sha256"] == real == cand["ref"].split("sha256=")[1]
          and rr["size"] == disk.stat().st_size, f"{cand['path']} sha256 {real[:16]}…")
    code, txt, _ = cli("status", rq["job_id"])
    check("status text says metadata only, no file transfer",
          "Verified on the Windows PC" in txt and "file itself was not transferred" in txt)
    code, _, err = cli("retrieve", "--from-job", j1, "--ref", "work-documents:Elsewhere/secret.docx#sha256=00")
    check("a reference that was not a search candidate is refused", code == 2 and "not a candidate" in err)

    w2 = openpyxl.load_workbook(disk)
    w2["Bills"]["C3"] = 0.33
    w2.save(disk)
    code, rq2, _ = cli_json("retrieve", "--from-job", j1, "--pick", str(wb), "--request-id", "genesis-1-get-wb-2")
    stq2 = done(rq2["job_id"])
    check("file edited after the search: changed_since_search reported to the Pi",
          stq2["result"]["retrieval_status"] == "changed_since_search"
          and stq2["result"]["selected_sha256"] == real != stq2["result"]["sha256"],
          f"searched {real[:12]}… now {stq2['result']['sha256'][:12]}…")
    code, txt, _ = cli("status", rq2["job_id"])
    check("status text says CHANGED and to search again", "CHANGED since the search" in txt)

    # ---------------------------------------------------------------- 6 retries without duplicate work
    runs_before = dict(RUNS)
    code, again, _ = cli_json("search", GENESIS, "--device", DEVICE, "--root", "work-documents",
                              "--request-id", "genesis-1")
    time.sleep(3)
    check("operator retry after completion returns the finished job; nothing runs again",
          again["job_id"] == j1 and again["existing"] and RUNS == runs_before and status(j1)["deliveries"] == 1)

    first = json.loads((STATE / "results" / f"{j1}.json").read_text())
    qf = STATE / "queue" / f"{j1}.json"
    q = json.loads(qf.read_text())
    q["state"] = "queued"            # what an expired lease looks like to the gate
    qf.write_text(json.dumps(q))
    st = wait(lambda: (s := status(j1))["duplicate_reports"] >= 1 and s)
    check("redelivered job: worker re-sends the stored result, does not rerun",
          RUNS.get(j1) == 1 and w.store.get(j1)["deliveries"] == 2, f"runs {RUNS.get(j1)}, deliveries 2",
          label="INJECTED redelivery")
    check("gate keeps the first recorded result; duplicate report counted",
          json.loads((STATE / "results" / f"{j1}.json").read_text()) == first and st["duplicate_reports"] == 1
          and st["state"] == "partial")

    # link drops while a job is running: finished locally, reported once after reconnect
    jl = wj.submit_search(STATE, DEVICE, "work-documents", GENESIS, request_id="genesis-linkdrop")["job_id"]
    HOLD[jl] = threading.Event()
    wait(lambda: RUNS.get(jl) == 1)
    gate_proc = GATES[-1]
    gate_proc.kill()
    HOLD[jl].set()
    stl = done(jl)
    check("link lost mid-job: result held, reported after reconnect, job ran once",
          RUNS[jl] == 1 and stl["state"] in ("completed", "partial") and stl["duplicate_reports"] == 0
          and len(GATES) >= 2, f"gate sessions {len(GATES)}, runs {RUNS[jl]}", label="INJECTED link drop")

    # ---------------------------------------------------------------- 7 clarification needed
    jq = wj.submit_search(STATE, DEVICE, "work-documents", ASK_TEXT, request_id="ask-1")["job_id"]
    stq = wait(lambda: (s := status(jq))["state"] == "needs_input" and s)
    check("worker's question reaches the Pi as needs_input with its text",
          "Which one should I search?" in stq["progress"]["text"], stq["progress"]["text"],
          label="INJECTED NeedsInput")
    code, txt, _ = cli("status", jq)
    check("status text shows the question", "Waiting for your answer on the PC" in txt and "Which one" in txt)
    synthetic = {"job_id": "job-x", "kind": "doc_search", "device": DEVICE, "state": "completed", "request_id": "r",
                 "deliveries": 1, "device_last_seen": time.time(), "progress": None, "duplicate_reports": 0,
                 "result": {"outcome": "ambiguous", "message": "Two documents are equally plausible.",
                            "coverage": {"complete": True, "checked": 3, "eligible": 3, "pending": 0, "unreadable": 0},
                            "candidates": [], "distinguish": ["A is marked FINAL; B is a DRAFT"],
                            "ruled_out": [], "warnings": []}}
    check("ambiguous search renders its clarification", "Clarification needed" in wj.render(synthetic)
          and "marked FINAL" in wj.render(synthetic), label="SYNTHETIC record")

    # ---------------------------------------------------------------- 8 device isolation in the gate
    other = winston_job_gate.Gate(STATE, "win-other")
    rep = other.handle({"op": "result", "id": jq, "status": "completed", "result": {}})
    other.handle({"op": "progress", "id": jq, "status": "running", "text": "spoofed"})
    other.handle({"op": "hello"})
    st = status(jq)
    check("another device cannot report on, overwrite progress of, or requeue this device's job",
          not rep["ok"] and st["state"] == "needs_input" and "spoofed" not in st["progress"]["text"])
    code, out, _ = cli("jobs", "--device", DEVICE)
    check("jobs lists this device's jobs", j1 in out and jq in out, f"{len(out.splitlines())} jobs")

    w.stop()
    passed = sum(x["pass"] for x in RESULTS)
    (TMP / "results.json").write_text(json.dumps(RESULTS, indent=1), encoding="utf-8")
    print(json.dumps({"passed": passed, "total": len(RESULTS), "runs": RUNS, "state_dir": str(STATE)}))
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
