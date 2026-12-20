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

    # Answers typed in Winston's window on the PC arrive through the same gate.
    window = "6f1c0f3e-5f43-4b8e-9a59-2d9f1d7f0a11"
    client.handle({"op": "progress", "id": job["id"], "status": "running", "text": "Checking Wi-Fi"})
    busy = client.handle({"op": "troubleshoot_reply", "id": job["id"], "reply_id": window, "reply": "yes"})
    check("the window cannot answer while Winston is not waiting on a question", not busy["ok"])
    client.handle({"op": "progress", "id": job["id"], "status": "needs_input", "text": "Did it work?"})
    bad = [client.handle({"op": "troubleshoot_reply", "id": job["id"], **extra}) for extra in (
        {"reply_id": window},                                           # neither answer nor action
        {"reply_id": window, "reply": "yes", "action": "cancel"},       # both
        {"reply_id": window, "action": "run_command"},                  # not an allowed action
        {"reply_id": window, "reply": " "},                             # empty
        {"reply_id": window, "reply": "x" * 1001},                      # too long
        {"reply_id": "../../etc", "reply": "yes"},                      # not a UUID
    )]
    check("only one plain answer or a cancel, with a fresh reply ID, is accepted", not any(r["ok"] for r in bad))
    other = gate.Gate(state, "win-other")
    stolen = other.handle({"op": "troubleshoot_reply", "id": job["id"], "reply_id": window, "reply": "yes"})
    check("another device cannot answer this PC's troubleshooting", not stolen["ok"])
    sent = client.handle({"op": "troubleshoot_reply", "id": job["id"], "reply_id": window, "reply": "No, still failing"})
    again = client.handle({"op": "troubleshoot_reply", "id": job["id"], "reply_id": window, "reply": "No, still failing"})
    resumed = client.handle({"op": "poll", "wait": 0})["job"]
    check("a window answer resumes the job like any other reply, and a resend is harmless",
          sent["ok"] and again["ok"] and again["existing"] and resumed["id"] == job["id"]
          and resumed["params"]["reply"] == "No, still failing" and resumed["params"]["reply_id"] == "pc-" + window)
    client.handle({"op": "reply_ack", "id": job["id"], "reply_id": "pc-" + window})
    client.handle({"op": "progress", "id": job["id"], "status": "needs_input", "text": "Try again?"})
    stop = client.handle({"op": "troubleshoot_reply", "id": job["id"],
                          "reply_id": "0b6d1e5a-7f7c-4a2b-8f62-3c8f6a0f9d22", "action": "cancel"})
    resumed = client.handle({"op": "poll", "wait": 0})["job"]
    check("Stop in the window reaches the job as a cancel", stop["ok"] and resumed["params"]["action"] == "cancel")

    check_count = sum(RESULTS)
    print(f"RESULTS: {check_count}/{len(RESULTS)} PASS")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
