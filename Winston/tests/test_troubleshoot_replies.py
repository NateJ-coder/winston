"""Pi reply/resume durability for troubleshooting jobs."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT.parent / "pi"), str(ROOT)]

import winston_job_gate as gate  # noqa: E402
import winston_jobs as operator  # noqa: E402


RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" — {detail}" if detail else ""), flush=True)


def main():
    state = Path(tempfile.mkdtemp(prefix="winston-troubleshoot-reply-"))
    device = "win-test"
    operator.add_device(state, device, ["work-documents"])
    started = operator.submit_troubleshoot(
        state, device, "Mail isn't attaching the file",
        goal="Click Attach and select report.pdf", app="Mail",
        request_id="troubleshoot-reply-test",
    )
    client = gate.Gate(state, device)
    client.handle({"op": "hello"})
    job = client.handle({"op": "poll", "wait": 0})["job"]
    check("troubleshooting job leases through the existing restricted gate",
          job["id"] == started["job_id"] and job["kind"] == "troubleshoot")
    client.handle({
        "op": "progress", "id": job["id"], "status": "needs_input",
        "text": "What exact message did you see?",
    })

    reply = operator.answer_troubleshoot(
        state, job["id"], reply="It says file too large", reply_id="reply-1"
    )
    resumed = client.handle({"op": "poll", "wait": 0})["job"]
    check("a follow-up reply resumes the same job with the durable reply fields",
          resumed["id"] == job["id"] and resumed["params"]["reply"] == "It says file too large"
          and resumed["params"]["reply_id"] == reply["reply_id"])

    reconnected_before_ack = gate.Gate(state, device)
    reconnected_before_ack.handle({"op": "hello"})
    repeated = reconnected_before_ack.handle({"op": "poll", "wait": 0})["job"]
    check("an unacknowledged reply is redelivered after reconnect",
          repeated["id"] == job["id"] and repeated["params"]["reply_id"] == "reply-1")

    client.handle({"op": "reply_ack", "id": job["id"], "reply_id": "reply-1"})
    none = client.handle({"op": "poll", "wait": 0})["job"]
    check("an acknowledged reply is not replayed as another step", none is None)
    duplicate = operator.answer_troubleshoot(
        state, job["id"], reply="It says file too large", reply_id="reply-1"
    )
    check("duplicate reply ID is idempotent", duplicate["existing"])

    check_count = sum(RESULTS)
    print(f"RESULTS: {check_count}/{len(RESULTS)} PASS")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
