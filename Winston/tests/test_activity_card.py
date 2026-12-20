"""The activity card: what Winston is doing or saying on the PC, and the two ways to stop him.

Covers the card's state (controller), where it sits and how it dodges the pointer (pure layout),
double Esc, a job stopping at its next step, the Pi answering a head tap through progress reports,
and a stopped job's result on the Pi and in WhatsApp.
"""
from __future__ import annotations

import json
import os
import queue
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

os.environ["WINSTON_HOME"] = tempfile.mkdtemp(prefix="winston-activity-")
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT.parent / "pi"), str(ROOT)]

import winston_job_gate as gate  # noqa: E402
import winston_jobs as operator  # noqa: E402
from winston import screenoverlay  # noqa: E402
from winston.screencoord import ScreenBounds  # noqa: E402
from winston.screenoverlay import MAX_LINES, OverlayController  # noqa: E402
from winston.screenui import (  # noqa: E402
    ACTIVITY_HINTS, ACTIVITY_LABELS, DoublePress, FADE_AFTER, activity_layout, dodge_corner, drag_area,
)
from winston.store import TERMINAL  # noqa: E402
from winston.worker import JobCancelled, Worker  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" - {detail}" if detail else ""), flush=True)


class Thread:
    def is_alive(self):
        return True


def confirming_renderer(seen):
    """Stands in for the tk renderer: records each state and confirms paints at once."""
    def start(events):
        def run():
            while True:
                try:
                    state = events.get(timeout=3)
                except queue.Empty:
                    return
                seen.append(state)
                if state.painted:
                    state.painted.set()
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        return thread
    return start


def controller_checks():
    with patch("winston.screenui.start_overlay", return_value=Thread()) as start:
        quiet = OverlayController()
        check("the card stays off until the running app turns it on (tests and tools never draw it)",
              quiet.activity("working", "Searching") is None and quiet.state.phase == "idle"
              and start.call_count == 0)

        card = OverlayController()
        card.activity_enabled = True
        card.activity("working", "Searching your documents…", fresh=True)
        card.activity("working", "Reading   the index")
        card.activity("working", "Reading the index")
        check("steps read as subtitles, newest last, with repeats and stray spaces dropped",
              card.state.phase == "working"
              and card.state.dialogue == "Searching your documents…\n\nReading the index", repr(card.state.dialogue))
        for n in range(MAX_LINES + 4):
            card.activity("working", f"Step {n}")
        lines = card.state.dialogue.split("\n\n")
        check("only the last few lines stay on the card; the record is in Winston's window",
              len(lines) == MAX_LINES and lines[-1] == f"Step {MAX_LINES + 3}")
        card.activity("working", "Checking a document…", fresh=True)
        check("a new task starts a clean card", card.state.dialogue == "Checking a document…")
        card.activity("done", "Found 3 lease agreements.")
        check("the result is added under the steps and the card says it is done",
              card.state.phase == "done" and card.state.dialogue.endswith("Found 3 lease agreements."))
        check("an unknown phase is ignored", card.activity("dancing", "x") is None and card.state.phase == "done")

        card.observation("Reading the selected area", phase="analyzing")
        card.activity("working", "Should not cover the analysis")
        card.activity("working", "Nor should a fresh task", fresh=True)
        check("screen analysis keeps the card while it runs, even against a new task",
              card.state.phase == "analyzing" and card.state.dialogue == "Reading the selected area")
        card.observation("Here is what I see.", phase="ready")
        card.activity("working", "A step from an older task")
        check("a finished screen answer is not replaced by a stray step", card.state.phase == "ready")
        card.activity("working", "Opening a file…", fresh=True)
        check("but a new task does replace a finished screen answer",
              card.state.phase == "working" and card.state.dialogue == "Opening a file…"
              and card.state.whole_path is None)

        stops, broken = [], []

        def bad(how):
            broken.append(how)
            raise RuntimeError("handler broke")
        card.on_stop(bad)
        card.on_stop(stops.append)
        asked = card.request_stop("esc")
        check("Esc twice reaches every stop handler while he can stop Winston, even past a broken one",
              asked is True and stops == ["esc"] and broken == ["esc"])
        card.activity("waiting", "What exact message do you see?")
        card.activity("done", "Draft ready")
        check("nothing to stop once Winston is waiting or done", card.request_stop("esc") is False and stops == ["esc"])
        card.activity("talking", "Good morning, Craige.", fresh=True)
        check("speech is stoppable too", card.request_stop("esc") is True and stops == ["esc", "esc"])

    seen = []
    with patch("winston.screenui.start_overlay", side_effect=confirming_renderer(seen)):
        card = OverlayController()
        card.activity_enabled = True
        card.activity("working", "Looking at your screen…", fresh=True)
        inside = []
        with card.out_of_sight(timeout=2):
            inside.append(card.state.hidden)
            card.activity("working", "Capturing")   # a step during the capture must not bring it back
            inside.append(card.state.hidden)
        hidden_paints = [s for s in seen if s.hidden and s.painted]
        check("the card is gone, and confirmed gone, before Winston takes a screenshot",
              inside == [True, True] and hidden_paints and hidden_paints[0].painted.is_set())
        check("and comes back afterwards with its lines intact",
              card.state.hidden is False and card.state.dialogue.endswith("Capturing"))
        card.close()
        before = len(seen)
        with card.out_of_sight(timeout=0.2):
            pass
        check("out of sight does nothing when no activity card is showing", len(seen) == before)


def layout_checks():
    for percent in (100, 125, 150):
        scale = percent / 100
        screen = ScreenBounds(0, 0, 1920, 1040, scale, scale)
        x, y, width, height = activity_layout(screen)
        check(f"the card opens top-left, small, at {percent} percent",
              (x, y) == (round(20 * scale),) * 2 and width == round(300 * scale)
              and height == round(230 * scale), f"{(x, y, width, height)}")
    screen = ScreenBounds(0, 0, 1920, 1040)
    check("it shrinks to short subtitles and stops growing at its limit",
          activity_layout(screen, 90)[3] == 90 and activity_layout(screen, 900)[3] == 230)
    check("the bottom-left place sits on the bottom inset",
          activity_layout(screen, 100, "bottom_left")[:2] == (20, 1040 - 20 - 100))
    for b in (ScreenBounds(0, 0, 1024, 560, 1.5, 1.5), ScreenBounds(0, 0, 480, 320)):
        x, y, width, height = activity_layout(b)
        check(f"it fits a small {b.width}x{b.height} display",
              x >= b.left and y >= b.top and x + width <= b.right and y + height <= b.bottom)
    second = ScreenBounds(-1920 + 60, 48, 0, 1080, 1.25, 1.25)
    check("it keeps its inset from a left or top taskbar on a second monitor",
          activity_layout(second)[:2] == (-1860 + 25, 48 + 25))

    near_top_left = drag_area(None, (60, 60))
    check("the pointer near the card sends it down the left side first",
          dodge_corner(screen, "top_left", near_top_left, 120) == "bottom_left")
    near_bottom_left = drag_area(None, (60, 1000))
    check("from the bottom-left it goes back up, still on the left",
          dodge_corner(screen, "bottom_left", near_bottom_left, 120) == "top_left")
    down_the_left = drag_area((10, 10), (300, 1030))  # a drag down the whole left side
    check("a drag down the left side sends it to the right",
          dodge_corner(screen, "top_left", down_the_left, 120) == "top_right")
    everywhere = (-100, -100, 3000, 3000)
    check("with nowhere free it stays put rather than jump about",
          dodge_corner(screen, "top_left", everywhere, 120) == "top_left")

    escape = DoublePress(0.8)
    check("one Esc does nothing: other programs use it all day", escape.press(10.0) is False)
    check("a second Esc within the moment stops Winston", escape.press(10.5) is True)
    check("the pair is used up, so a third press starts over", escape.press(10.9) is False)
    slow = DoublePress(0.8)
    check("two slow presses are not a double press", slow.press(1.0) is False and slow.press(2.0) is False)

    check("every phase has a label, the hint names both ways to stop, and finished cards fade",
          set(ACTIVITY_LABELS) == screenoverlay.ACTIVITY_PHASES
          and "Esc twice" in ACTIVITY_HINTS["working"] and "tap my head" in ACTIVITY_HINTS["working"]
          and FADE_AFTER["done"] == 8.0 and "working" not in FADE_AFTER and "talking" not in FADE_AFTER)


class Cfg:
    def __init__(self):
        self.values = {"mode": "live", "roots": {}, "paused": False}

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value


class Pi:
    """The Pi job interface as the worker sees it; answers `stop` on chosen progress reports."""

    simulated = False
    label = "test Pi"

    def __init__(self, stop_on=()):
        self.sent, self.stop_on = [], set(stop_on)

    def request(self, message, timeout=10):
        self.sent.append(message)
        if message["op"] == "progress":
            return {"ok": True, "stop": message.get("text") in self.stop_on}
        return {"ok": True}


def worker_checks():
    w = Worker(Cfg())
    done = []

    def three_steps(job_id, params, ctx):
        for name in ("Finding the folder", "Reading the files", "Writing the note"):
            ctx.step(name)
            done.append(name)
        return {"headline": "Note written"}

    with patch.dict("winston.worker.JOB_KINDS", {"test_steps": three_steps}):
        pi = Pi()
        w.store.receive("job-esc", "test_steps", {}, "live")

        original_step = three_steps

        def pressed_esc_after_first(job_id, params, ctx):
            ctx.step("Finding the folder")
            done.append("Finding the folder")
            check("Esc twice during a job asks it to stop", w.cancel_current("esc") is True)
            check("asking twice is harmless", w.cancel_current("esc") is True)
            return original_step(job_id, params, ctx)

        with patch.dict("winston.worker.JOB_KINDS", {"test_steps": pressed_esc_after_first}):
            w._execute(pi, w.store.get("job-esc"))
        job = w.store.get("job-esc")
        results = [m for m in pi.sent if m["op"] == "result"]
        check("the job stops at the next step and nothing after it runs",
              done == ["Finding the folder"] and job["status"] == "cancelled", f"{done} {job['status']}")
        check("a stopped job is finished, reported to the Pi as stopped, and never resumed",
              "cancelled" in TERMINAL and results and results[-1]["status"] == "cancelled"
              and not [j for j in w.store.unfinished("live") if j["id"] == "job-esc"])
        check("the Pi is told why the job ended",
              any(m["op"] == "progress" and m["status"] == "cancelled" for m in pi.sent))
        check("with no job running there is nothing to cancel", w.cancel_current("esc") is False)

        done.clear()
        tapped = Pi(stop_on={"Reading the files"})
        w.store.receive("job-tap", "test_steps", {}, "live")
        w._execute(tapped, w.store.get("job-tap"))
        check("a head tap answered on a progress report stops the job before that step's work",
              done == ["Finding the folder"] and w.store.get("job-tap")["status"] == "cancelled", str(done))
        check("the worker's log says how he stopped it",
              any("tapped Winston's head" in e["text"] for e in w.events))

        done.clear()
        w.store.receive("job-ok", "test_steps", {}, "live")
        w._execute(Pi(), w.store.get("job-ok"))
        check("an untouched job still finishes", done == ["Finding the folder", "Reading the files", "Writing the note"]
              and w.store.get("job-ok")["status"] == "completed")

    # A long step: reports itself again every few seconds, so a tap is still noticed mid-step.
    def long_step(job_id, params, ctx):
        ctx.step("Waiting on Outlook")
        for _ in range(4):
            ctx._checkpoint()
            ctx._progress_at -= 10   # as if more than a few seconds passed
        done.append("finished the long step")
        return {"headline": "done"}

    class TapLater(Pi):
        """He taps while the step is already under way: the Pi says so on the third report."""

        def request(self, message, timeout=10):
            self.sent.append(message)
            if message["op"] == "progress":
                reports = [m for m in self.sent if m["op"] == "progress" and m["status"] == "running"]
                return {"ok": True, "stop": len(reports) >= 3}
            return {"ok": True}

    done.clear()
    with patch.dict("winston.worker.JOB_KINDS", {"test_long": long_step}):
        w.store.receive("job-long", "test_long", {}, "live")
        later = TapLater()
        w._execute(later, w.store.get("job-long"))
        reports = [m["text"] for m in later.sent if m["op"] == "progress" and m["status"] == "running"]
        check("a long step checks in with the Pi and stops when he taps mid-step",
              w.store.get("job-long")["status"] == "cancelled" and done == [],
              f"{done} {w.store.get('job-long')['status']}")
        check("the check-in repeats the step he is on, not a new one",
              len(reports) == 3 and set(reports) == {"Waiting on Outlook"}, str(reports))
        w.store.receive("job-long-ok", "test_long", {}, "live")
        w._execute(Pi(), w.store.get("job-long-ok"))
        check("without a tap the long step runs to the end",
              done == ["finished the long step"] and w.store.get("job-long-ok")["status"] == "completed")

    shown = []
    with patch("winston.worker.screenoverlay.activity", side_effect=lambda *a, **k: shown.append((a, k))):
        w.store.receive("job-shown", "test_steps", {}, "live")
        with patch.dict("winston.worker.JOB_KINDS", {"test_steps": three_steps}):
            w._execute(Pi(), w.store.get("job-shown"))
        phases = [a[0] for a, _ in shown]
        check("the card opens fresh with the task, follows each step and ends with the result",
              shown[0] == (("working", "Working on a task…"), {"fresh": True})
              and phases[1:4] == ["working"] * 3 and shown[-1][0] == ("done", "Note written"), str(shown))
        shown.clear()

        def asks(job_id, params, ctx):
            ctx.step("Checking Outlook")
            from winston.jobs.azores import NeedsInput
            raise NeedsInput("What exact message do you see?")
        with patch.dict("winston.worker.JOB_KINDS", {"test_asks": asks}):
            w.store.receive("job-asks", "test_asks", {}, "live")
            w._execute(Pi(), w.store.get("job-asks"))
        check("a question shows as waiting for him", shown[-1][0] == ("waiting", "What exact message do you see?"))
        shown.clear()

        def breaks(job_id, params, ctx):
            raise ValueError("bad table")
        with patch.dict("winston.worker.JOB_KINDS", {"test_breaks": breaks}):
            w.store.receive("job-breaks", "test_breaks", {}, "live")
            w._execute(Pi(), w.store.get("job-breaks"))
        check("an unexpected error says so plainly and points to the window, not a stack trace",
              shown[-1][0][0] == "problem" and "Winston's window" in shown[-1][0][1] and "ValueError" not in shown[-1][0][1])
        shown.clear()

        acks = Pi()
        w._on_event(acks, {"id": "said-1", "kind": "winston_said", "payload": {"text": "Good  morning.", "first": True}})
        w._on_event(acks, {"id": "said-2", "kind": "winston_said", "payload": {"text": "You have two meetings."}})
        w._on_event(acks, {"id": "said-3", "kind": "winston_said", "payload": {"done": True}})
        check("lines Winston speaks on the Pi show as subtitles, then the card finishes",
              [a for a, _ in shown] == [("talking", "Good morning."), ("talking", "You have two meetings."), ("done", "")]
              and shown[0][1] == {"fresh": True}
              and [m["id"] for m in acks.sent if m["op"] == "event_ack"] == ["said-1", "said-2", "said-3"])
    check("JobCancelled is a job error with its own status", JobCancelled("x").status == "cancelled")


def gate_checks():
    state = Path(tempfile.mkdtemp(prefix="winston-tap-stop-"))
    device = "win-test"
    operator.add_device(state, device, ["work-documents"])
    events = state / "events"
    events.mkdir(parents=True, exist_ok=True)

    def tap(name, at, kind="touch_pressed", payload=None, who=device):
        event = {"id": name, "kind": kind, "at": at, "device": who, "state": "pending", "acked_by": [],
                 "payload": payload or {"gesture": "one"}}
        (events / f"{name}.json").write_text(json.dumps(event))

    tap("touch-old", time.time() - 60)       # before the job was handed over: not a stop
    submitted = operator.submit_search(state, device, "work-documents", "lease agreement")
    client = gate.Gate(state, device)
    client.handle({"op": "hello"})
    job = client.handle({"op": "poll", "wait": 0})["job"]
    check("the job is handed over before any tap is considered", job and job["id"] == submitted["job_id"])
    queued = json.loads((state / "queue" / f"{job['id']}.json").read_text())
    check("the gate records when it handed the job to the PC", queued.get("leased_at"))
    first = client.handle({"op": "progress", "id": job["id"], "status": "running", "text": "Searching"})
    check("a tap from before the job does not stop it", first == {"ok": True, "stop": False})

    tap("touch-double", time.time(), kind="touch_double_pressed", payload={"gesture": "two"})
    tap("touch-other-pc", time.time(), who="win-other")
    check("double taps and another PC's taps do not stop it",
          client.handle({"op": "progress", "id": job["id"], "status": "running", "text": "Searching"})["stop"] is False)

    tap("touch-stop", time.time())
    asked = client.handle({"op": "progress", "id": job["id"], "status": "running", "text": "Reading"})
    stopped = json.loads((events / "touch-stop.json").read_text())
    check("a single tap during the job is answered as stop on the next progress report", asked["stop"] is True)
    check("the tap is used up as the stop, so it never also toggles listening afterwards",
          device in stopped["acked_by"] and stopped["used_as"] == {"stop_job": job["id"]}
          and "touch-stop" not in [e["id"] for e in client._next_events()])
    check("it is answered once only",
          client.handle({"op": "progress", "id": job["id"], "status": "running", "text": "Reading"})["stop"] is False)
    leftover = [e["id"] for e in client._next_events()]
    check("taps that did not stop the job are still delivered as usual",
          "touch-old" in leftover and "touch-double" in leftover and "touch-other-pc" not in leftover, str(leftover))

    tap("touch-resting", time.time(), kind="winston_wake",
        payload={"gesture": "wake", "wake_gesture": "one", "wake_allowed": True})
    check("a single tap on a resting Winston still means stop during a job",
          client.handle({"op": "progress", "id": job["id"], "status": "running", "text": "Reading"})["stop"] is True)
    tap("touch-question", time.time())
    check("a waiting job does not take taps as stop",
          client.handle({"op": "progress", "id": job["id"], "status": "needs_input", "text": "Which year?"})["stop"] is False)

    result = client.handle({"op": "result", "id": job["id"], "status": "cancelled",
                            "message": "Stopped at your request.", "result": None})
    status = operator.job_status(state, job["id"])
    check("the Pi records a stopped job as finished, in plain words",
          result["ok"] and status["state"] == "cancelled" and "Stopped at the desk" in operator.render(status),
          json.dumps(status)[:300])


def whatsapp_checks():
    import winston_whatsapp as whatsapp
    source = Path(whatsapp.__file__).read_text(encoding="utf-8")
    check("WhatsApp treats a desk stop as finished and tells him plainly, without raising an incident",
          '"cancelled"' in source and "You stopped that at your desk" in source)


def main():
    controller_checks()
    layout_checks()
    worker_checks()
    gate_checks()
    whatsapp_checks()
    passed = sum(RESULTS)
    print(f"RESULTS: {passed}/{len(RESULTS)} PASS")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
