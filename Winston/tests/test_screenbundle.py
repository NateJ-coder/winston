"""Offline screen bundle, bounded watch and Pi double-tap checks."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from winston import screenbundle  # noqa: E402


RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" — {detail}" if detail else ""), flush=True)


def busy_watch():
    now = [0.0]
    captures = []

    def capture(**_):
        captures.append(now[0])
        return Image.new("RGB", (4, 4), (len(captures), 0, 0))

    def sleep(seconds):
        now[0] += seconds

    with tempfile.TemporaryDirectory() as folder, \
            patch.dict("os.environ", {"WINSTON_HOME": folder}), \
            patch.object(screenbundle, "_delete_later"), \
            patch.object(screenbundle.time, "time", side_effect=lambda: now[0]), \
            patch.object(screenbundle.time, "sleep", side_effect=sleep), \
            patch.object(screenbundle.ImageGrab, "grab", side_effect=capture):
        watched = screenbundle.watch_frames(duration=30, interval=0.5)
    return now[0], len(watched["frames"]), captures[-1], watched["interval"]


def test_busy_screen_is_watched_for_the_full_requested_period():
    elapsed, frames, last, interval = busy_watch()
    assert elapsed == 30
    assert frames <= 12
    assert last >= 27
    assert interval == 2.5


def main():
    stage = Path(tempfile.mkdtemp(prefix="winston-screen-bundle-"))
    with patch.dict("os.environ", {"WINSTON_HOME": str(stage)}):
        image = Image.new("RGB", (1600, 900), "white")
        with patch.object(screenbundle.ImageGrab, "grab", return_value=image), \
             patch("win32api.GetSystemMetrics", side_effect=lambda code: {
                 76: 0, 77: 0, 78: 1600, 79: 900,
             }.get(code, 0)):
            bundle = screenbundle.create_selection_bundle([100, 100, 700, 500])
        check("selection bundle contains whole screen and crop with hashes",
              Path(bundle["whole_screen"]["path"]).is_file()
              and Path(bundle["selection"]["path"]).is_file()
              and bundle["whole_screen"]["sha256"] != bundle["selection"]["sha256"]
              and bundle["selection"]["width"] == 600
              and bundle["selection"]["height"] == 400)
        check("latest bundle is available for the separate description tool",
              screenbundle.latest()["whole_screen"]["sha256"] == bundle["whole_screen"]["sha256"])

        changed = Image.new("RGB", (640, 360), "blue")
        later = Image.new("RGB", (640, 360), "red")
        captures = iter([changed, changed, later, later, later])
        with patch.object(screenbundle.ImageGrab, "grab", side_effect=lambda **_: next(captures)):
            watched = screenbundle.watch_frames(duration=1.05, interval=0.5)
        check("watch is bounded and records only changed frames",
              watched["kind"] == "screen_watch" and len(watched["frames"]) == 2
              and watched["expires"] > watched["created"])
        elapsed, frames, last, interval = busy_watch()
        check("busy screen is sampled throughout the requested watch", elapsed == 30 and frames <= 12 and last >= 27 and interval == 2.5)

    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"RESULTS: {passed}/{len(RESULTS)} PASS")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
