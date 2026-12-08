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

from winston.screenoverlay import OverlayController  # noqa: E402
from winston.screencoord import ScreenBounds  # noqa: E402
from winston.screenui import (  # noqa: E402
    draw_eyes, drag_area, gaze_target, overlay_layout,
)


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


def pupil_center(image, box):
    eye = image.convert("L").crop(box)
    lit = [(x, y) for x in range(eye.width) for y in range(eye.height) if eye.getpixel((x, y)) > 190]
    return sum(x for x, _ in lit) / len(lit), sum(y for _, y in lit) / len(lit)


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
    for percent, expected in ((100, (20, 20, 336, 360)), (125, (25, 25, 420, 450)),
                              (150, (30, 30, 504, 540))):
        scale = percent / 100
        bounds = ScreenBounds(0, 0, 1920, 1040, scale, scale)
        panel, eyes = overlay_layout(bounds, True)
        check(f"card is top-left with the eyes in its header at {percent} percent",
              panel == expected and inside(eyes, (*panel[:3], round(42 * scale)))
              and eyes[2:] == (round(40 * scale), round(18 * scale)), f"{panel} {eyes}")
    pill, eyes = overlay_layout(ScreenBounds(0, 0, 1920, 1040), False)
    check("watch status is a small pill in the same place",
          pill == (20, 20, 150, 42) and inside(eyes, pill))

    small = [ScreenBounds(0, 0, width, height, scale, scale)
             for width, height in ((1366, 728), (1280, 680), (1024, 560), (480, 320))
             for scale in (1.0, 1.25, 1.5)]
    check("card fits smaller displays and leaves most of their height free",
          all(inside(overlay_layout(b, True)[0], work_area(b))
              and overlay_layout(b, True)[0][3] <= round(b.height * 0.6) for b in small))
    taskbar = ScreenBounds(-1920 + 60, 48, 0, 1080, 1.25, 1.25)
    check("card keeps its inset from a left or top taskbar on a second monitor",
          overlay_layout(taskbar, True)[0][:2] == (-1860 + 25, 48 + 25))
    check("card shrinks to short content and stops growing at its limit",
          overlay_layout(ScreenBounds(0, 0, 1920, 1040), True, 140)[0][3] == 140
          and overlay_layout(ScreenBounds(0, 0, 1920, 1040), True, 5000)[0][3] == 360)

    screen = ScreenBounds(0, 0, 1920, 1040)
    places = [overlay_layout(screen, True, 140, area)[0][:2] for area in (
        (40, 700, 500, 1000), (10, 10, 400, 300), (0, 0, 1920, 400), (0, 0, 1920, 1040))]
    check("card leaves top-left only when it would cover the selected area",
          places == [(20, 20), (1564, 20), (20, 880), (20, 20)], str(places))

    def pill_at(anchor, pointer):
        return overlay_layout(screen, False, avoid=drag_area(anchor, pointer), pill_width=322)[0][:2]
    check("selecting pill leaves the corner being pointed at or dragged over",
          pill_at(None, (900, 600)) == (20, 20) and pill_at(None, (12, 41)) == (1578, 20)
          and pill_at((10, 500), (900, 10)) == (1578, 20))

    _, eyes = overlay_layout(screen, True)
    size = eyes[2:]
    center = (eyes[0] + size[1] / 2, eyes[1] + size[1] / 2)
    down, right = gaze_target(center, (40, 1000)), gaze_target(center, (1900, 40))
    left_eye = (0, 0, size[1], size[1])
    rest = pupil_center(draw_eyes(size, [(0, 0)] * 2, 1, "#000000"), left_eye)
    low = pupil_center(draw_eyes(size, [down] * 2, 1, "#000000"), left_eye)
    side = pupil_center(draw_eyes(size, [right] * 2, 1, "#000000"), left_eye)
    check("pupils visibly turn down to the bottom-left and across to the right",
          down[1] > 0.99 and right[0] > 0.99
          and low[1] - rest[1] >= 2 and side[0] - rest[0] >= 2, f"{rest} {low} {side}")

    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"RESULTS: {passed}/{len(RESULTS)} PASS")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
