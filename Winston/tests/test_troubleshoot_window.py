"""Troubleshooting in Winston's window: the open question, Craige's answer, Stop, and the kept record."""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import uuid
from pathlib import Path
from types import SimpleNamespace

os.environ["WINSTON_HOME"] = tempfile.mkdtemp(prefix="winston-ts-window-")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from winston.server import App, _troubleshooting_view  # noqa: E402
from winston.store import Store  # noqa: E402
from winston.worker import Worker  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" - {detail}" if detail else ""), flush=True)


class Pi:
    """Stands in for the SSH transport; records what the worker asks the Pi."""

    def __init__(self, answer=None):
        self.sent, self.answer = [], answer or {"ok": True, "reply_id": "pc-x", "existing": False}

    def request(self, message, timeout=10):
        self.sent.append(message)
        return {"ok": True} if message["op"] == "progress" else self.answer


def worker(store, pi, code="connected"):
    events = []
    w = SimpleNamespace(transport=pi, state={"code": code}, store=store, wake=threading.Event(), events=events)
    w.event = lambda text, level="info": events.append(text)
    w.troubleshoot_reply = lambda *a, **k: Worker.troubleshoot_reply(w, *a, **k)
    return w


def refused(call):
    try:
        call()
    except RuntimeError as exc:
        return str(exc)
    return ""


def main():
    store = Store(Path(os.environ["WINSTON_HOME"]) / "state.db")
    store.receive("ts-open", "troubleshoot", {"symptom": "Outlook won't attach"}, "live")
    store.update("ts-open", status="needs_input", message="What exact message do you see?")
    store.save_troubleshooting_session("ts-open", {
        "symptom": "Outlook won't attach", "app": "Outlook", "goal": "attach report.pdf",
        "question": "What exact message do you see?", "status": "needs_input",
        "reported": [{"reply": "Outlook", "action": None}, {"reply": "File too large", "action": None},
                     {"exact_error": "File too large"}],
        "checks_attempted": [{"check": "screen_observe", "available": True}],
        "observed": [{"source": "screen_observe", "visible_text": "Attachment size exceeds the limit"},
                     {"unavailable": "screen_watch", "reason": "No fresh watch bundle was produced"}],
    })
    store.receive("ts-done", "troubleshoot", {"symptom": "Wi-Fi slow"}, "live")
    store.update("ts-done", status="completed", message="Resolved")
    store.save_troubleshooting_session("ts-done", {"symptom": "Wi-Fi slow", "status": "resolved",
                                                   "outcome": "Wi-Fi recovered after the router restart.",
                                                   "question": "stale", "reported": [], "observed": []})

    listed = _troubleshooting_view(store)
    check("a session waiting for his answer is listed first", listed[0]["id"] == "ts-open", str([t["id"] for t in listed]))
    view = {t["id"]: t for t in listed}
    open_, done = view["ts-open"], view["ts-done"]
    check("the waiting session shows its question", open_["waiting"] and open_["question"] == "What exact message do you see?")
    check("the record lists each answer once, what was checked and what was found",
          open_["told"] == ["You said: Outlook", "You said: File too large"]
          and open_["checked"] == ["One screenshot of the app"]
          and open_["found"] == ["On screen: Attachment size exceeds the limit",
                                 "A short screen watch wasn't available: No fresh watch bundle was produced"], str(open_))
    check("a finished session shows its outcome and no question",
          not done["waiting"] and done["question"] is None and done["outcome"].startswith("Wi-Fi recovered"))

    pi = Pi()
    w = worker(store, pi)
    app = SimpleNamespace(worker=w, cfg=None)
    said = App.action(app, "troubleshoot-reply", {"job_id": "ts-open", "reply": "  It says the file is too large  "})
    reply = pi.sent[-1]
    check("an answer restates the question to the Pi, then sends the answer with a fresh ID",
          [m["op"] for m in pi.sent] == ["progress", "troubleshoot_reply"]
          and pi.sent[0]["status"] == "needs_input" and pi.sent[0]["text"] == "What exact message do you see?"
          and reply["reply"] == "It says the file is too large" and "action" not in reply
          and uuid.UUID(reply["reply_id"]) and "Sent" in said["message"], str(pi.sent))
    check("the worker wakes to pick the job straight back up", w.wake.is_set() and w.events)

    App.action(app, "troubleshoot-reply", {"job_id": "ts-open", "action": "cancel"})
    check("Stop sends only a cancel", pi.sent[-1].get("action") == "cancel" and "reply" not in pi.sent[-1])

    empty = App.action(app, "troubleshoot-reply", {"job_id": "ts-open", "reply": "   "})
    check("an empty answer is refused before anything is sent", "error" in empty and len(pi.sent) == 4)
    check("a finished session cannot be answered",
          "isn't waiting" in App.action(app, "troubleshoot-reply", {"job_id": "ts-done", "reply": "yes"}).get("error", ""))
    offline = worker(store, Pi(), code="reconnecting")
    check("with the Pi offline the answer stays in the box", "still in the box" in refused(
        lambda: offline.troubleshoot_reply("ts-open", "yes")))
    refusing = worker(store, Pi({"ok": False, "error": "Winston is not waiting for an answer on this job"}))
    check("a refusal from the Pi is shown, not hidden", "not waiting" in refused(
        lambda: refusing.troubleshoot_reply("ts-open", "yes")))

    print(f"RESULTS: {sum(RESULTS)}/{len(RESULTS)}")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
