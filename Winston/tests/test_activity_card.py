"""The activity card: what Winston is doing or saying on the PC, and the two ways to stop him.

Covers the card's state (controller), where it sits and how it dodges the pointer (pure layout),
double Esc, what waits for his answer, a job stopping at its next step, the Pi answering a head tap through progress reports,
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
os.environ["WINSTON_IGNORE_CALLS"] = "1"      # a call on this PC must not change what the tests see
import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston import hud, screenoverlay  # noqa: E402
from winston.screencoord import ScreenBounds  # noqa: E402
from winston.screenoverlay import MAX_LINES, OverlayController  # noqa: E402
from winston.screenui import DoublePress, FADE_AFTER, corner_position, dodge_corner, drag_area, reading_time, strength, under  # noqa: E402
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


def card_checks():
    with patch("winston.screenui.start_overlay", return_value=Thread()):
        card = OverlayController()
        card.activity_enabled = True
        card.activity("working", "Looking for “levy”", fresh=True, task={"expected": 3})
        s = card.state
        check("a task opens with what it is about and the steps its last run took",
              s.look == "task" and s.title == "Looking for “levy”" and s.expected == 3 and s.steps == 0 and s.started)
        for text in ("Finding the folder", "Finding the folder", "Reading the files"):
            card.activity("working", text)
        check("each new step counts once", card.state.steps == 2)
        card.notice("Mail", "Antonio replied")
        s = card.state
        check("a notification during a task joins the card and leaves the current step on show",
              s.phase == "working" and s.aside == "Mail: Antonio replied"
              and s.dialogue.endswith("Reading the files") and s.steps == 2)
        card.activity("working", "Stopping as soon as this step ends.", note=True)
        check("a note is shown without counting as a step",
              card.state.steps == 2 and card.state.dialogue.endswith("step ends."))
        card.activity("done", "Found 3 possible files.", task={"title": "Looked for “levy”"})
        s = card.state
        check("the end gives the result and its own title, and the clock stops",
              s.phase == "done" and s.title == "Looked for “levy”" and s.ended >= s.started and not s.aside)

        card.activity("talking", "Good morning, Craige.")
        card.activity("talking", "You have two meetings.")
        card.activity("done", "")
        s = card.state
        check("speech gets the notice look and keeps it when it ends",
              s.look == "notice" and s.phase == "done" and s.ended
              and s.dialogue == "Good morning, Craige.\n\nYou have two meetings.")
        card.notice("Mail", "Antonio replied about the Azores financials.")
        s = card.state
        check("a notification opens its own card",
              s.phase == "notice" and s.look == "notice" and s.title == "Mail"
              and s.dialogue == "Antonio replied about the Azores financials.")
        card.observation("One moment.", phase="analyzing")
        check("a notification never covers looking at the screen, so the caller uses a Windows one",
              card.notice("Mail", "x") is None and card.state.phase == "analyzing")
        talk = OverlayController()
        talk.activity_enabled = True
        talk.speech("Right away.", first=True)
        talk.activity("working", "Finding the Azores levies", fresh=True, task={"expected": 3})
        s = talk.state
        check("a job that starts while he speaks takes the card and keeps his words on it",
              s.phase == "working" and s.look == "task" and s.aside == "Right away." and s.speaking)
        talk.speech("", over="done")
        talk.speech("One moment, I'm reading them.", first=True)
        s = talk.state
        check("speaking during a job never takes the job's card away",
              s.phase == "working" and s.title == "Finding the Azores levies" and s.aside == "One moment, I'm reading them." and s.speaking)
        talk.speech("", over="done")
        s = talk.state
        check("and the end of his words is not the end of the job", s.phase == "working" and not s.speaking and not s.ended)
        talk.speech("And", first=True)
        talk.speech("I'll be quiet.", over="stopped")
        check("cutting him off doesn't say the job stopped", talk.state.phase == "working" and not talk.state.speaking)
        talk.activity("done", "Found 3 files.")
        talk.speech("", over="done")
        check("a late end of speech leaves the job's result alone", talk.state.phase == "done" and talk.state.dialogue.endswith("Found 3 files."))
        talk.speech("I found three files.", first=True)
        talk.activity("working", "Opening the first")
        check("work after speech gets its own card", talk.state.look == "task" and talk.state.phase == "working")
        talk.close()
        talk.speech("Good morning.", first=True)
        with patch("winston.screenoverlay.time.time", return_value=time.time() + 60):
            check("if word that he finished gets lost, nobody thinks he is still speaking",
                  not talk.state.speaking and talk.request_stop("tap") is False)
        quiet = OverlayController()
        check("with the card off, nothing is shown and the caller is told",
              quiet.notice("Mail", "x") is None and quiet.ask("a", "x") is False)

        sent = []
        card._send = sent.append
        check("what waits for him is separate from the card, and is taken away by its id",
              card.ask("a1", "Open  the complaints", "I need your OK", 60) is True and card.answered("a1") is None
              and [(a.id, a.title, a.label) for a in sent] == [("a1", "Open the complaints", "I need your OK"), ("a1", "", "I need your OK")]
              and 55 < sent[0].until - time.time() <= 60 and card.state.phase == "analyzing")


def contrast(a, b):
    def light(colour):
        parts = [v / 255 / 12.92 if v <= 10 else ((v / 255 + 0.055) / 1.055) ** 2.4 for v in colour]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]
    high, low = sorted((light(a), light(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def drawing_checks():
    now = time.time()
    working = hud.View("working", ("a", "Reading the files"), "Looking for “levy”", 2, 4, now - 3)
    finished = hud.View("done", ("a", "Found 3 possible files."), "Looked for “levy”", 2, 4, now - 3, now - 1)
    note = hud.View("notice", ("Antonio replied about the Azores financials.",), "Mail", started=now)
    watching = hud.View("watching", started=now, seconds=9.5)
    for scale in (1.0, 1.25, 1.5):
        painter = hud.Hud(scale)
        widths = {painter.frame(v, now).width for v in (working, finished, note)}
        check(f"every card is the same width, at the monitor's scale ({scale})", widths == {round(hud.WIDTH * scale) + 2 * round(hud.MARGIN * scale)}, str(widths))
        ask, later = hud.ask_card(hud.Ask("a", "Open the complaints for Practice Court"), 1, scale)
        check(f"the card that asks has a place to say Later ({scale})",
              ask.width == round(hud.WIDTH * scale) + 2 * round(hud.MARGIN * scale) and 0 < later[0] < later[2] < ask.width and 0 < later[1] < later[3] <= ask.height)
    painter = hud.Hud(1.0)
    for name, view in (("working", working), ("done", finished), ("notice", note)):
        check(f"nothing on the {name} card moves", painter.frame(view, now).tobytes() == painter.frame(view, now + 1.5).tobytes())
    first, later = painter.frame(watching, now), painter.frame(watching, now + 5)
    check("only the countdown changes while he watches, and the card keeps its size",
          first.size == later.size and first.tobytes() != later.tobytes() and watching.left(now) == 10 and watching.left(now + 20) == 0)
    middle = painter.frame(working, now).getchannel("A").getpixel((hud.WIDTH - 40, 60))
    check("the glass is dark enough to read over any page", middle >= 0.9 * 255, str(middle))
    a = hud.SURFACE_ALPHA / 255
    over_white = tuple(round(c * a + 255 * (1 - a)) for c in hud.SURFACE_TOP)      # the lightest the glass gets
    check("every colour of text is easy to read on it, even over a white page",
          all(contrast(c, over_white) >= 4.5 for c in (hud.IVORY, hud.SOFT, hud.SKY, hud.AMBER, hud.GREEN))
          and contrast(hud.CORAL, over_white) >= 4 and contrast(hud.IVORY, over_white) >= 7 and contrast(hud.IVORY, hud.SADDLE) >= 4.5)
    marks = {name: hud.symbol(name, 40, (255, 255, 255)).tobytes()
             for name in ("working", "done", "problem", "waiting", "stopped", "watching", "selecting")}
    check("each state has its own shape, not only its own colour", len(set(marks.values())) == len(marks))
    long = hud.View("problem", ("a", "word " * 400), "title " * 60, started=now, ended=now)
    check("very long text is cut, not allowed to fill the screen", painter.frame(long, now).height < 330)

    check("progress follows finished steps against the last run, and says nothing when it can't know",
          hud.progress(working) == 0.25 and hud.progress(finished) == 1.0
          and hud.progress(hud.View("working", steps=9, expected=4, started=now)) is None
          and hud.progress(hud.View("working", steps=2, started=now)) is None)
    fnt = hud.font("body", 14)
    lines = hud.wrap("one two three four five six seven eight nine ten eleven twelve", fnt, 80, 2)
    check("long text wraps and is cut with an ellipsis", len(lines) == 2 and lines[-1].endswith("…")
          and all(fnt.getlength(line) <= 80 for line in lines))
    check("talking and notifications use the notice look, looking at the screen the one-line look",
          hud.View("talking").look == "notice" and hud.View("notice").look == "notice" and hud.View("done").look == "task"
          and hud.View("selecting").look == "status" and hud.View("done", look="notice").look == "notice")


def layout_checks():
    size = (376, 248)
    for percent in (100, 125, 150):
        scale = percent / 100
        screen = ScreenBounds(0, 0, 1920, 1040, scale, scale)
        check(f"the card opens top-left at {percent} percent",
              corner_position(screen, size) == (round(20 * scale),) * 2)
    screen = ScreenBounds(0, 0, 1920, 1040)
    check("the bottom-left place sits on the bottom inset",
          corner_position(screen, size, "bottom_left") == (20, 1040 - 20 - 248))
    check("the right-hand places sit on the right inset",
          corner_position(screen, size, "top_right") == (1920 - 20 - 376, 20))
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

    check("every phase has a label, and the hint names both ways to stop",
          set(hud.LABELS) == screenoverlay.ACTIVITY_PHASES == set(hud.PHASES)
          and "Esc twice" in hud.HINTS["working"] and "tap my head" in hud.HINTS["working"])
    short, long = (hud.View("done", ("x", "word " * n)) for n in (3, 60))
    check("finished cards stay long enough to read, and work or speech never fades",
          reading_time(short) == FADE_AFTER["done"] == 8.0 and reading_time(long) > 25
          and reading_time(hud.View("working")) is None and reading_time(hud.View("talking")) is None)
    check("things arrive quickly, stay solid, then leave",
          strength(0, 0) == 0 and strength(.09, 0) > .8 and strength(1, 0) == 1 and strength(5, 0, 5) == 1
          and 0 < strength(5.3, 0, 5) < strength(5.1, 0, 5) < 1 and strength(6, 0, 5) == 0)
    check("with Windows' animations off they are there or they aren't",
          strength(0, 0, moving=False) == 1 and strength(4.99, 0, 5, False) == 1 and strength(5, 0, 5, False) == 0)
    check("the microphone tag sits just under a card that has the corner",
          under((20, 20), (96, 34), [(20, 20, 396, 140)], 8) == (20, 148) and under((20, 20), (96, 34), [], 8) == (20, 20))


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
              shown[0][0] == ("working", "Working on a task") and shown[0][1].get("fresh") is True
              and phases[1:4] == ["working"] * 3 and shown[-1][0] == ("done", "Note written"), str(shown))
        check("the card is told how many steps the last run took, and no code or job number",
              opening == {"expected": 3}, str(opening))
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
              shown[-1][0][0] == "problem" and "Nate can see" in shown[-1][0][1] and "ValueError" not in shown[-1][0][1])
        shown.clear()

        acks = Pi()
        hear = patch("winston.worker.screenoverlay.speech", side_effect=lambda *a, **k: shown.append((a, k)))
        hear.start()
        w._on_event(acks, {"id": "said-1", "kind": "winston_said", "payload": {"text": "Good  morning.", "first": True}})
        w._on_event(acks, {"id": "said-2", "kind": "winston_said", "payload": {"text": "You have two meetings."}})
        w._on_event(acks, {"id": "said-3", "kind": "winston_said", "payload": {"done": True}})
        hear.stop()
        check("lines Winston speaks on the Pi show as subtitles, then the card finishes",
              [(a[0], k.get("first", False), k.get("over", "")) for a, k in shown]
              == [("Good morning.", True, ""), ("You have two meetings.", False, ""), ("", False, "done")]
              and [m["id"] for m in acks.sent if m["op"] == "event_ack"] == ["said-1", "said-2", "said-3"])

    asked, queued = [], []
    with patch("winston.worker.screenoverlay.ask", side_effect=lambda *a: asked.append(a) or True), \
            patch("winston.worker.winutil.presenting", return_value=False) as presenting, \
            patch.object(w.store, "enqueue_desktop_request", side_effect=lambda *a: queued.append(a)):
        item = {"id": "approval-7", "request_id": "r7", "tool": "screen_observe", "scope_sha256": "a" * 64,
                "action": {"kind": "screen_observe", "inputs": {"question": "What is this?"}}}
        w.cfg.values["device_id"] = "win"
        w._on_approval_request(dict(item))
        w._on_approval_request(dict(item))
        check("a request for his OK shows once, in plain words, for as long as it lasts",
              asked == [("approval-7", "Look at your screen once?", "I need your OK", 60)] and queued == [], str(asked))
        presenting.return_value = True
        w._on_approval_request({**item, "id": "approval-8", "tool": "browser_task",
                                "action": {"inputs": {"site": "WeConnectU", "task": "Open the complaints"}}})
        check("while he presents, Windows holds it instead of a card on the big screen",
              len(asked) == 1 and queued[0][1:] == ("desktop_notification", {"title": "I need your OK", "message": "Open the complaints", "needs_him": True}))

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
    note = {"kind": "desktop_notification", "payload": {"title": "Mail", "message": "Antonio replied."}}
    with patch("winston.screenoverlay.notice", side_effect=lambda title, text: noticed.append((title, text)) or "shown"), \
            patch("winston.winutil.presenting", return_value=False) as presenting:
        helper._execute(note)
        check("notifications show on Winston's own card", toasts == [] and noticed == [("Mail", "Antonio replied.")])
        presenting.return_value = True
        helper._execute(note)
        check("while he presents or fills the screen, Windows keeps them for later",
              toasts == [("Mail", "Antonio replied.")] and len(noticed) == 1)
        App.action(SimpleNamespace(worker=worker, cfg=cfg), "mute", {"muted": True})
        check("Mute Winston is saved and logged", cfg.get("winston_muted") is True and "muted" in events[-1])
    with patch("winston.screenoverlay.notice", return_value=None), patch("winston.winutil.presenting", return_value=False):
        helper._execute({"kind": "desktop_notification", "payload": {"title": "Mail", "message": "Second."}})
        check("if the card is busy with the screen, the Windows notification still goes out",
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
    check("a tap from before the job does not stop it", first == {"ok": True, "stop": False, "how": "tap"})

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
    card_checks()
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
