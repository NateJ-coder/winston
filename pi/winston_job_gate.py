#!/usr/bin/env python3
"""Restricted Winston job interface for the Pi (reference implementation).

Installed as the forced command for the Windows device key, e.g. in the
worker account's ~/.ssh/authorized_keys:

  restrict,command="/usr/local/lib/winston/winston-job-gate --device <device-id>" ssh-ed25519 AAAA... winston-device-<id>

`restrict` disables port/agent/X11 forwarding and PTYs. Whatever command the
client asks for is ignored; this program only speaks newline-delimited JSON:

  {"op":"hello"} {"op":"poll","wait":20} {"op":"progress",...} {"op":"result",...}

Jobs live as JSON files under the state directory (on the Pi system disk):
  queue/<job-id>.json   {"id","kind","params","device","state":"queued|leased|done","lease_until",
                         "progress": last {"status","text","at"} reported by the device}
  results/<job-id>.json last result reported by the device
  checkins/<device>.json last time the device was seen

New jobs are published by the operator tool (winston_jobs.py), never by this
gate. A device can only lease, report progress on, and report results for its
own jobs (or jobs with no device set). It may add two things, both typed by the
user in Winston's window on that PC: the answer to its own troubleshooting job's
current question ({"op":"troubleshoot_reply"}), and an email to write for that same
PC ({"op":"email"}), with the exact line he typed. This gate never sends one: the PC
does, when that line says send.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

LEASE_SECONDS = 300
APPROVAL_REOFFER_SECONDS = 30
MOMENT_SECONDS = 120         # a tap or a spoken line means something only at the time; never replay it later
MOMENTS = {"touch_pressed", "touch_double_pressed", "touch_triple_pressed", "touch_held", "touch_interrupt",
           "winston_wake", "winston_said", "update_answer"}
KEEP_EVENTS_SECONDS = 7 * 86400


def camera_ready(roots, cameras=None):
    """Whether this Pi could learn and check a face at all: (ready, why not). Looks at files only; the camera is never opened.
    The same lines are in pi/bench.py for the tester; a test keeps the two the same."""
    root = next((Path(r) for r in roots if (Path(r) / "verify.py").is_file()), None)
    if root is None:
        return False, "the face program was never installed on this Pi"
    if not (root / "session.py").is_file():
        return False, "the face program on this Pi is the old one, from before Welcome could use it"
    if not all((root / "models" / name).is_file() for name in ("yunet.onnx", "sface.onnx")):
        return False, "the two face models are missing on this Pi"
    if not (root / ".venv" / "bin" / "python").is_file():
        return False, "the camera tools (OpenCV) are not installed on this Pi"
    if not (list(Path("/dev").glob("video*")) if cameras is None else cameras):
        return False, "no camera is plugged into this Pi"
    return True, ""


# Where Welcome's face step lives: beside the job folder, in a place this gate's own account may write his template.
# The folder from the 7 December trial belongs to another account, so it is only a source for the installer.
FACE_ROOTS = ("/var/lib/winston/face",)
FACE_POSES = ("front", "left", "right", "up")


class Gate:
    def __init__(self, state_dir: Path, device: str, voice_socket=None, voice_device=None):
        self.dir = Path(state_dir)
        self.device = device
        self.voice_socket = voice_socket
        self.voice_device = voice_device
        self._reply_lock = threading.Lock()
        self._voices = None        # knows his voice; started when first asked
        self._finished = {}        # done job file -> when it was written, so a waiting poll reads it once
        for d in ("queue", "results", "checkins", "events", "replies"):
            (self.dir / d).mkdir(parents=True, exist_ok=True)

    # ---- Welcome's face step. Only this gate can ask: it speaks to his paired PC and to nothing else, so no message from
    # WhatsApp, an email or the desk voice can open the camera or save a face.
    def _face_root(self):
        return Path(os.environ.get("WINSTON_FACE_ROOT", str(Path(self.dir).parent / "face")))

    def _face_python(self, root):
        return os.environ.get("WINSTON_FACE_PYTHON") or str(root / ".venv" / "bin" / "python")

    def _face_learned(self):
        try:
            return (self._face_root() / "private" / (os.environ.get("WINSTON_FACE_PROFILE", "craig") + ".npy")).is_file()
        except OSError:
            return False

    def _ticket(self, root):
        return root / "private" / "session.json"

    def _session(self, root, msg, timeout=4.0):
        """One question to the program that holds the camera for the preview. None when there is no such program."""
        try:
            ticket = json.loads(self._ticket(root).read_text(encoding="utf-8"))
            with socket.create_connection(("127.0.0.1", int(ticket["port"])), timeout=timeout) as line:
                line.settimeout(timeout)
                line.sendall((json.dumps({**msg, "token": ticket["token"]}) + "\n").encode())
                data = b""
                while not data.endswith(b"\n"):
                    part = line.recv(262144)
                    if not part:
                        break
                    data += part
            reply = json.loads(data)
            return reply if isinstance(reply, dict) and "error" not in reply else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _stop_session(self, root):
        """The camera has one owner at a time: the preview lets go before a check, and when the page closes."""
        self._session(root, {"do": "stop"})
        end = time.time() + 4
        while self._ticket(root).exists() and time.time() < end:
            time.sleep(0.1)
        if self._ticket(root).exists() and self._session(root, {"do": "state"}, timeout=1) is None:
            self._ticket(root).unlink(missing_ok=True)       # left behind by a session that died
        child = getattr(self, "_face_child", None)
        if child is not None:
            try:
                child.wait(timeout=3)                        # it has let go of the camera; nothing of it is left behind
            except subprocess.TimeoutExpired:
                pass

    def _camera(self, op, msg):
        root = self._face_root()
        ready, why = camera_ready([root])
        if not ready:
            return {"ok": False, "error": ("My camera can't be used yet: " + why)[:200]}
        profile = os.environ.get("WINSTON_FACE_PROFILE", "craig")
        if op == "camera_preview_start":
            if self._session(root, {"do": "state"}) is None:
                self._ticket(root).unlink(missing_ok=True)
                (root / "private").mkdir(mode=0o700, exist_ok=True)
                command = [self._face_python(root), str(root / "session.py"), "--root", str(root), "--profile", profile, "--ticket", str(self._ticket(root))]
                if os.environ.get("WINSTON_FACE_ENGINE"):         # tests only: a pretend camera
                    command += ["--engine", os.environ["WINSTON_FACE_ENGINE"]]
                self._face_child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                end = time.time() + 12
                while not self._ticket(root).exists() and time.time() < end:
                    time.sleep(0.1)
                try:
                    ticket = json.loads(self._ticket(root).read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    ticket = {"error": "the camera didn't start in time"}
                if "error" in ticket:
                    self._ticket(root).unlink(missing_ok=True)
                    return {"ok": True, "active": False, "status": "camera_unavailable", "reason": str(ticket["error"])[:200]}
            return {"ok": True, "active": True, "transport": "private_link"}
        if op == "camera_preview_stop":
            self._stop_session(root)
            return {"ok": True, "active": False}
        if op in ("camera_preview_state", "camera_preview_frame"):
            now = self._session(root, {"do": "frame" if op.endswith("frame") else "state"})
            return {"ok": True, **(now or {"active": False})}
        if op == "face_enroll":
            # Only with his own yes on his PC, one of Welcome's poses, and the preview open: he is looking at himself when it happens.
            if msg.get("consent") is not True or msg.get("pose") not in FACE_POSES:
                return {"ok": False, "error": "learning a face needs his yes and one of the poses"}
            done = self._session(root, {"do": "pose", "pose": msg["pose"], "final": msg["pose"] == FACE_POSES[-1]}, timeout=15)
            if done is None:
                return {"ok": True, "status": "camera_unavailable", "operation": "enroll", "reason": "The preview isn't open."}
            return {"ok": True, **{k: done[k] for k in ("status", "operation", "pose", "saved", "reason") if k in done}}
        mark = msg.get("for")
        if mark is not None:
            # One look for one question his PC is asking right now. The mark goes back with the answer, so it can't serve another.
            if not isinstance(mark, str) or not re.fullmatch(r"[0-9a-f]{32}", mark):
                return {"ok": False, "error": "that isn't a mark for one look"}
            if self._session(root, {"do": "state"}, timeout=1) is not None:          # Welcome has the camera: leave it alone
                return {"ok": True, "status": "busy", "operation": "verify", "for": mark}
            result = self._verify(root, profile, purpose="sensitive_request", seconds=6, most=18)
            return {"ok": True, "status": str(result.get("status")), "operation": "verify", "for": mark}
        # face_verify: one fresh check, by the proven verifier, with the camera to itself
        self._stop_session(root)
        result = self._verify(root, profile)
        return {"ok": True, **{k: result[k] for k in ("status", "operation", "reason", "duration_ms") if k in result}}

    def _verify(self, root, profile, purpose="authorized_retest", seconds=8, most=25):
        try:
            ran = subprocess.run([self._face_python(root), str(root / "verify.py"), "verify", "--profile", profile, "--purpose", purpose,
                                  "--models", str(root / "models"), "--private-dir", str(root / "private"), "--timeout", str(seconds)],
                                 stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=most)
            result = json.loads(ran.stdout)
            if not isinstance(result, dict) or not isinstance(result.get("status"), str):
                raise ValueError
            return result
        except (OSError, ValueError, subprocess.SubprocessError):
            return {"status": "camera_unavailable", "operation": "verify", "reason": "The check didn't finish."}

    def _write(self, path: Path, data):
        tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
        tmp.write_text(json.dumps(data, indent=1))
        for attempt in range(20):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:  # Windows test hosts only: target briefly open by a reader. Never on Linux.
                if attempt == 19:
                    raise
                time.sleep(0.05)

    def _checkin(self):
        self._write(self.dir / "checkins" / f"{self.device}.json", {"device": self.device, "seen": time.time()})

    def _next_job(self):
        """The oldest request that is ready, so what he asked while his PC was off is done in the order he asked it."""
        now, ready = time.time(), []
        for f in sorted((self.dir / "queue").glob("*.json")):
            written = f.stat().st_mtime_ns
            if self._finished.get(f.name) == written:
                continue
            j = json.loads(f.read_text())
            if j["state"] == "done":
                self._finished[f.name] = written     # a reopened job has a new time, so it is read again
                continue
            if j.get("device") not in (None, self.device):
                continue
            if j.get("stop_requested"):
                # Asked to stop from away while the PC was asleep or waiting on a reply: it ends here, not on the PC.
                j.update(state="done", status="cancelled", withdrawn=now)
                self._write(f, j)
                self._finished[f.name] = written
                continue
            if j["state"] == "queued" or (j["state"] == "leased" and j.get("lease_until", 0) < now):
                ready.append((j.get("submitted", 0), f.name, f, j, j["params"]))
                continue
            reply_path = self.dir / "replies" / f"{j['id']}.json"
            if j["state"] == "leased" and reply_path.exists():
                reply = json.loads(reply_path.read_text())
                if (
                    reply.get("device") in (None, self.device)
                    and j.get("acknowledged_reply_id") != reply.get("id")
                ):
                    params = dict(j["params"])
                    params.update(
                        reply=reply.get("reply"),
                        reply_id=reply.get("id"),
                        action=reply.get("action"),
                    )
                    ready.append((j.get("submitted", 0), f.name, f, j, params))
        if not ready:
            return None
        _, _, f, j, params = min(ready, key=lambda row: row[:2])
        j.update(state="leased", lease_until=now + LEASE_SECONDS, leased_at=now, deliveries=j.get("deliveries", 0) + 1)
        self._write(f, j)
        return {"id": j["id"], "kind": j["kind"], "params": params}

    def _own_job(self, msg: dict):
        """Queue file and job for an ID reported by this device, or (None, None)."""
        jid = str(msg.get("id", ""))
        if not jid or "/" in jid or "\\" in jid or jid.startswith("."):
            return None, None
        f = self.dir / "queue" / f"{jid}.json"
        if not f.exists():
            return None, None
        j = json.loads(f.read_text())
        if j.get("device") not in (None, self.device):
            return None, None
        return f, j

    def _next_events(self, limit=8):
        """Undelivered events in the order they happened. File names are random, so they say nothing."""
        now, waiting = time.time(), []
        for f in (self.dir / "events").glob("*.json"):
            event = json.loads(f.read_text())
            acked_by = event.get("acked_by") or []
            if event.get("device") not in (None, self.device) or self.device in acked_by:
                continue
            if event.get("kind") in MOMENTS and event.get("at", now) < now - MOMENT_SECONDS:
                # Made while the PC was off or asleep. Acting on it now could, say, open the microphone.
                event["acked_by"] = [*acked_by, self.device]
                event.update(state="acked" if event.get("device") == self.device else "pending",
                             acked_at=now, expired=True)
                self._write(f, event)
                continue
            waiting.append(event)
        waiting.sort(key=lambda event: event.get("at", 0))
        return [{"id": e["id"], "kind": e["kind"], "at": e["at"], "payload": e.get("payload", {})}
                for e in waiting[:limit]]

    def _forget_old_events(self):
        """Handled events are read on every poll, so they are not kept for ever."""
        for f in (self.dir / "events").glob("*.json"):
            try:
                event = json.loads(f.read_text())
                if event.get("state") == "acked" and event.get("acked_at", 0) < time.time() - KEEP_EVENTS_SECONDS:
                    f.unlink()
            except (OSError, ValueError):
                continue

    def _tap_to_stop(self, job):
        """A stop asked for from away (WhatsApp "cancel", written on the job), or one single tap made since this
        job was handed to the PC, as a request to stop it. Returns how it was asked, or False.

        The worker does not poll for events while a job runs, so the tap is answered here, on the job's
        next progress report. The tap is acknowledged for this device and marked, so it never also
        toggles listening once the job has ended. A single tap on a resting Winston arrives as a wake
        event; during a job it still means stop, as his card says. Double taps and holds are left alone.
        """
        if job.get("stop_requested"):
            return job["stop_requested"]
        since = job.get("leased_at") or 0
        folder = self.dir / "events"
        for f in sorted(folder.glob("*.json")) if folder.exists() else ():
            event = json.loads(f.read_text())
            payload = event.get("payload") or {}
            single = event.get("kind") == "touch_pressed" or (
                event.get("kind") == "winston_wake" and payload.get("wake_gesture") == "one")
            if (not single or event.get("at", 0) < since
                    or event.get("device") not in (None, self.device)
                    or self.device in (event.get("acked_by") or [])):
                continue
            event.setdefault("acked_by", []).append(self.device)
            event["state"] = "acked" if event.get("device") == self.device else "pending"
            event["acked_at"] = time.time()
            event["used_as"] = {"stop_job": job["id"]}
            self._write(f, event)
            return "tap"
        return False

    def _release(self, do, msg):
        """An update Nate published. The PC only names a version here; winston_update.py, as root, checks Nate's signature itself
        and decides. "ask" makes the desk ask him, in words that are kept on the Pi."""
        if do == "status":
            out = {"ok": True, "available": (self.dir / "release").is_dir()}
            place = Path(os.environ.get("WINSTON_UPDATE_STATE", "/var/lib/winston-update"))
            for name in ("status", "installed"):
                try:
                    found = json.loads((place / f"{name}.json").read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    found = {}
                out[name] = {k: found[k] for k in ("state", "version", "says", "at", "request", "number") if isinstance(found.get(k), (str, int, float))} if isinstance(found, dict) else {}
            return out
        key = msg.get("id")
        if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key):
            return {"ok": False, "error": "invalid request"}
        if do == "ask":
            if not (self.dir / "talk").is_dir():
                return {"ok": False, "error": "the desk can't speak"}
            self._write(self.dir / "talk" / "update.json", {"id": key, "at": time.time()})
            return {"ok": True}
        version = msg.get("version")
        if not isinstance(version, str) or not re.fullmatch(r"[0-9a-f]{12}", version):
            return {"ok": False, "error": "invalid version"}
        if not (self.dir / "release").is_dir():
            return {"ok": False, "error": "this desk unit can't fetch updates yet"}
        self._write(self.dir / "release" / "request.json", {"id": key, "do": do, "version": version, "at": time.time()})
        return {"ok": True}

    def _next_approvals(self, limit=8):
        approvals = []
        folder = self.dir / "approvals"
        if not folder.exists():
            return approvals
        rows = [json.loads(path.read_text(encoding="utf-8")) for path in folder.glob("*.json")]
        for item in sorted(rows, key=lambda row: row.get("created", 0), reverse=True):
            if len(approvals) >= limit:
                break
            if item.get("device") != self.device or item.get("state") not in ("pending", "offered"):
                continue
            path = folder / f"{item['id']}.json"
            if item.get("expires_at", 0) <= time.time():
                item.update(state="expired", expired=time.time())
                self._write(path, item)
                continue
            if (
                item.get("offered_at")
                and time.time() - item["offered_at"] < APPROVAL_REOFFER_SECONDS
            ):
                continue
            item.update(state="offered", offered_at=time.time())
            self._write(path, item)
            approvals.append({
                "id": item["id"],
                "tool": item["tool"],
                "request_id": item["request_id"],
                "scope_sha256": item["scope_sha256"],
                "expires_at": item["expires_at"],
                "action": {"kind": item["kind"], "inputs": item["params"]},
                "origin": item.get("origin") or "",           # who asked, as the gateway established it; it grants nothing by itself
            })
        return approvals

    # ---- voices made for him: asked of the talking program, which holds the key
    def _talking(self) -> bool:
        try:
            state = json.loads((self.dir / "talk" / "state.json").read_text(encoding="utf-8"))
            return state["state"] != "off" and time.time() - state["at"] < 90
        except (OSError, ValueError, KeyError, TypeError):
            return False

    def _voices_made(self) -> list:
        try:
            found = json.loads((self.dir / "talk" / "voices-list.json").read_text(encoding="utf-8"))["voices"]
            return [{"id": v["id"], "name": v["name"]} for v in found
                    if isinstance(v.get("id"), str) and 0 < len(v["id"]) <= 160 and isinstance(v.get("name"), str) and 0 < len(v["name"]) <= 40][:20]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return []

    VOICE_WAITS = {"list": 20, "describe": 110, "choose": 60, "play": 60, "stop": 5, "six": 3, "progress": 0}

    def _voices_ask(self, msg, wait=None):
        do, folder = msg.get("do"), self.dir / "talk"
        fields = {"describe": {"description": 1000}, "choose": {"voice": 160, "name": 40}, "play": {"voice": 160}}.get(do, {})
        if do not in self.VOICE_WAITS or set(msg) - {"op", "rid", "do", *fields}:
            return {"ok": False, "error": "unknown request"}
        ask = {}
        for name, most in fields.items():
            value = msg.get(name, "Your own" if name == "name" else None)
            if not isinstance(value, str) or not value.strip() or len(value) > most:
                return {"ok": False, "error": "unknown request"}
            ask[name] = value.strip()
        answer = folder / "voices-answer.json"

        def read_answer():
            try:
                found = json.loads(answer.read_text(encoding="utf-8"))
                return found if isinstance(found, dict) else {}
            except (OSError, ValueError):
                return {}
        if do == "progress":
            found = read_answer()
            return {"ok": True, "state": "working" if found.get("state") == "working" else "done" if "ok" in found else "idle",
                    "line": str(found.get("line") or "")[:120], "error": str(found.get("error") or "")[:240], "voices": self._voices_made()}
        if not self._talking():
            return {"ok": False, "error": "My voice isn't running"}
        mark = uuid.uuid4().hex
        self._write(folder / "voices-ask.json", {"id": mark, "do": do, "at": time.time(), **ask})
        until = time.time() + (self.VOICE_WAITS[do] if wait is None else wait)
        while time.time() < until:
            found = read_answer()
            if found.get("id") == mark and "ok" in found:
                out = {"ok": found["ok"] is True, "voices": self._voices_made()}
                if found.get("error"):
                    out["error"] = str(found["error"])[:240]
                if isinstance(found.get("samples"), list):
                    out["samples"] = [s for s in found["samples"] if isinstance(s, str) and len(s) <= 8][:3]
                if isinstance(found.get("left"), int):
                    out["left"] = found["left"]
                if isinstance(found.get("voice"), str):
                    out["voice"] = found["voice"][:160]
                return out
            time.sleep(.1)
        return {"ok": True, "state": "working"} if do == "six" else {"ok": False, "error": "My voice took too long to answer"}

    def handle(self, msg: dict) -> dict:
        op = msg.get("op")
        self._checkin()
        if op == "voices":
            return self._voices_ask(msg)
        if op in ("voice_status", "voice_prepare", "voice_preview", "voice_stop") and (not self.voice_socket or self.voice_device != self.device):
            # No separate preview service: the talking program has the voices made for him, and plays one when asked.
            if set(msg) - {"op", "rid", "voice"}:
                return {"ok": False, "error": "Unexpected voice request fields"}
            if op == "voice_status":
                found, ready = self._voices_made(), self._talking()
                if ready and not found:          # the list isn't here yet: ask the talking program to read the account now
                    self._voices_ask({"op": "voices", "do": "list"}, wait=8)
                    found = self._voices_made()
                return {"ok": True, "catalog": [{**voice, "playable": True} for voice in found], "preview": ready, "say": False,
                        "reason": None if ready and found else "No voices have been made for me yet" if ready else "My voice isn't running", "pending": []}
            if op == "voice_prepare":
                return {"ok": True}
            return self._voices_ask({"op": "voices", "do": "play" if op == "voice_preview" else "stop", **({"voice": msg.get("voice")} if op == "voice_preview" else {})})
        if op in ("voice_status", "voice_prepare", "voice_preview", "voice_stop"):
            operation = op.removeprefix("voice_")
            request = {"op": operation}
            allowed = {"op", "rid"}
            if operation in ("prepare", "preview"):
                allowed.add("voice")
                voice_id = msg.get("voice")
                if not isinstance(voice_id, str) or not voice_id or len(voice_id) > 160:
                    return {"ok": False, "error": "A verified voice ID is required"}
                request["voice"] = voice_id
            if set(msg) - allowed:
                return {"ok": False, "error": "Unexpected voice request fields"}
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                    client.settimeout(65)
                    client.connect(str(self.voice_socket))
                    client.sendall((json.dumps(request) + "\n").encode("utf-8"))
                    with client.makefile("rb") as stream:
                        line = stream.readline(65537)
                if len(line) > 65536 or not line.endswith(b"\n"):
                    return {"ok": False, "error": "Invalid response from voice service"}
                result = json.loads(line)
                if not isinstance(result, dict) or type(result.get("ok")) is not bool:
                    return {"ok": False, "error": "Invalid response from voice service"}
                return result
            except (OSError, ValueError):
                return {"ok": False, "error": "Pi voice service is unavailable"}
        if op == "preferences_sync":
            # What he chose on the PC, for everything here that speaks, writes to him or waits for a tap.
            wanted = msg.get("preferences")
            rules = {"name": str, "manner": str, "manner_prompt": str, "voice": str, "quiet": bool, "idle_minutes": int}
            wanted = {"about": "", "rest": True, **wanted} if isinstance(wanted, dict) else wanted       # a PC from before he could add his own words, or choose whether Winston rests
            rules["about"], rules["rest"] = str, bool
            if not isinstance(wanted, dict) or set(wanted) != set(rules) or any(type(wanted[k]) is not kind for k, kind in rules.items()):
                return {"ok": False, "error": "invalid preferences"}
            if any(len(v) > (1200 if k == "about" else 300) for k, v in wanted.items() if isinstance(v, str)) or not 2 <= wanted["idle_minutes"] <= 120:
                return {"ok": False, "error": "invalid preferences"}
            folder = self.dir / "preferences"
            folder.mkdir(mode=0o770, parents=True, exist_ok=True)
            self._write(folder / f"{self.device}.json", {**wanted, "at": time.time()})
            return {"ok": True}
        if op == "talk":
            # A tap, or a word typed on the PC, for the microphones on the desk.
            do, folder = msg.get("do"), self.dir / "talk"
            if do not in ("status", "toggle", "wake", "close", "tell", "hush", "hear", "type"):
                return {"ok": False, "error": "unknown request"}
            walk, lines = msg.get("walk"), msg.get("lines")
            if do == "tell" and not (isinstance(walk, str) and re.fullmatch(r"[0-9a-f]{32}", walk) and isinstance(lines, list) and 0 < len(lines) <= 8
                                     and all(isinstance(line, str) and 0 < len(line.strip()) <= 700 for line in lines) and sum(map(len, lines)) <= 2000):
                return {"ok": False, "error": "nothing to say"}
            typed = msg.get("text")
            if do == "type" and not (isinstance(typed, str) and 0 < len(typed.strip()) <= 600):
                return {"ok": False, "error": "nothing to say"}
            try:
                state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
                available = state["state"] != "off" and time.time() - state["at"] < 90
            except (OSError, ValueError, KeyError, TypeError):
                state, available = {}, False
            now = state.get("state")
            if available and do in ("tell", "hush"):      # an explanation of what is on his screen, line by line; "hush" ends it
                self._write(folder / "tell.json", {"walk": walk, "lines": lines, "anyway": msg.get("anyway") is True, "at": time.time()} if do == "tell" else {"walk": None, "at": time.time()})
            elif available and do == "type":              # typed in Ask Winston on his PC: the same conversation as a spoken line
                self._write(folder / "typed.json", {"id": uuid.uuid4().hex, "text": typed.strip(), "at": time.time()})
            elif available and do != "status":
                self._write(folder / "ask.json", {"id": uuid.uuid4().hex, "do": do, "at": time.time()})
                now = now if do == "hear" else "closed" if do == "close" or do == "toggle" and now == "open" else "open"
            return {"ok": True, "available": available, "state": now if available else "off", "voice": str(state.get("voice") or "")[:200],
                    "telling": state.get("telling") if available else None, "resting": state.get("state") == "resting",
                    # when he, or somebody else, was last heard: decides how Winston reaches him. Never what was said.
                    "who": {k: state["who"].get(k) for k in ("him", "other") if isinstance(state["who"].get(k), (int, float))} if isinstance(state.get("who"), dict) else {},
                    # for the listening test: when a voice was last heard and whether it was clear. Never the words.
                    "heard": {k: state["heard"].get(k) for k in ("at", "clear")} if isinstance(state.get("heard"), dict) else None, "now": time.time(),
                    "piper": Path(os.environ.get("WINSTON_PIPER", "/var/lib/winston/piper")).joinpath("voice.onnx").is_file()}
        if op == "maintainer_number":
            # Typed by a person in Settings on his paired PC, under "For Nate". The WhatsApp service reads it, checks it again and
            # only then uses it; nothing a message, an email or the desk voice says can reach this.
            number = msg.get("number")
            if not isinstance(number, str) or not re.fullmatch(r"\+[1-9][0-9]{7,14}", number):
                return {"ok": False, "error": "invalid number"}
            directory = self.dir / "maintenance-feedback" / self.device
            directory.mkdir(parents=True, exist_ok=True)
            self._write(directory / "maintainer-number.set", {"number": number, "at": time.time()})
            return {"ok": True}
        if op in ("release_status", "release_install", "release_confirm", "release_back", "release_ask"):
            return self._release(op[8:], msg)
        if op == "reach_him":
            # Something his PC wants him to know while he is away. Only which one: the words are kept in winston_whatsapp.py.
            key, what = msg.get("id"), msg.get("what")
            if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key) or what not in ("update", "limit", "waiting"):
                return {"ok": False, "error": "nothing to say"}
            directory = self.dir / "maintenance-feedback" / self.device
            directory.mkdir(parents=True, exist_ok=True)
            self._write(directory / "reach-him.set", {"id": key, "what": what, "at": time.time()})
            return {"ok": True}
        if op == "maintenance_feedback":
            try:
                key = uuid.UUID(str(msg.get("id")))
            except ValueError:
                return {"ok": False, "error": "invalid feedback ID"}
            note = msg.get("message")
            if not isinstance(note, str) or not note.strip() or len(note) > 480:
                return {"ok": False, "error": "invalid feedback note"}
            directory = self.dir / "maintenance-feedback" / self.device
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / f"{key}.json"
            if not path.exists():
                self._write(path, {"message": note.strip(), "at": time.time()})
            return {"ok": True}
        if op == "hello":
            self._forget_old_events()
            # Jobs leased to this device in an earlier session are offered again.
            for f in (self.dir / "queue").glob("*.json"):
                j = json.loads(f.read_text())
                if j["state"] == "leased" and j.get("device") in (None, self.device):
                    reply_file = self.dir / "replies" / f"{j['id']}.json"
                    if reply_file.exists():
                        reply = json.loads(reply_file.read_text())
                        if j.get("acknowledged_reply_id") != reply.get("id"):
                            continue
                    j["state"] = "queued"
                    self._write(f, j)
            return {"ok": True, "server": "winston-pi"}
        if op == "camera_status":
            # For Welcome's face step and Settings: plainly, whether a face can be learned here, and why not.
            ready, why = camera_ready([self._face_root()])
            return {"ok": True, "pi_ready": ready, "preview": ready, "preview_transport": "private_link" if ready else None,
                    "enroll": ready, "verify": ready, "one_look": ready, "learned": ready and self._face_learned(), "why": why[:200]}
        if op in ("camera_preview_start", "camera_preview_state", "camera_preview_frame", "camera_preview_stop", "face_enroll", "face_verify"):
            return self._camera(op, msg)
        if op == "camera_sync":
            revision = msg.get("revision")
            enabled = msg.get("enabled")
            delete_profile = msg.get("delete_profile")
            if not isinstance(revision, int) or revision < 0 or not isinstance(enabled, bool):
                return {"ok": False, "error": "invalid camera sync request"}
            if delete_profile not in (None, True, False):
                return {"ok": False, "error": "invalid delete request"}
            if revision == 0:
                return {"ok": False, "error": "camera choices require a positive revision"}
            state = self.dir / "camera-sync"
            state.mkdir(mode=0o770, parents=True, exist_ok=True)
            path = state / f"{self.device}.json"
            previous = None
            if path.exists():
                previous = json.loads(path.read_text(encoding="utf-8"))
                if revision < previous.get("revision", 0):
                    return {
                        "ok": True, "applied": False, "stale": True,
                        "revision": previous.get("revision"),
                        "enabled": previous.get("enabled"),
                    }
                if revision == previous.get("revision"):
                    return {
                        "ok": True, "applied": previous.get("applied", True),
                        "revision": revision, "enabled": previous.get("enabled"),
                        "deleted": previous.get("deleted", False),
                        "duplicate": True,
                    }
            face_root = Path(os.environ.get(
                "WINSTON_FACE_ROOT", str(Path(self.dir).parent / "face")
            ))
            verify_path = face_root / "verify.py"
            if not verify_path.is_file():
                return {
                    "ok": True, "applied": False, "revision": revision,
                    "error": "Pi face verifier is unavailable; choice remains pending",
                }
            spec = importlib.util.spec_from_file_location("winston_face_verify_gate", verify_path)
            verifier = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(verifier)
            if delete_profile:
                consent = verifier.set_camera_consent(
                    face_root / "private", False, "Windows settings deletion"
                )
                profile = os.environ.get("WINSTON_FACE_PROFILE", "craig")
                deleted = verifier.delete_profile(
                    profile=profile, private_dir=face_root / "private"
                )
                actual = {"enabled": False, "deleted": deleted["status"] == "not_enrolled"}
            else:
                consent = verifier.set_camera_consent(
                    face_root / "private", enabled, "Windows settings"
                )
                actual = {"enabled": consent["enabled"], "deleted": False}
            record = {
                "device": self.device, "revision": revision,
                "enabled": actual["enabled"], "deleted": actual["deleted"],
                "applied": True, "at": time.time(),
            }
            self._write(path, record)
            return {
                "ok": True, "applied": True, "revision": revision,
                "enabled": actual["enabled"], "deleted": actual["deleted"],
            }
        if op == "poll":
            wait = max(0, min(25, float(msg.get("wait", 20))))
            end = time.time() + wait
            while True:
                job = self._next_job()
                events = self._next_events()
                approvals = self._next_approvals()
                if job or events or approvals or time.time() >= end:
                    return {
                        "ok": True, "job": job, "events": events,
                        "approvals": approvals,
                    }
                time.sleep(0.5)
        if op == "approval_confirm":
            approval_id = str(msg.get("id", ""))
            if not approval_id or "/" in approval_id or "\\" in approval_id:
                return {"ok": False, "error": "invalid approval"}
            try:
                import winston_jobs

                return winston_jobs.apply_trusted_approval(
                    self.dir, approval_id, self.device
                )
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
        if op == "approval_decide":
            try:
                import winston_jobs

                return winston_jobs.decide_approval(
                    self.dir, str(msg.get("id", "")), self.device,
                    str(msg.get("decision", "")),
                )
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
        if op == "approval_status":
            try:
                import winston_jobs

                return winston_jobs.approval_status(
                    self.dir, str(msg.get("id", "")), self.device
                )
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
        if op == "event_ack":
            event_id = str(msg.get("id", ""))
            if not event_id or "/" in event_id or "\\" in event_id or event_id.startswith("."):
                return {"ok": False, "error": "invalid event"}
            f = self.dir / "events" / f"{event_id}.json"
            if not f.exists():
                return {"ok": True, "duplicate": True}
            event = json.loads(f.read_text())
            if event.get("device") not in (None, self.device):
                return {"ok": False, "error": "unknown event"}
            acked_by = event.setdefault("acked_by", [])
            duplicate = self.device in acked_by
            if not duplicate:
                acked_by.append(self.device)
            event["state"] = "acked" if event.get("device") == self.device else "pending"
            event["acked_at"] = time.time() if not duplicate else event.get("acked_at")
            self._write(f, event)
            return {"ok": True, "duplicate": duplicate}
        if op == "progress":
            # Recorded so the operator can see the current step or a question the worker is waiting on
            # (needs_input / waiting_folder). Never changes the job state.
            f, j = self._own_job(msg)
            stop = False
            if f and j["state"] != "done":
                j["progress"] = {"status": str(msg.get("status", ""))[:40], "text": str(msg.get("text", ""))[:500],
                                 "at": time.time()}
                self._write(f, j)
                if j["progress"]["status"] == "running":
                    stop = self._tap_to_stop(j)
            # A single tap on Winston's head while this job runs asks the PC to stop it; so does "cancel" on WhatsApp.
            return {"ok": True, "stop": bool(stop), "how": stop if isinstance(stop, str) else "tap"}
        if op == "reply_ack":
            f, j = self._own_job(msg)
            reply_id = str(msg.get("reply_id", ""))
            if f and reply_id:
                j["acknowledged_reply_id"] = reply_id
                self._write(f, j)
                reply_file = self.dir / "replies" / f"{j['id']}.json"
                if reply_file.exists():
                    reply = json.loads(reply_file.read_text())
                    if reply.get("id") == reply_id:
                        reply["acknowledged"] = time.time()
                        self._write(reply_file, reply)
                return {"ok": True}
            return {"ok": False, "error": "unknown job or reply"}
        if op == "troubleshoot_reply":
            # Craige answers a troubleshooting question in Winston's window on his PC. Only this device's own
            # troubleshooting job, only while it is waiting on a question, and only an answer or "cancel".
            f, j = self._own_job(msg)
            if not f or j.get("kind") != "troubleshoot" or j.get("state") == "done":
                return {"ok": False, "error": "unknown or finished troubleshooting job"}
            if (j.get("progress") or {}).get("status") != "needs_input":
                return {"ok": False, "error": "Winston is not waiting for an answer on this job"}
            reply, action = msg.get("reply"), msg.get("action")
            if (reply is None) == (action is None) or action not in (None, "cancel"):
                return {"ok": False, "error": "send one answer, or cancel"}
            if reply is not None and (not isinstance(reply, str) or not reply.strip() or len(reply) > 1000):
                return {"ok": False, "error": "an answer is 1-1000 characters"}
            try:
                reply_id = "pc-" + str(uuid.UUID(str(msg.get("reply_id"))))
            except ValueError:
                return {"ok": False, "error": "invalid reply ID"}
            try:
                import winston_jobs

                out = winston_jobs.answer_troubleshoot(self.dir, j["id"], reply=reply, action=action,
                                                       reply_id=reply_id)
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
            return {"ok": True, **out}
        if op == "voiceid":
            try:
                if self._voices is None:
                    import winston_voiceid
                    self._voices = winston_voiceid.Voices(self.dir.parent / "voiceid")
                if msg.get("do") in ("begin", "listen", "finish") and msg.get("consent") is not True:
                    return {"ok": False, "error": "he hasn't agreed to this"}
                return {"ok": True, **self._voices.do(str(msg.get("do")), str(msg.get("line") or "")[:200])}
            except Exception as exc:
                known = type(exc).__name__ == "Unavailable"
                return {"ok": False, "error": str(exc) if known else f"voice learning failed ({type(exc).__name__})"}
        if op in ("phone_status", "phone_invite", "phone_remove"):
            try:
                import winston_phone

                if op == "phone_invite":
                    return {"ok": True, "code": winston_phone.invite(self.dir, self.device), "seconds": winston_phone.INVITE_SECONDS, "url": winston_phone.address(self.dir)}
                if op == "phone_remove":
                    winston_phone.remove(self.dir, self.device, str(msg.get("key") or ""))
                return {"ok": True, "phones": winston_phone.phones(self.dir, self.device)}
            except Exception as exc:
                return {"ok": False, "error": f"the phone page isn't installed ({type(exc).__name__})"}
        if op == "email":
            try:
                import winston_jobs

                request = "pc-" + str(uuid.UUID(str(msg.get("id"))))
                text = msg.get("text")
                if not isinstance(text, str) or not text.strip() or len(text) > 4000:
                    return {"ok": False, "error": "say it in a sentence"}
                given = {key: str(msg[key]) for key in ("to", "subject", "message", "from_job") if msg.get(key)}
                return {"ok": True, **winston_jobs.submit_email(self.dir, self.device, [text], "desk", time.time(), request_id=request, **given)}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
        if op == "result":
            f, j = self._own_job(msg)
            if not f:
                return {"ok": False, "error": "unknown job"}
            jid = j["id"]
            if j["state"] != "done":
                self._tap_to_stop(j)             # a tap in the job's last seconds was meant for it, not as a wake for later
            res = self.dir / "results" / f"{jid}.json"
            dup = res.exists()
            j["state"] = "done"
            if dup:  # keep the first recorded result; count the duplicate report
                j["duplicate_reports"] = j.get("duplicate_reports", 0) + 1
            else:
                j["status"] = msg.get("status")
                self._write(res, msg)
            self._write(f, j)
            return {"ok": True, "duplicate": dup}
        return {"ok": False, "error": "unsupported operation"}

    def serve(self, rfile, wfile):
        def process(line):
            msg = None
            try:
                msg = json.loads(line)
                reply = self.handle(msg)
            except Exception as e:
                reply = {"ok": False, "error": f"bad request: {type(e).__name__}"}
            reply["rid"] = msg.get("rid") if isinstance(msg, dict) else None
            out = json.dumps(reply) + "\n"
            with self._reply_lock:
                try:
                    wfile.write(out)
                except TypeError:
                    wfile.write(out.encode())
                wfile.flush()

        for line in rfile:
            if isinstance(line, bytes):
                line = line.decode("utf-8", "replace")
            line = line.strip()
            if not line:
                continue
            threading.Thread(target=process, args=(line,), daemon=True).start()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", required=True)
    ap.add_argument("--state-dir", default=os.environ.get("WINSTON_STATE_DIR", "/var/lib/winston/jobs"))
    ap.add_argument("--voice-socket")
    ap.add_argument("--voice-device")
    a = ap.parse_args()
    if bool(a.voice_socket) != bool(a.voice_device):
        ap.error("--voice-socket and --voice-device must be provided together")
    Gate(Path(a.state_dir), a.device, a.voice_socket, a.voice_device).serve(sys.stdin, sys.stdout)


if __name__ == "__main__":
    main()
