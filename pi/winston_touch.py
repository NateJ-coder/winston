#!/usr/bin/env python3
"""Recognise GPIO17 tap gestures and publish one durable event per gesture."""
from __future__ import annotations

import argparse
import json
import os
import selectors
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import importlib.util
from pathlib import Path

EVENTS = {
    "one": "touch_pressed",
    "two": "touch_double_pressed",
    "three": "touch_triple_pressed",
    "hold": "touch_held",
    "wake": "winston_wake",
    "rest": "winston_resting",   # he has gone to rest (nobody needed him for the time chosen on the PC): the PC shows a small note
    "interrupt": "touch_interrupt",
}
DEFAULT_BETWEEN_SECONDS = 0.5
DEFAULT_HOLD_SECONDS = 2.5      # a hold has to be meant: moving the unit or resting a hand on it used to count as one


class Gestures:
    """Feed active/released edges and poll ``due`` to recognise physical gestures."""

    def __init__(self, between=DEFAULT_BETWEEN_SECONDS, hold=DEFAULT_HOLD_SECONDS):
        self.between = float(between)
        self.hold = float(hold)
        self.count = 0
        self.pressed_at = None
        self.released_at = None
        self.held = False

    def press(self, now: float) -> list[str]:
        if self.pressed_at is not None:
            return []
        emitted = self.due(now)
        self.count += 1
        self.pressed_at = now
        self.held = False
        return emitted

    def release(self, now: float) -> list[str]:
        if self.pressed_at is None:
            return []
        emitted = self.due(now)
        self.pressed_at = None
        if self.held:
            self.count = 0
            self.held = False
        else:
            self.released_at = now
        return emitted

    def due(self, now: float) -> list[str]:
        if self.pressed_at is not None:
            if self.count == 1 and not self.held and now - self.pressed_at >= self.hold:
                self.held = True
                self.count = 0
                return ["hold"]
        elif self.count and self.released_at is not None and now - self.released_at >= self.between:
            count = min(self.count, 3)
            self.count = 0
            self.released_at = None
            return [("one", "two", "three")[count - 1]]
        return []

    def next_due(self, now: float) -> float:
        if self.pressed_at is not None and self.count == 1 and not self.held:
            return max(0.0, self.pressed_at + self.hold - now)
        if self.count and self.released_at is not None:
            return max(0.0, self.released_at + self.between - now)
        return 1.0


class Resting:
    """Which level means nobody is touching. Some sensors rest low and some high, so it is read at the start.

    That reading can be wrong: a hand on the pad, or a signal wire that was loose then and is fixed now. A level that
    has lasted a minute is the resting one, because nobody holds the pad that long.
    """

    def __init__(self, level: int, since: float, settle: float = 60.0):
        self.idle, self.level, self.since, self.settle = level, level, since, settle

    def edge(self, level: int, now: float) -> bool:
        """Note a change. True when it shows that the resting level was wrong until now."""
        wrong = level != self.level and self.level != self.idle and now - self.since >= self.settle
        if wrong:
            self.idle = self.level
        if level != self.level:
            self.level, self.since = level, now
        return wrong


def read_edges(waiting: str, data: str, now: float) -> tuple[list[tuple[int, float]], str]:
    """Every complete line from gpiomon as (level, when), and what is left of an unfinished one.

    All of them are taken at once, each with its own time. Reading one line per wake-up left a quick release unread
    behind its press, and a tap came out as a hold.
    """
    *lines, rest = (waiting + data).split("\n")
    edges = []
    for line in lines:
        kind, _, at = line.strip().partition(" ")
        if kind not in ("rising", "falling"):
            continue
        try:
            when = float(at)
        except ValueError:
            when = now
        edges.append((1 if kind == "rising" else 0, when if 0 <= now - when < 60 else now))
    return edges, rest


def write_atomic(path: Path, data: dict):
    fd, name = tempfile.mkstemp(prefix=f".{path.stem}.", suffix=".part", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(name, 0o660)
        os.replace(name, path)
    finally:
        try:
            os.unlink(name)
        except FileNotFoundError:
            pass


class WakeBoundary:
    """The resting gate; background jobs never call it."""

    def __init__(self, idle_after: float):
        self.idle_after = idle_after
        self.last_deliberate = 0.0

    def resting(self, now: float, used: float = 0.0) -> bool:
        """`used` is when he was last spoken with at the desk: talking to him keeps him awake as a touch does."""
        last = max(self.last_deliberate, used)
        return not last or now - last >= self.idle_after

    def wake(self, now: float):
        self.last_deliberate = now

    def deliberate(self, now: float):
        self.last_deliberate = now


def idle_seconds(state: Path, device: str, default: float) -> float:
    """How long he wants Winston awake after a touch, as chosen on the PC."""
    try:
        minutes = json.loads((state / "preferences" / f"{device}.json").read_text(encoding="utf-8"))["idle_minutes"]
        return minutes * 60.0 if type(minutes) is int and 2 <= minutes <= 120 else default
    except (OSError, ValueError, KeyError, TypeError):
        return default


def rest_wanted(state: Path, device: str) -> bool:
    """"Rest when I'm not needed", as chosen on the PC. On unless he switched it off."""
    try:
        return json.loads((state / "preferences" / f"{device}.json").read_text(encoding="utf-8")).get("rest") is not False
    except (OSError, ValueError, AttributeError):
        return True


def last_used(state: Path) -> float:
    """When he was last spoken with at the desk (winston_talk.py notes it)."""
    try:
        return float(json.loads((state / "talk" / "used.json").read_text(encoding="utf-8"))["at"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0.0


def rest_event(when: float, *, device: str) -> dict:
    return {"id": f"rest-{uuid.uuid4().hex}", "kind": EVENTS["rest"], "at": when, "device": device, "state": "pending", "acked_by": [], "payload": {}}


def event_for_gesture(
    found: str, when: float, *, device: str, idle_level: int,
    wake: WakeBoundary, presence, used: float = 0.0, rest: bool = True,
) -> dict:
    """Resolve one recognised gesture through the rest/wake boundary. A touch while he rests only wakes him."""
    wake_result = None
    original_gesture = found
    if rest and wake.resting(when, used):
        wake_result = presence()
        found = "wake"
        if wake_result.get("wake_allowed") is True:
            wake.wake(when)
    else:
        wake.deliberate(when)
    event_id = f"touch-{uuid.uuid4().hex}"
    payload = {"gpio": 17, "gesture": found, "idle_level": idle_level}
    if wake_result is not None:
        payload["wake_gesture"] = original_gesture
        payload.update(wake_result)
    return {
        "id": event_id,
        "kind": EVENTS[found],
        "at": when,
        "device": device,
        "state": "pending",
        "acked_by": [],
        "payload": payload,
    }


def interrupt_event(when: float, *, device: str, idle_level: int) -> dict:
    """First-contact notice: may stop speech, but never toggles the completed gesture action."""
    event_id = f"touch-{uuid.uuid4().hex}"
    return {
        "id": event_id,
        "kind": EVENTS["interrupt"],
        "at": when,
        "device": device,
        "state": "pending",
        "acked_by": [],
        "payload": {"gpio": 17, "gesture": "interrupt", "idle_level": idle_level},
    }


def interrupt_voice(socket_path):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(8)
        client.connect(str(socket_path))
        client.sendall(b'{"op":"stop"}\n')
        with client.makefile("rb") as stream:
            line = stream.readline(4097)
    if len(line) > 4096 or not line.endswith(b"\n"):
        raise ValueError("Invalid voice service response")
    response = json.loads(line)
    if not isinstance(response, dict) or response.get("ok") is not True:
        raise ValueError("Voice service could not stop playback")


def _interrupt_voice_async(socket_path):
    try:
        interrupt_voice(socket_path)
    except (OSError, ValueError) as exc:
        print(f"Voice interruption unavailable: {exc}", file=sys.stderr, flush=True)


def camera_asked(state: Path, device: str) -> bool:
    """Whether his PC switched the face check on. The job gate writes this down when the PC tells it (camera_sync)."""
    try:
        return json.loads((Path(state) / "camera-sync" / f"{device}.json").read_text(encoding="utf-8")).get("enabled") is True
    except (OSError, ValueError, AttributeError):
        return False


WELCOME_FACE = Path(os.environ.get("WINSTON_FACE_ROOT", "/var/lib/winston/face"))
FACE_ANSWERS = ("match", "no_match", "no_face", "inconclusive")


def _welcome_face(root: Path = None, run=subprocess.run) -> dict:
    """One look for the face he taught in Welcome, when his PC has the face check switched on. A real answer from the
    camera decides; anything that stops the check from running at all (no template, a file this account can't read, no
    camera) lets the tap through and is written in the log, so a face learned in Welcome never stops his taps working."""
    root = Path(root or WELCOME_FACE)
    profile = os.environ.get("WINSTON_FACE_PROFILE", "craig")
    python = os.environ.get("WINSTON_FACE_PYTHON") or str(root / ".venv" / "bin" / "python")
    try:
        ran = run([python, str(root / "verify.py"), "verify", "--profile", profile, "--purpose", "touch_wake",
                   "--models", str(root / "models"), "--private-dir", str(root / "private"), "--timeout", "8"],
                  stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=25)
        status = json.loads(ran.stdout).get("status")
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError) as error:
        status = f"not run ({type(error).__name__})"
    if status not in FACE_ANSWERS:
        print(f"FACE CHECK SKIPPED: {str(status)[:60]}", flush=True)
        return {"enabled": False, "status": "disabled", "wake_allowed": True}
    return {"enabled": True, "status": status, "wake_allowed": status == "match"}


def _presence(provider_path: Path, *, profile: str, root: Path, asked: bool = True) -> dict:
    # Until his PC asks for the face check, a tap is never held back by the camera: not by a missing one, and not by a
    # choice left on this Pi by an earlier test. His PC applies the same rule, so the two always agree.
    if not asked:
        return {"enabled": False, "status": "disabled", "wake_allowed": True}
    if not profile:
        return _welcome_face()
    verifier_file = provider_path / "verify.py"
    if not verifier_file.is_file():
        return {"enabled": True, "status": "camera_unavailable", "wake_allowed": False}
    spec = importlib.util.spec_from_file_location("winston_face_verify", verifier_file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    consent = module.camera_consent(root / "private")
    if not consent["enabled"]:
        return {"enabled": False, "status": "disabled", "wake_allowed": True}
    result = module.verify_once(
        profile=profile,
        models=root / "models",
        private_dir=root / "private",
        timeout=8,
        threshold=0.55,
        purpose="touch_wake",
    )
    # Only the minimum presence outcome leaves the Pi.
    status = result.get("status", "inconclusive")
    return {"enabled": True, "status": status, "wake_allowed": status == "match"}


def main():
    parser = argparse.ArgumentParser(description="Publish GPIO17 touch events for Winston.")
    parser.add_argument("--state-dir", default="/var/lib/winston/jobs")
    parser.add_argument("--device", default=os.environ.get("WINSTON_TOUCH_DEVICE"),
                        help="Enrolled worker ID (inferred only when exactly one device is enrolled)")
    parser.add_argument("--chip", default="gpiochip0")
    parser.add_argument("--line", type=int, default=17)
    parser.add_argument("--double-tap-seconds", type=float, default=DEFAULT_BETWEEN_SECONDS,
                        help="Maximum quiet interval between taps (default: 0.5; tune after the hardware check)")
    parser.add_argument("--hold-seconds", type=float, default=DEFAULT_HOLD_SECONDS,
                        help="Time before a held touch is recognised (default: 2.5)")
    parser.add_argument("--idle-after", type=float, default=15 * 60,
                        help="Seconds without a deliberate touch before the next gesture is a wake")
    parser.add_argument("--voice-socket", type=Path,
                        help="Optional restricted Pi voice socket for first-contact interruption")
    parser.add_argument("--face-profile", default="",
                        help="Optional enrolled profile; camera remains off unless Pi consent says enabled")
    parser.add_argument("--face-provider", type=Path, default=Path(__file__).resolve().parent / "briefing_arrival")
    parser.add_argument(
        "--face-root", type=Path,
        default=Path("/home/winstonadmin/winston-acceptance-20261207/face"),
    )
    args = parser.parse_args()
    if args.double_tap_seconds <= 0 or args.hold_seconds <= 0:
        parser.error("touch intervals must be greater than zero")

    state = Path(args.state_dir)
    events = state / "events"
    events.mkdir(parents=True, exist_ok=True)
    device = args.device
    if not device:
        enrolled = []
        devices_dir = state / "devices"
        if devices_dir.is_dir():
            for path in devices_dir.glob("*.json"):
                try:
                    enrolled.append(json.loads(path.read_text(encoding="utf-8"))["device"])
                except (OSError, ValueError, KeyError):
                    continue
        if len(enrolled) != 1:
            parser.error("--device is required unless exactly one worker is enrolled")
        device = enrolled[0]
    idle = int(
        subprocess.check_output(
            ["gpioget", "--numeric", "-c", args.chip, "-C", "winston-touch-idle", str(args.line)],
            text=True,
        ).strip()
    )
    print(f"READY idle={idle} line={args.chip}:{args.line}", flush=True)
    monitor = subprocess.Popen(
        [
            "gpiomon", "-c", args.chip, "-C", "winston-touch", "--debounce-period", "30ms",
            "-F", "%E %S", "-E", "realtime", str(args.line),
        ],
        stdout=subprocess.PIPE,
    )
    resting, waiting = Resting(idle, time.time()), ""
    gestures = Gestures(args.double_tap_seconds, args.hold_seconds)
    wake = WakeBoundary(args.idle_after)
    wake.last_deliberate = time.time()           # after a power cut he starts awake, and rests again when the time is up
    told_resting = None
    selector = selectors.DefaultSelector()
    selector.register(monitor.stdout, selectors.EVENT_READ)

    def publish(found: str, when: float):
        wake.idle_after = idle_seconds(state, device, args.idle_after)
        event = event_for_gesture(
            found, when, device=device, idle_level=resting.idle, wake=wake, used=last_used(state), rest=rest_wanted(state, device),
            presence=lambda: _presence(
                args.face_provider, profile=args.face_profile, root=args.face_root, asked=camera_asked(state, device)
            ),
        )
        event["payload"]["gpio"] = args.line
        write_atomic(events / f"{event['id']}.json", event)
        print(
            f"PUBLISHED {event['payload']['gesture']} {event['id']} for {device}",
            flush=True,
        )

    try:
        while monitor.poll() is None:
            edges = []
            due = gestures.next_due(time.time())
            if selector.select(5.0 if due is None else min(due, 5.0)):
                data = os.read(monitor.stdout.fileno(), 65536)
                if not data:
                    break                       # gpiomon has gone; systemd starts this again
                edges, waiting = read_edges(waiting, data.decode("ascii", "replace"), time.time())
            for level, when in edges:
                if resting.edge(level, when):
                    gestures = Gestures(args.double_tap_seconds, args.hold_seconds)
                    print(f"RESTING level is {resting.idle} after all", flush=True)
                if level != resting.idle and gestures.pressed_at is None and gestures.count == 0:
                    event = interrupt_event(when, device=device, idle_level=resting.idle)
                    write_atomic(events / f"{event['id']}.json", event)
                    if args.voice_socket:
                        threading.Thread(target=_interrupt_voice_async, args=(args.voice_socket,), daemon=True).start()
                for found in gestures.press(when) if level != resting.idle else gestures.release(when):
                    publish(found, when)
            now = time.time()
            for found in gestures.due(now):
                publish(found, now)
            # Whether he is resting, for the desk microphones (which close) and for his PC (which says so once).
            wake.idle_after = idle_seconds(state, device, args.idle_after)
            is_resting = rest_wanted(state, device) and wake.resting(now, last_used(state))
            if is_resting != told_resting:
                try:
                    write_atomic(state / "talk" / "rest.json", {"resting": is_resting, "at": now})
                    if is_resting and told_resting is not None:
                        event = rest_event(now, device=device)
                        write_atomic(events / f"{event['id']}.json", event)
                        print("RESTING: nobody has needed him for a while", flush=True)
                    told_resting = is_resting
                except OSError:
                    pass
    finally:
        selector.close()
        monitor.terminate()
        try:
            monitor.wait(timeout=2)
        except subprocess.TimeoutExpired:
            monitor.kill()


if __name__ == "__main__":
    main()
