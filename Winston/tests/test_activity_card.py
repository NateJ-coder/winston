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
from winston import hud, screenoverlay  # noqa: E402
from winston.screencoord import ScreenBounds  # noqa: E402
from winston.screenoverlay import MAX_LINES, OverlayController  # noqa: E402
from winston.screenui import DoublePress, FADE_AFTER, corner_position, dodge_corner, drag_area  # noqa: E402
from winston.store import TERMINAL  # noqa: E402
from winston.worker import JobCancelled, Worker, task_call  # noqa: E402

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


def task_runner_checks():
    with patch("winston.screenui.start_overlay", return_value=Thread()):
        card = OverlayController()
        card.activity_enabled = True
        card.activity("working", "Searching your documents…", fresh=True, task={
            "title": "Searching your documents", "call": 'doc_search(folder="work-documents")',
            "job": "62b2e4", "expected": 3})
        s = card.state
        check("a task opens the task runner with its call, job and the steps its last run took",
              s.look == "task" and s.title == "Searching your documents" and s.call.startswith("doc_search(")
              and s.job == "62b2e4" and s.expected == 3 and s.steps == 0 and s.log == () and s.started)
        card.activity("working", "Finding the folder")
        card.activity("working", "Finding the folder")
        card.activity("working", "Reading the file index")
        s = card.state
        check("each new step counts once and the step before it is marked done",
              s.steps == 2 and [m for _, m, _ in s.log] == ["OK", ">>"]
              and s.log[-1][2] == "Reading the file index", str(s.log))
        card.notice("Mail", "Antonio replied")
        s = card.state
        check("a notice during a task joins its log and leaves the current step on show",
              s.phase == "working" and s.log[-1][1:] == ("**", "Mail: Antonio replied")
              and s.dialogue.endswith("Reading the file index") and s.steps == 2)
        card.activity("working", "Stopping as soon as this step ends…", note="..")
        check("a note is logged without counting as a step", card.state.steps == 2 and card.state.log[-1][1] == "..")
        card.activity("done", "Found 3 lease agreements.")
        s = card.state
        marks = [m for _, m, _ in s.log]
        check("the end settles the running step and logs the result, and the clock stops",
              s.phase == "done" and ">>" not in marks and marks[-1] == "==" and s.ended >= s.started, str(s.log))
        card.activity("working", "Editing a copy of a file…", fresh=True, task={"title": "Editing a copy"})
        card.activity("working", "Opening the original")
        card.activity("stopped", "Stopped at your request.")
        check("a stopped task marks the step it was on",
              [m for _, m, _ in card.state.log] == ["XX", "XX"], str(card.state.log))

        card.activity("talking", "Good morning, Craige.")
        card.activity("talking", "You have two meetings.")
        card.activity("done", "")
        s = card.state
        check("speech gets the notice look, keeps it when it ends, and leaves the step log alone",
              s.look == "notice" and s.phase == "done" and s.log == () and s.ended
              and s.dialogue == "Good morning, Craige.\n\nYou have two meetings.")
        card.notice("Microphone", "Listening.")
        card.notice("Mail", "Antonio replied about the Azores financials.")
        s = card.state
        check("notices open the notice card and stack while it is up",
              s.phase == "notice" and s.look == "notice" and s.title == "Microphone"
              and s.dialogue == "Listening.\n\nAntonio replied about the Azores financials.")
        card.observation("Reading the selected area", phase="analyzing")
        check("a notice never covers screen analysis, so the caller falls back to a Windows toast",
              card.notice("Mail", "x") is None and card.state.phase == "analyzing")
        quiet = OverlayController()
        check("with the card off, notices fall back too", quiet.notice("Mail", "x") is None)


def drawing_checks():
    now = time.time()
    running = hud.View("working", ("Searching your documents…", "Reading the file index"),
                       "Searching your documents", 'doc_search(folder="work-documents")', "62b2e4",
                       ((0.0, "OK", "Finding the folder"), (1.2, ">>", "Reading the file index")), 2, 4, now - 3, 0.0)
    finished = hud.View("done", running.lines + ("Found 3.",), running.title, running.call, running.job,
                        ((0.0, "OK", "Finding the folder"), (1.2, "OK", "Reading the file index"), (2.0, "==", "Found 3.")),
                        2, 4, now - 3, now - 1)
    note = hud.View("notice", ("Antonio replied about the Azores financials.",), "Mail", started=now)
    for scale in (1.0, 1.25, 1.5):
        painter = hud.Hud(scale)
        frame = painter.frame(running, now)
        check(f"the task runner is drawn at the monitor's scale ({scale})",
              frame.size == (round(hud.TASK_SIZE[0] * scale), round(hud.TASK_SIZE[1] * scale)) and frame.mode == "RGBA")
        notice = painter.frame(note, now)
        check(f"the notice card is drawn at the monitor's scale ({scale})",
              notice.width == round(hud.NOTICE_WIDTH * scale)
              and round(hud.NOTICE_HEIGHTS[0] * scale) <= notice.height <= round(hud.NOTICE_HEIGHTS[1] * scale))

    painter = hud.Hud(1.0)
    first, later = painter.frame(running, now), painter.frame(running, now + 1.5)
    ring_box = (14, 40, 130, 160)
    check("while Winston works the rings turn", first.crop(ring_box).tobytes() != later.crop(ring_box).tobytes())
    title_box = (140, 56, 360, 76)
    check("the words stay still while the rings turn", first.crop(title_box).tobytes() == later.crop(title_box).tobytes())
    done_a, done_b = painter.frame(finished, now), painter.frame(finished, now + 1.5)
    check("a finished task holds still", done_a.tobytes() == done_b.tobytes())

    def glass(image, box):   # how see-through the empty glass is: mean alpha in a patch with no drawing
        patch = image.getchannel("A").crop(box)
        return sum(patch.getdata()) / (patch.width * patch.height)
    task_glass = glass(first, (300, 214, 360, 226))
    notice_glass = glass(painter.frame(note, now), (200, 70, 300, 78))
    check("the task runner is a faint projection and the notice card is solid enough to read",
          task_glass < 0.45 * 255 and notice_glass > 0.55 * 255, f"{task_glass:.0f} {notice_glass:.0f}")

    check("progress follows finished steps against the last run, never claims done early",
          hud.progress(running) == 0.25 and hud.progress(finished) == 1.0
          and hud.progress(hud.View("working", steps=9, expected=4, started=now)) == 0.96
          and hud.progress(hud.View("working", steps=2, started=now)) is None)
    check("the clock reads like a mission timer", hud.clock(63.42) == "T+01:03.4" and hud.clock(0) == "T+00:00.0")
    fnt = hud.font("body", 14)
    lines = hud.wrap("one two three four five six seven eight nine ten eleven twelve", fnt, 80, 2)
    check("long text wraps and is cut with an ellipsis", len(lines) == 2 and lines[-1].endswith("…")
          and all(fnt.getlength(line) <= 80 for line in lines))
    check("talking and notices use the notice look, everything else the task runner",
          hud.View("talking").look == "notice" and hud.View("notice").look == "notice"
          and hud.View("done").look == "task" and hud.View("done", look="notice").look == "notice")


def layout_checks():
    size = (380, 248)
    for percent in (100, 125, 150):
        scale = percent / 100
        screen = ScreenBounds(0, 0, 1920, 1040, scale, scale)
        check(f"the card opens top-left at {percent} percent",
              corner_position(screen, size) == (round(20 * scale),) * 2)
    screen = ScreenBounds(0, 0, 1920, 1040)
    check("the bottom-left place sits on the bottom inset",
          corner_position(screen, size, "bottom_left") == (20, 1040 - 20 - 248))
    check("the right-hand places sit on the right inset",
          corner_position(screen, size, "top_right") == (1920 - 20 - 380, 20))
    tiny = ScreenBounds(0, 0, 300, 200)
    check("on a display smaller than the card it stays on screen from the top-left",
          corner_position(tiny, size, "bottom_right") == (0, 0))
    second = ScreenBounds(-1920 + 60, 48, 0, 1080, 1.25, 1.25)
    check("it keeps its inset from a left or top taskbar on a second monitor",
          corner_position(second, size) == (-1860 + 25, 48 + 25))

    near_top_left = drag_area(None, (60, 60))
    check("the pointer near the card sends it down the left side first",
          dodge_corner(screen, "top_left", near_top_left, size) == "bottom_left")
    near_bottom_left = drag_area(None, (60, 1000))
    check("from the bottom-left it goes back up, still on the left",
          dodge_corner(screen, "bottom_left", near_bottom_left, size) == "top_left")
    down_the_left = drag_area((10, 10), (300, 1030))  # a drag down the whole left side
    check("a drag down the left side sends it to the right",
          dodge_corner(screen, "top_left", down_the_left, size) == "top_right")
    everywhere = (-100, -100, 3000, 3000)
    check("with nowhere free it stays put rather than jump about",
          dodge_corner(screen, "top_left", everywhere, size) == "top_left")

    escape = DoublePress(0.8)
    check("one Esc does nothing: other programs use it all day", escape.press(10.0) is False)
    check("a second Esc within the moment stops Winston", escape.press(10.5) is True)
    check("the pair is used up, so a third press starts over", escape.press(10.9) is False)
    slow = DoublePress(0.8)
    check("two slow presses are not a double press", slow.press(1.0) is False and slow.press(2.0) is False)

    check("every phase has a label, the hint names both ways to stop, and finished cards fade",
          set(hud.LABELS) == screenoverlay.ACTIVITY_PHASES == set(hud.PHASES)
          and "ESC TWICE" in hud.HINTS["working"] and "TAP MY HEAD" in hud.HINTS["working"]
          and "MUTED" in hud.HINTS["notice"]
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
        w.store.receive("job-20261220-62b2e4042a", "test_steps",
                        {"folder": "work-documents", "_permission": {"approved": True}}, "live")
        with patch.dict("winston.worker.JOB_KINDS", {"test_steps": three_steps}):
            w._execute(Pi(), w.store.get("job-20261220-62b2e4042a"))
        phases = [a[0] for a, _ in shown]
        opening = shown[0][1].get("task") or {}
        check("the card opens fresh with the task, follows each step and ends with the result",
              shown[0][0] == ("working", "Working on a task…") and shown[0][1].get("fresh") is True
              and phases[1:4] == ["working"] * 3 and shown[-1][0] == ("done", "Note written"), str(shown))
        check("the task runner is told the call (without approval plumbing), the short job id and the "
              "steps the last run took",
              opening.get("call") == 'test_steps(folder="work-documents")' and opening.get("job") == "62b2e4"
              and opening.get("expected") == 3, str(opening))
        check("the step count is remembered for next time", w.cfg.get("typical_steps", {}).get("test_steps") == 3)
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

    noticed = []
    w.cfg.set("winston_muted", True)
    with patch("winston.worker.screenoverlay.notice", side_effect=lambda *a: noticed.append(a)), \
            patch("winston.worker.screenoverlay.activity", side_effect=lambda *a, **k: shown.append((a, k))):
        shown.clear()
        acks = Pi()
        w._on_event(acks, {"id": "said-4", "kind": "winston_said", "payload": {"text": "Antonio replied.", "first": True}})
        w._on_event(acks, {"id": "said-5", "kind": "winston_said", "payload": {"done": True}})
        check("while muted, what Winston would say shows as a notice instead of a spoken subtitle",
              noticed == [("", "Antonio replied.")] and shown == []
              and [m["id"] for m in acks.sent if m["op"] == "event_ack"] == ["said-4", "said-5"])
    w.cfg.set("winston_muted", False)
    check("JobCancelled is a job error with its own status", JobCancelled("x").status == "cancelled")

    call = task_call("send_mail", {"to": "antonio@sectionalts.co", "body": "x" * 90, "attachments": ["a", "b"],
                                   "_permission": {}, "reply_id": "r1", "meta": {"a": 1}, "draft": True})
    check("the call line leaves out plumbing and shortens long values",
          call.startswith('send_mail(to="antonio@sectionalts.co", body="') and "…" in call
          and "attachments=[2 items]" in call and "_permission" not in call and "reply_id" not in call
          and call.endswith(", …)"), call)


def mute_checks():
    from types import SimpleNamespace

    from winston.desktop import DesktopHelper
    from winston.server import App

    cfg = Cfg()
    events = []
    worker = SimpleNamespace(event=lambda text, level="info": events.append(text), store=None)
    toasts = []
    tray = SimpleNamespace(icon=SimpleNamespace(visible=True), notify=lambda message, title="Winston": toasts.append((title, message)))
    app = SimpleNamespace(cfg=cfg, worker=worker, tray=tray)
    helper = DesktopHelper(app)
    noticed = []
    with patch("winston.screenoverlay.notice", side_effect=lambda title, text: noticed.append((title, text)) or "shown"):
        helper._execute({"kind": "desktop_notification", "payload": {"title": "Mail", "message": "Antonio replied."}})
        check("unmuted, notifications stay Windows toasts", toasts == [("Mail", "Antonio replied.")] and noticed == [])
        App.action(SimpleNamespace(worker=worker, cfg=cfg), "mute", {"muted": True})
        check("Mute Winston is saved and logged", cfg.get("winston_muted") is True and "muted" in events[-1])
        helper._execute({"kind": "desktop_notification", "payload": {"title": "Mail", "message": "Antonio replied."}})
        cfg.set("listening_available", True)
        helper._execute({"kind": "listening_notification", "payload": {"active": True}})
        check("muted, his notifications show on the card instead",
              noticed == [("Mail", "Antonio replied."), ("Microphone", "Listening.")] and len(toasts) == 1, str(noticed))
    with patch("winston.screenoverlay.notice", return_value=None):
        helper._execute({"kind": "desktop_notification", "payload": {"title": "Mail", "message": "Second."}})
        check("if the card cannot show it (screen analysis has the overlay), the toast still goes out",
              toasts[-1] == ("Mail", "Second."))
    App.action(SimpleNamespace(worker=worker, cfg=cfg), "mute", {"muted": False})
    check("unmuting is saved too", cfg.get("winston_muted") is False)
    from winston.config import DEFAULTS
    check("a new install starts unmuted", DEFAULTS["winston_muted"] is False and DEFAULTS["typical_steps"] == {})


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
    task_runner_checks()
    drawing_checks()
    layout_checks()
    worker_checks()
    mute_checks()
    gate_checks()
    whatsapp_checks()
    passed = sum(RESULTS)
    print(f"RESULTS: {passed}/{len(RESULTS)} PASS")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
