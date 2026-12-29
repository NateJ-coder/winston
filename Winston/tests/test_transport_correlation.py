"""Concurrent SshTransport requests must receive only their matching rid."""
from __future__ import annotations

import json
import queue
import subprocess
import sys
import threading
import time
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from winston.transport import SshTransport  # noqa: E402
sys.path.insert(0, str(ROOT.parent / "pi"))
import winston_jobs  # noqa: E402


RESULTS = []


def check(name, value, detail=""):
    RESULTS.append(bool(value))
    print(f"{'PASS' if value else 'FAIL'} {name}" + (f" - {detail}" if detail else ""))


def main():
    server = r'''
import json, sys, threading, time
lock = threading.Lock()
for line in sys.stdin:
    request = json.loads(line)
    def reply(request=request):
        if request.get("op") == "poll":
            time.sleep(.15)
            value = {"ok": True, "rid": request["rid"], "job": {
                "id": "job-correlated", "kind": "doc_search", "params": {}
            }, "events": []}
        elif request.get("op") == "approval_confirm":
            time.sleep(.01)
            value = {
                "ok": True, "rid": request["rid"], "state": "approved",
                "approval_id": request["id"], "job_id": "job-approved",
            }
        else:
            value = {"ok": True, "rid": request["rid"], "op": request.get("op")}
        with lock:
            print(json.dumps(value), flush=True)
    threading.Thread(target=reply, daemon=True).start()
'''
    transport = SshTransport("local", 22, "test", "win-test")
    transport.proc = subprocess.Popen(
        [sys.executable, "-c", server],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", bufsize=1,
    )
    transport._lines = queue.Queue()
    transport._responses = {}
    transport._stderr = []
    threading.Thread(
        target=transport._pump, args=(transport.proc.stdout, transport._lines),
        daemon=True,
    ).start()
    threading.Thread(
        target=transport._pump_err, args=(transport.proc.stderr,), daemon=True
    ).start()
    transport.request({"op": "hello"}, timeout=20)         # the pretend desk unit has started; how long Python takes for that isn't the question
    outcomes = {}
    poll = threading.Thread(
        target=lambda: outcomes.setdefault(
            "poll", transport.request({"op": "poll", "wait": 20}, timeout=3)
        )
    )
    approval = threading.Thread(
        target=lambda: outcomes.setdefault(
            "approval", transport.request(
                {"op": "approval_confirm", "id": "approval-correlated"},
                timeout=3,
            )
        )
    )
    poll.start()
    time.sleep(.03)
    started = time.monotonic()
    approval.start()
    approval.join()
    elapsed = time.monotonic() - started
    poll.join()
    check(
        "overlapping confirmation stays responsive while poll is active",
        elapsed < .1,
        f"{elapsed:.3f}s",
    )
    check(
        "confirmation receives only its approval reply",
        outcomes["approval"]["state"] == "approved"
        and outcomes["approval"]["approval_id"] == "approval-correlated"
        and "job" not in outcomes["approval"],
    )
    check(
        "poll receives only its job reply and the job is not lost",
        outcomes["poll"]["job"]["id"] == "job-correlated"
        and "approval_id" not in outcomes["poll"],
    )
    check(
        "request IDs remain distinct",
        outcomes["poll"]["rid"] != outcomes["approval"]["rid"],
    )
    transport.close()

    state = Path(tempfile.mkdtemp(prefix="winston-gate-overlap-"))
    winston_jobs.add_device(state, "win-overlap", ["work-documents"])
    gate_script = ROOT.parent / "pi" / "winston_job_gate.py"
    real_gate = SshTransport("local", 22, "test", "win-overlap")
    real_gate.proc = subprocess.Popen(
        [
            sys.executable, str(gate_script), "--device", "win-overlap",
            "--state-dir", str(state),
        ],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", bufsize=1,
    )
    real_gate._lines = queue.Queue()
    real_gate._responses = {}
    real_gate._stderr = []
    threading.Thread(
        target=real_gate._pump, args=(real_gate.proc.stdout, real_gate._lines),
        daemon=True,
    ).start()
    threading.Thread(
        target=real_gate._pump_err, args=(real_gate.proc.stderr,), daemon=True
    ).start()
    gate_outcomes = {}
    long_poll = threading.Thread(
        target=lambda: gate_outcomes.setdefault(
            "poll", real_gate.request({"op": "poll", "wait": 20}, timeout=3)
        )
    )
    long_poll.start()
    time.sleep(.1)
    proposal = winston_jobs.submit_call(
        state, "win-overlap", "screen_open_file",
        {"ref": "work-documents:report.pdf#sha256=" + "a" * 64},
        request_id="overlap-gate-1",
    )
    gate_started = time.monotonic()
    confirmed = real_gate.request({
        "op": "approval_confirm", "id": proposal["approval_id"],
    }, timeout=3)
    gate_elapsed = time.monotonic() - gate_started
    # A poll and approval can both complete; the poll may return the proposal
    # or the newly queued job, but neither reply can cross to the other caller.
    long_poll.join()
    check(
        "real gate confirms during an active long poll",
        gate_elapsed < 1 and confirmed["state"] == "approved",
        f"{gate_elapsed:.3f}s",
    )
    check(
        "real gate keeps poll and confirmation replies separated",
        "approval_id" not in gate_outcomes["poll"]
        and confirmed.get("job_id") is not None,
    )
    real_gate.close()
    print(f"RESULTS: {sum(RESULTS)}/{len(RESULTS)}")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
