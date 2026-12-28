"""Windows microphone routing without opening capture devices."""
from __future__ import annotations

import sys
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from winston import audio  # noqa: E402
from winston.desktop import DesktopHelper, UnsupportedDesktopAction  # noqa: E402
from winston.localvoice import DeskVoice  # noqa: E402
from winston.server import App  # noqa: E402


RESULTS = []


def check(name, value):
    RESULTS.append(bool(value))
    print(f"{'PASS' if value else 'FAIL'} {name}")


class Config:
    def __init__(self):
        self.values = {}

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value


def endpoint(name, device_id, stream_index, *, default=False):
    return {
        "id": device_id, "name": name, "stream_index": stream_index,
        "channels": 2, "default": default, "duplicated_name": False,
    }


def main():
    cfg = Config()
    router = audio.Audio(cfg)
    first = endpoint("Laptop microphone", "stable-a", 9, default=True)
    second = endpoint("USB microphone", "stable-b", 11)
    listed = [first, second]
    with patch.object(audio, "devices", return_value=listed):
        status = router.status()
        check("Follow mode is the default and follows Windows multimedia input",
              status["mode"] == "follow" and status["default_device"]["id"] == "stable-a"
              and not status["active"])
        configured = router.configure("pinned", "stable-b")
        check("pinning persists the endpoint ID and friendly name without capture",
              cfg.values["audio_input_device_id"] == "stable-b"
              and configured["configured_device"]["name"] == "USB microphone"
              and not configured["active"])
        check("pinned routing stays on the endpoint when the Windows default changes",
              router._resolve()["id"] == "stable-b")
        check("enumeration does not start recording", status["samples"] == 0 and not status["active"])

    missing = [endpoint("Laptop microphone", "stable-a", 9, default=True)]
    with patch.object(audio, "devices", return_value=missing), \
         patch.object(router, "_consume") as consume:
        router.start("mic_test")
        time.sleep(.1)
        waiting = router.status()
        router.stop()
    check("a missing pinned microphone remains remembered and visibly waits",
          waiting["state"] == "waiting" and waiting["waiting"]
          and waiting["configured_device"]["id"] == "stable-b"
          and not consume.called)

    with patch.object(audio, "devices", return_value=listed), \
         patch.object(router, "_consume", side_effect=lambda *_: time.sleep(.2)):
        started = router.status()
        router.start("wake_listener")
        time.sleep(.02)
        router.stop()
    check("the same router starts future listeners explicitly and shuts them down",
          started["listener"]["implemented"] is False
          and router.status()["state"] == "idle")

    check("the main Windows role is documented rather than the communications default",
          "multimedia" in router.status()["role"] and "not the communications" in router.status()["role"])

    class StuckThread:
        def is_alive(self):
            return True

        def join(self, timeout=None):
            pass

    router._thread = StuckThread()
    try:
        router.stop()
    except audio.CaptureError as exc:
        stop_failed = exc.code == "stop_timeout"
    else:
        stop_failed = False
    check("a timed-out capture stop remains busy rather than permitting another microphone owner",
          stop_failed and router.busy() and router._state["active"])

    class StuckVoiceProcess:
        def poll(self):
            return None

        def terminate(self):
            pass

        def wait(self, timeout=None):
            raise subprocess.TimeoutExpired("fixture", timeout)

    fallback = DeskVoice(SimpleNamespace(cfg=Config()))
    fallback.process = StuckVoiceProcess()
    try:
        fallback.stop()
    except RuntimeError:
        stop_failed = True
    else:
        stop_failed = False
    check("a timed-out desk voice stop retains ownership until the process exits",
          stop_failed and fallback.active())

    starts = []

    class FakeAudio:
        active = False

        def busy(self):
            return self.active

        def start(self, purpose):
            time.sleep(.02)
            self.active = True
            starts.append(purpose)
            return {"active": True}

    class FakeVoice:
        listening = False

        def active(self):
            return self.listening

        def start(self):
            time.sleep(.02)
            self.listening = True
            starts.append("desk")

    app = App.__new__(App)
    app.cfg = Config()
    app.worker = SimpleNamespace(event=lambda *_: None, desk_talk=lambda do: "")
    app.microphone_lock = threading.RLock()
    app.audio = FakeAudio()
    app.desktop = DesktopHelper(app)
    app.desktop.voice = FakeVoice()
    barrier = threading.Barrier(2)
    outcomes = []

    def start_meter():
        barrier.wait()
        outcomes.append(app.action("microphone-test-start", {}))

    def start_voice():
        barrier.wait()
        try:
            app.desktop._execute({"kind": "touch_listen_wake", "payload": {}})
            outcomes.append({"active": True})
        except UnsupportedDesktopAction as exc:
            outcomes.append({"error": str(exc)})

    threads = [threading.Thread(target=start_meter), threading.Thread(target=start_voice)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    check("a tap never opens this PC's microphone, so it cannot collide with a microphone test",
          len(starts) == 1 and "desk" not in starts and len(outcomes) == 2 and not any("error" in result for result in outcomes))

    app.cfg.set("meeting_prompt_pending", True)
    app.audio.active = False
    app.desktop.voice.listening = False
    result = app.action("microphone-test-start", {})
    check("a meeting confirmation prevents a new microphone test",
          "error" in result and len(starts) == 1)
    print(f"\n{sum(RESULTS)}/{len(RESULTS)} passed")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
