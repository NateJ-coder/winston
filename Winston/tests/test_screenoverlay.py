"""Typed screen overlay state and lifecycle checks."""
from __future__ import annotations

import queue
import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston.screenoverlay import OverlayController  # noqa: E402
from winston.screencoord import ScreenBounds  # noqa: E402
from winston.screenui import answer_layout  # noqa: E402


RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" - {detail}" if detail else ""), flush=True)


def inside(inner, outer):
    return (outer[0] <= inner[0] and outer[1] <= inner[1]
            and inner[0] + inner[2] <= outer[0] + outer[2]
            and inner[1] + inner[3] <= outer[1] + outer[3])


def work_area(bounds):
    return bounds.left, bounds.top, bounds.width, bounds.height


class Thread:
    def is_alive(self):
        return True


def main():
    controller = OverlayController()
    with patch("winston.screenui.start_overlay", return_value=Thread()) as start:
        stop = controller.watching(8)
        check("watching has one typed state and one lazy renderer",
              controller.state.phase == "watching"
              and controller.state.watch_seconds == 8
              and start.call_count == 1)
        stop()
        check("watch completion returns to idle without retaining dialogue",
              controller.state.phase == "idle" and not controller.state.dialogue)

        bundle = {
            "whole_screen": {"path": "whole.png"},
            "selection": {"path": "crop.png"},
            "physical_bounds": [10, 20, 300, 220],
        }
        controller.selection(bundle, "Initial context")
        controller.append("Streaming answer text", "speaking")
        check("selection state is conversation-first and keeps compact evidence references",
              controller.state.phase == "speaking"
              and controller.state.whole_path == "whole.png"
              and controller.state.selection_path == "crop.png"
              and controller.state.selection_bounds == (10, 20, 300, 220)
              and "Initial context" in controller.state.dialogue
              and "Streaming answer text" in controller.state.dialogue)
        controller.close()
        check("close clears visible evidence and dialogue",
              controller.state.phase == "idle"
              and controller.state.whole_path is None
              and controller.state.selection_path is None
              and controller.state.selection_bounds is None
              and not controller.state.dialogue)

        stop = controller.selecting()
        selecting = controller.state.phase
        check("an unanswered dismissal is reported as unconfirmed",
              selecting == "selecting" and stop(timeout=0.05) is False
              and controller.state.phase == "idle")

    def renderer(delay):
        def start(events):
            def run():
                while True:
                    try:
                        state = events.get(timeout=2)
                    except queue.Empty:
                        return
                    if state.painted:
                        time.sleep(delay)
                        state.painted.set()
            thread = threading.Thread(target=run, daemon=True)
            thread.start()
            return thread
        return start

    with patch("winston.screenui.start_overlay", side_effect=renderer(0)):
        controller = OverlayController()
        stop = controller.selecting()
        check("a dismissal the renderer confirms is reported as clear", stop(timeout=2) is True)
        stop = controller.selecting()
        controller.append("An answer that arrived during the drag", "ready")
        check("an answer shown during the drag is cleared before capture too",
              stop(timeout=2) is True and controller.state.phase == "idle"
              and not controller.state.dialogue)
    with patch("winston.screenui.start_overlay", side_effect=renderer(0.6)):
        controller = OverlayController()
        late = controller.selecting()(timeout=0.1)
        pending = controller.state.painted
        controller.observation("Nothing captured", phase="not_captured")
        check("a late renderer cannot confirm after the deadline or through a newer card",
              late is False and pending is not None and controller.state.painted is None)
    with patch("winston.screenui.start_overlay", return_value=Thread()):
        controller = OverlayController()
        controller.selection({"selection": {"path": "a.png"}}, "One moment.")
        controller.answer("An invoice.", "Claude worked this out.", "a.png")
        check("the answer replaces 'one moment' and says where it came from",
              controller.state.phase == "ready" and controller.state.dialogue == "An invoice."
              and controller.state.source == "Claude worked this out." and controller.state.selection_path == "a.png")
        controller.selection({"selection": {"path": "b.png"}}, "One moment.")
        check("an answer about something he showed earlier is dropped",
              controller.answer("Late.", "", "a.png") is None and controller.state.dialogue == "One moment.")
        controller.close()
        check("so is one that arrives after he closed the card",
              controller.answer("Late.", "", "b.png") is None and controller.state.phase == "idle")

        stops = []
        controller.on_stop(stops.append)
        done = controller.watching(8)
        check("Esc twice stops the watching", controller.request_stop("esc") and controller.watch_stopped.is_set() and stops == ["esc"])
        done()
        controller.watching(8)
        check("the next watch starts fresh", not controller.watch_stopped.is_set())

    for percent, expected in ((100, (20, 20, 420, 520)), (125, (25, 25, 525, 624)), (150, (30, 30, 630, 624))):
        scale = percent / 100
        place = answer_layout(ScreenBounds(0, 0, 1920, 1040, scale, scale), 5000)
        check(f"the answer opens top-left and never fills the screen at {percent} percent", place == expected, str(place))
    small = [ScreenBounds(0, 0, width, height, scale, scale)
             for width, height in ((1366, 728), (1280, 680), (1024, 560), (480, 320))
             for scale in (1.0, 1.25, 1.5)]
    check("it fits smaller displays and leaves most of their height free",
          all(inside(answer_layout(b, 5000), work_area(b)) and answer_layout(b, 5000)[3] <= round(b.height * 0.6) for b in small))
    taskbar = ScreenBounds(-1920 + 60, 48, 0, 1080, 1.25, 1.25)
    check("it keeps its inset from a left or top taskbar on a second monitor",
          answer_layout(taskbar, 200)[:2] == (-1860 + 25, 48 + 25))
    screen = ScreenBounds(0, 0, 1920, 1040)
    places = [answer_layout(screen, 140, area)[:2] for area in (
        (40, 700, 500, 1000), (10, 10, 400, 300), (0, 0, 1920, 400), (0, 0, 1920, 1040))]
    check("it leaves top-left only when it would cover the part he chose",
          places == [(20, 20), (1480, 20), (20, 880), (20, 20)], str(places))

    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"RESULTS: {passed}/{len(RESULTS)} PASS")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
