"""Pi gesture recognition and once-only Windows touch dispatch."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

spec = importlib.util.spec_from_file_location("winston_touch", ROOT.parent / "pi" / "winston_touch.py")
winston_touch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(winston_touch)

import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston.desktop import DesktopHelper  # noqa: E402
from winston.config import Config  # noqa: E402
from winston.server import App as ServerApp  # noqa: E402
from winston.store import Store  # noqa: E402
from winston.worker import Worker  # noqa: E402


RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" — {detail}" if detail else ""), flush=True)


class Cfg:
    def __init__(self, shortcuts):
        self.shortcuts = shortcuts

    def get(self, key, default=None):
        if key == "touch_shortcuts":
            return self.shortcuts
        if key == "mode":
            return "demo"
        if key == "camera_checks_enabled":
            return getattr(self, "face_check", False)
        return default


class Transport:
    def __init__(self, worker=None, fail_ack=False):
        self.worker = worker
        self.fail_ack = fail_ack
        self.acks = []

    def request(self, message, timeout=10):
        if message["op"] == "event_ack":
            request = self.worker.store.desktop_request(f"pi-event:{message['id']}") if self.worker else None
            self.acks.append((message["id"], request and dict(request)))
            if self.fail_ack:
                raise RuntimeError("injected acknowledgement failure")
        return {"ok": True}


def sequence(events):
    recogniser = winston_touch.Gestures()
    out = []
    for kind, at in events:
        found = getattr(recogniser, kind)(at)
        out.extend(found)
        if kind == "release":
            out.extend(recogniser.due(at + 0.51))
    return out, recogniser


def make_worker(home, shortcuts):
    with patch.dict(os.environ, {"WINSTON_HOME": str(home)}):
        return Worker(Cfg(shortcuts))


def main():
    one, _ = sequence([("press", 0), ("release", 0.1)])
    check("one tap waits for the double-tap interval, then emits one gesture", one == ["one"])

    recogniser = winston_touch.Gestures()
    found = []
    for kind, at in (("press", 0), ("release", 0.1), ("press", 0.25), ("release", 0.35)):
        found.extend(getattr(recogniser, kind)(at))
    before = list(found) + recogniser.due(0.84)
    found.extend(recogniser.due(0.86))
    check("two taps in the interval emit only a double gesture", not before and found == ["two"])

    slow, _ = sequence([("press", 0), ("release", 0.1), ("press", 0.8), ("release", 0.9)])
    check("two taps outside the interval become two singles", slow == ["one", "one"])

    held = winston_touch.Gestures()
    found = held.press(0) + held.due(2.49) + held.due(2.5) + held.release(4)
    check("a long press emits one held gesture and release adds nothing", found == ["hold"])

    def played(*reads):
        """Raw gpiomon text, as (text, when it was read), through the same steps as the service."""
        rest, gestures, waiting, found = winston_touch.Resting(0, 1000.0), winston_touch.Gestures(), "", []
        for text, now in reads:
            edges, waiting = winston_touch.read_edges(waiting, text, now)
            for level, at in edges:
                if rest.edge(level, at):
                    gestures = winston_touch.Gestures()
                found += gestures.press(at) if level != rest.idle else gestures.release(at)
            found += gestures.due(now)
        return found

    check("a tap whose press and release arrive together is a tap, not a hold",
          played(("rising 1010.0\nfalling 1010.12\n", 1011.0)) == ["one"])
    check("a line cut in half between two reads is still one edge",
          played(("rising 10", 1010.0), ("10.0\nfalling 1010.1", 1010.1), ("2\n", 1010.2), ("", 1011.0)) == ["one"])
    check("a sensor that turns out to rest high is understood from its next touch",
          played(("rising 1001.0\n", 1001.0), ("falling 1150.0\nrising 1150.1\nfalling 1150.3\nrising 1150.4\n", 1151.5)) == ["two"])
    check("a long press doesn't change which way round it is",
          played(("rising 1010.0\n", 1010.0), ("", 1012.6), ("falling 1013.0\n", 1013.0), ("rising 1090.0\nfalling 1090.1\n", 1091.0)) == ["hold", "one"])

    wake = winston_touch.WakeBoundary(30)
    initially_resting = wake.resting(100)
    wake.wake(100)
    check("the first resting gesture is consumed as a wake boundary",
          initially_resting and not wake.resting(120))
    check("background inactivity alone keeps the next touch awake",
          not wake.resting(120) and wake.resting(131))

    denied_presence = [
        {"enabled": True, "status": "no_face", "wake_allowed": False},
        {"enabled": True, "status": "no_face", "wake_allowed": False},
    ]
    resting = winston_touch.WakeBoundary(30)
    first_denied = winston_touch.event_for_gesture(
        "one", 200, device="win-test", idle_level=1, wake=resting,
        presence=lambda: denied_presence.pop(0),
    )
    second_denied = winston_touch.event_for_gesture(
        "one", 201, device="win-test", idle_level=1, wake=resting,
        presence=lambda: denied_presence.pop(0),
    )
    check("two denied wake gestures keep resting and retry presence without shortcuts",
          first_denied["kind"] == second_denied["kind"] == "winston_wake"
          and first_denied["payload"]["status"] == second_denied["payload"]["status"] == "no_face"
          and resting.resting(202))

    camera_off = winston_touch.WakeBoundary(30)
    manual_wake = winston_touch.event_for_gesture(
        "one", 300, device="win-test", idle_level=1, wake=camera_off,
        presence=lambda: {"enabled": False, "status": "disabled", "wake_allowed": True},
    )
    check("camera-off touch wakes without an ordinary shortcut",
          manual_wake["kind"] == "winston_wake"
          and manual_wake["payload"]["status"] == "disabled"
          and manual_wake["payload"]["wake_gesture"] == "one"
          and not camera_off.resting(301))

    matched = winston_touch.event_for_gesture(
        "one", 310, device="win-test", idle_level=1, wake=winston_touch.WakeBoundary(30),
        presence=lambda: {"enabled": True, "status": "match", "wake_allowed": True},
    )
    awake = winston_touch.WakeBoundary(30)
    awake.wake(400)
    deliberate = winston_touch.event_for_gesture(
        "two", 401, device="win-test", idle_level=1, wake=awake,
        presence=lambda: (_ for _ in ()).throw(AssertionError("presence called while awake")),
    )
    check("a successful wake is followed by the saved deliberate gesture",
          matched["kind"] == "winston_wake" and deliberate["kind"] == "touch_double_pressed"
          and deliberate["payload"]["gesture"] == "two")

    home = Path(tempfile.mkdtemp(prefix="winston-touch-"))
    worker = make_worker(home, {"one": "talk", "two": "screen"})
    event = {"id": "event-double", "kind": "touch_double_pressed", "at": 10,
             "payload": {"gesture": "two"}}
    transport = Transport(worker)
    worker._on_event(transport, event)
    stored = worker.store.desktop_request("pi-event:event-double")
    check("double tap resolves to one immutable Today request before acknowledgement",
          stored["kind"] == "open_today" and transport.acks[0][1]["kind"] == "open_today")

    worker.cfg.shortcuts = {"one": "talk", "two": "talk"}
    worker._on_event(transport, event)
    check("replay after a mapping change reuses the recorded action",
          len(worker.store.desktop_requests()) == 1 and worker.store.desktop_requests()[0]["kind"] == "open_today")

    failed = {"id": "event-one", "kind": "touch_pressed", "at": 11, "payload": {"gesture": "one"}}
    try:
        worker._on_event(Transport(worker, fail_ack=True), failed)
    except RuntimeError:
        pass
    check("lost acknowledgement leaves the resolved action durable",
          worker.store.desktop_request("pi-event:event-one")["kind"] == "touch_listen_toggle")
    worker.cfg.shortcuts = {"one": "screen", "two": "none"}
    worker._on_event(Transport(worker), failed)
    check("acknowledgement retry cannot apply a newer shortcut", worker.store.desktop_request(
        "pi-event:event-one")["kind"] == "touch_listen_toggle")

    worker.set_touch_practice(True)
    practice = {"id": "practice-double", "kind": "touch_double_pressed", "at": 12,
                "payload": {"gesture": "two"}}
    worker._on_event(Transport(worker), practice)
    check("practice recognition is persisted as feedback and never launches the shortcut",
          worker.store.desktop_request("pi-event:practice-double")["kind"] == "touch_practice")

    worker.cfg.shortcuts = {"one": "future_tool", "two": "none"}
    unavailable = {"id": "event-future", "kind": "touch_pressed", "at": 13, "payload": {"gesture": "one"}}
    worker.set_touch_practice(False)
    worker._on_event(Transport(worker), unavailable)
    check("legacy editable shortcuts cannot override the authoritative mapping",
          worker.store.desktop_request("pi-event:event-future")["kind"] == "touch_listen_toggle")

    interrupt = winston_touch.interrupt_event(13.1, device="win-test", idle_level=1)
    worker._on_event(Transport(worker), interrupt)
    check("first contact can interrupt speech without toggling a completed gesture",
          worker.store.desktop_request(f"pi-event:{interrupt['id']}")["kind"] == "touch_interrupt"
          and worker.store.desktop_request("pi-event:event-future")["kind"] == "touch_listen_toggle")

    worker.cfg.face_check = True                 # he switched the face check on for this PC
    worker._on_event(Transport(worker), {
        "id": "wake-match", "kind": "winston_wake", "at": 14,
        "payload": {"status": "match", "wake_allowed": True},
    })
    worker._on_event(Transport(worker), {
        "id": "wake-no-face", "kind": "winston_wake", "at": 15,
        "payload": {"status": "no_face", "wake_allowed": False},
    })
    check("a fresh match wakes, while no face is refused with the reason and never exposes content",
          worker.store.desktop_request("pi-event:wake-match")["kind"] == "touch_listen_wake"
          and worker.store.desktop_request("pi-event:wake-no-face")["kind"] == "touch_refused"
          and worker.store.desktop_request("pi-event:wake-no-face")["payload"]["presence"] == "no_face")
    worker.cfg.face_check = False
    worker._on_event(Transport(worker), {
        "id": "wake-unasked", "kind": "winston_wake", "at": 15.5,
        "payload": {"status": "camera_unavailable", "wake_allowed": False},
    })
    check("without the face check, the camera's answer never holds a tap back",
          worker.store.desktop_request("pi-event:wake-unasked")["kind"] == "touch_listen_wake")

    worker._on_event(Transport(worker), {
        "id": "wake-single", "kind": "winston_wake", "at": 16,
        "payload": {"status": "disabled", "wake_allowed": True, "wake_gesture": "one"},
    })
    worker.set_touch_practice(True)
    worker._on_event(Transport(worker), {
        "id": "wake-practice", "kind": "winston_wake", "at": 17,
        "payload": {"status": "disabled", "wake_allowed": True, "wake_gesture": "one"},
    })
    worker.set_touch_practice(False)
    check("a touch while he rests only wakes him, whatever one tap is set to do; tutorial wake remains practice-only",
          worker.store.desktop_request("pi-event:wake-single")["kind"] == "touch_listen_wake"
          and worker.store.desktop_request("pi-event:wake-practice")["kind"] == "touch_practice")

    # ---- the face he taught in Welcome, looked for at a wake only when his PC has the face check on
    from types import SimpleNamespace
    asked = []

    def camera(answer):
        def run(command, **kw):
            asked.append(command)
            if isinstance(answer, Exception):
                raise answer
            return SimpleNamespace(stdout=answer)
        return run
    face = Path(tempfile.mkdtemp(prefix="winston-face-"))
    yes = winston_touch._welcome_face(face, camera(json.dumps({"status": "match"})))
    no = winston_touch._welcome_face(face, camera(json.dumps({"status": "no_match"})))
    check("a match wakes him and another face does not, and the camera is asked for a touch wake only",
          yes == {"enabled": True, "status": "match", "wake_allowed": True} and no["wake_allowed"] is False
          and asked[0][1] == str(face / "verify.py") and "touch_wake" in asked[0] and "craig" in asked[0])
    broken = [winston_touch._welcome_face(face, camera(answer)) for answer in
              (FileNotFoundError("no venv"), "not json", json.dumps({"status": "camera_unavailable"}), PermissionError("private"))]
    check("a check that cannot run at all never stops his taps", all(b == {"enabled": False, "status": "disabled", "wake_allowed": True} for b in broken))
    before = len(asked)
    check("with the face check off on his PC the camera is not opened",
          winston_touch._presence(face, profile="", root=face, asked=False)["status"] == "disabled" and len(asked) == before)

    # ---- resting when nobody needs him
    boundary = winston_touch.WakeBoundary(600)
    boundary.last_deliberate = 1000.0
    check("he rests when the time is up, and being spoken with keeps him awake as a touch does",
          not boundary.resting(1500.0) and boundary.resting(1601.0) and not boundary.resting(1601.0, used=1400.0))
    off = winston_touch.event_for_gesture("one", 5000.0, device="win-test", idle_level=1, wake=winston_touch.WakeBoundary(30),
                                          presence=lambda: {"wake_allowed": False, "status": "no_match"}, rest=False)
    check("with resting switched off a touch is never a wake", off["kind"] != "winston_wake" and "wake_gesture" not in off["payload"])
    rest_home = Path(tempfile.mkdtemp(prefix="winston-rest-"))
    (rest_home / "preferences").mkdir()
    (rest_home / "talk").mkdir()
    check("resting is on until he switches it off", winston_touch.rest_wanted(rest_home, "win-test"))
    (rest_home / "preferences" / "win-test.json").write_text(json.dumps({"rest": False}))
    (rest_home / "talk" / "used.json").write_text(json.dumps({"at": 1234.5}))
    check("his choice and the last time he was spoken with are read from the desk unit's own notes",
          not winston_touch.rest_wanted(rest_home, "win-test") and winston_touch.last_used(rest_home) == 1234.5
          and winston_touch.last_used(rest_home / "nothing") == 0.0)
    note = winston_touch.rest_event(77.0, device="win-test")
    check("going to rest is told to his PC as its own event", note["kind"] == "winston_resting" and note["device"] == "win-test")
    worker._on_event(Transport(worker), note)
    asleep = worker.resting
    worker._on_event(Transport(worker), {"id": "wake-after-rest", "kind": "winston_wake", "at": 80,
                                         "payload": {"status": "disabled", "wake_allowed": True, "wake_gesture": "two"}})
    root = Path(__file__).resolve().parents[2]
    window, script = (root / "Winston/winston/ui/index.html").read_text(encoding="utf-8"), (root / "Winston/winston/ui/app.js").read_text(encoding="utf-8")
    tea = (root / "desk/Today UI/asleep.html").read_text(encoding="utf-8")
    check("his window shows him asleep with his tea, in large plain words, and the still picture is there if 3D can't load",
          "Winston is asleep." in window and "Touch his case to wake him." in window and 'src="winston-avatar.png"' in window.split('id="asleep"')[1]
          and "/Today%20UI/asleep.html" in script and "s.resting" in script
          and "to: 'tea'" in tea and 'src="winston.js"' in tea and "requestAnimationFrame" not in tea)
    check("his PC knows he is resting, and one touch wakes him and does nothing else",
          asleep is True and worker.resting is False
          and worker.store.desktop_request("pi-event:wake-after-rest")["kind"] == "touch_listen_wake")

    preferences_home = Path(tempfile.mkdtemp(prefix="winston-touch-preferences-"))
    with patch.dict(os.environ, {"WINSTON_HOME": str(preferences_home)}):
        config = Config()
        defaults = config.get("touch_shortcuts")
        server = ServerApp(config, make_worker(preferences_home, defaults))
        saved = server.action("welcome-settings", {
            "settings": {"name": "Craige", "taps": {
                "one": {"action": "none"}, "two": {"action": "screen"},
                "three": {"action": "none"}, "hold": {"action": "none"},
            }, "privacy": {"cameraChecks": False, "voiceprintRequested": False},
               "wake": {"idleMinutes": 20}},
            "complete": True,
        })
        restarted = Config()
    check("Welcome saves one authoritative mapping and migrates editable legacy values",
          defaults == {"one": "listen_toggle", "two": "open_today",
                       "three": "screen_select", "hold": "meeting_prompt"}
          and saved["taps"]["two"]["action"] == "open_today"
          and restarted.get("touch_shortcuts") == defaults
          and restarted.get("welcome_complete")
          and not restarted.get("camera_checks_enabled")
          and restarted.get("idle_minutes") == 20)
    pending = server.action("camera-settings", {"enabled": True})
    deleted = server.action("camera-delete", {})
    check("camera settings never claim Pi deletion complete without acknowledgement",
          pending["pi_status"] == "pending_enable" and not pending["complete"]
          and deleted["pi_status"] == "pending_delete" and not deleted["complete"])

    hosted = ServerApp(restarted, make_worker(preferences_home, restarted.get("touch_shortcuts")))
    with patch.dict(os.environ, {"WINSTON_HOME": str(preferences_home)}):
        port = hosted.serve()
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/Welcome%20UI/welcome.html", timeout=5
            ) as response:
                page = response.read().decode("utf-8")
                policy = response.headers.get("Content-Security-Policy", "")
            check("the packaged Welcome route serves the accepted Welcome and M365 entry",
                  "m365.js" in page and "Connect Microsoft 365" in page
                  and "script-src 'self' 'unsafe-inline'" in policy)
        finally:
            hosted.server.shutdown()

    replay_store = Store(home / "recovery.db")
    replay_store.enqueue_desktop_request("interrupted-selection", "select_screen", {})
    replay_store.mark_desktop_request("interrupted-selection", "running")
    replay_store.recover_desktop_requests()
    check("a screen selection interrupted after startup is failed, never retried",
          replay_store.desktop_request("interrupted-selection")["status"] == "failed")

    class DisabledCfg:
        @staticmethod
        def get(key, default=None):
            return False if key == "screen_analysis_enabled" else default

    app = type("App", (), {
        "worker": type("FakeWorker", (), {"store": replay_store, "event": lambda *args: None})(),
        "cfg": DisabledCfg(),
        "tray": type("Tray", (), {})(),
    })()
    helper = DesktopHelper(app)
    with patch("winston.screenbundle.select_rectangle") as select:
        try:
            helper._execute({"kind": "select_screen", "payload": {}})
            denied = False
        except RuntimeError as exc:
            denied = "disabled in Settings" in str(exc)
    check("disabled screen access opens no crosshair", denied and not select.called)

    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"RESULTS: {passed}/{len(RESULTS)} PASS")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
