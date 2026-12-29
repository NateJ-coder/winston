"""An update Nate published: found, checked, asked about, and put on together with the desk unit.

Winston looks once a day, and when "Check now" is pressed in Settings. What he finds is fetched and checked against Nate's key
(release.py) before anyone is asked anything. Then he asks, once a day at most: a card in Today, and aloud when his dad is at his
desk. Nothing is installed without "Install now" (pressed, or said in his own recognised voice) or "Tonight".

The desk unit goes first and checks itself, then this PC switches with the same script Nate uses from his laptop
(pc_release.ps1), which goes back by itself when the new version doesn't answer. The desk unit keeps the new version only when
this PC says it is on it too; otherwise both go back. His settings and saved keys live outside the builds and stay.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import threading
import time
import uuid
from pathlib import Path

from . import paths, release, report

DAY, ASKED_SECONDS, PI_SECONDS, SWITCH_SECONDS, SETTLE_SECONDS = 24 * 3600, 60, 25 * 60, 9 * 60, 25 * 60
EVENING, NIGHT, STILL = 19, 23, 10 * 60          # "Tonight": between these hours, once he has left the PC alone this long
TITLE = "Nate has an update for me. Install it now?"
ABOUT = "It takes about two minutes. I close and come back by myself, and your settings stay. If anything is wrong I go back to how I am now."


def here() -> dict:
    """The build this app is: {"version", "number"}. Written by build.ps1; {} when run from the source."""
    try:
        found = json.loads((Path(__file__).resolve().parent / "build.json").read_text(encoding="utf-8"))
        return {"version": str(found["version"])[:12], "number": int(found["number"])}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


# ------------------------------------------------------------------ the read-only key
def _key_file() -> Path:
    return paths.data_dir() / "update-key.dpapi"


def save_key(key: str):
    if not re.fullmatch(r"(?:github_pat_[A-Za-z0-9_]{20,250}|gh[a-z]_[A-Za-z0-9]{20,250})", key.strip()):
        raise ValueError("That doesn't look like a GitHub key.")
    import win32crypt
    _key_file().write_bytes(win32crypt.CryptProtectData(key.strip().encode(), "Winston updates", None, None, None, 1))


def forget_key():
    _key_file().unlink(missing_ok=True)


def load_key() -> str:
    try:
        import win32crypt
        return win32crypt.CryptUnprotectData(_key_file().read_bytes(), None, None, None, 1)[1].decode()
    except Exception:                       # not saved, or saved by another Windows user
        return ""


# ------------------------------------------------------------------ the script that switches, the one Nate's laptop uses
def _home() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Winston"


def _switcher() -> Path:
    beside = Path(__file__).resolve().parent
    return next(p for p in (beside / "pc_release.ps1", beside.parent / "tools" / "pc_release.ps1") if p.is_file())


def _script(*words, wait=None):
    """Runs pc_release.ps1 from a copy outside the build, because the build is what is being replaced."""
    folder = _home() / "Incoming"
    folder.mkdir(parents=True, exist_ok=True)
    copy = folder / "pc_release.ps1"
    copy.write_bytes(_switcher().read_bytes())
    command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(copy), *words, "-FromApp"]
    if wait:
        done = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=wait, stdin=subprocess.DEVNULL, creationflags=0x08000000)
        return done.returncode == 0, (done.stdout.strip().splitlines() or [""])[-1]
    with open(folder / "update.log", "wb") as log:           # it outlives this Winston: he closes in the middle of it
        subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=log, close_fds=True, cwd=str(folder),
                         creationflags=0x08000000 | 0x00000200)
    return True, ""


class Updates:
    def __init__(self, app, clock=time.time, shelf=release.Shelf, script=_script, source=None, mine=None, key=load_key):
        self.app, self.clock, self.make_shelf, self.script, self.key = app, clock, shelf, script, key
        self.where = release.source() if source is None else source
        self.mine = here() if mine is None else mine
        self.file = paths.data_dir() / "update.json"
        self.began = clock()
        self.lock, self.busy, self._stop = threading.RLock(), threading.Lock(), threading.Event()
        self.state = self._load()

    # ---- what is remembered
    def _load(self) -> dict:
        try:
            found = json.loads(self.file.read_text(encoding="utf-8"))
            return found if isinstance(found, dict) else {}
        except (OSError, ValueError):
            return {}

    def _set(self, **changes):
        with self.lock:
            self.state = {k: v for k, v in {**self.state, **changes}.items() if v is not None}
            fresh = self.file.with_suffix(".new")
            fresh.write_text(json.dumps(self.state, indent=1), encoding="utf-8")
            release.swap(fresh, self.file)

    def _outcome(self, text):
        """For Nate: the developer report and Settings. Only what the updater itself did."""
        self._set(outcome=text, outcome_at=self.clock())
        report.add("update", text)
        self.app.worker.event("Update: " + text)

    def _came_off(self, version) -> list:
        """One that didn't work here isn't offered again every day. Nate publishes the next one."""
        return [*[v for v in self.state.get("came_off", []) if v != version], version][-20:]

    def _today(self) -> str:
        return dt.datetime.fromtimestamp(self.clock()).strftime("%Y-%m-%d")

    @property
    def on(self) -> bool:
        return bool(self.where and self.mine.get("number")) and self.app.cfg.get("mode") != "demo" and not getattr(self.app, "practice_mode", False)

    # ---- the desk unit
    def _pi(self, do, **more) -> dict:
        transport = self.app.worker.transport
        if transport is None or getattr(transport, "simulated", False):
            return {}
        try:
            reply = transport.request({"op": "release_" + do, **more}, timeout=10)
        except Exception:                                     # not connected just now
            return {}
        return reply if isinstance(reply, dict) and reply.get("ok") else {}

    # ---- looking
    def check(self) -> str:
        """Look, fetch and check. Returns what to tell the person who pressed the button."""
        if not self.on:
            return "Updates aren't set up in this build yet."
        if not self.busy.acquire(blocking=False):
            return "I'm already busy with an update."
        try:
            if self.state.get("phase"):
                return "An update is being installed."
            self._set(checked=self.clock())
            token = self.key()
            if not token:
                return "First save the GitHub key for updates here."
            try:
                shelf = self.make_shelf(self.where, token)
                found = shelf.find()
                manifest = found["manifest"]
                if not release.newer(manifest, self.mine):
                    self._set(ready=None)
                    return "This is the newest version."
                version = manifest["version"]
                if version in self.state.get("came_off", []):
                    return "The newest update was tried and came off again. I'm waiting for Nate's next one."
                if (self.state.get("ready") or {}).get("version") == version:
                    return "There is an update. It's ready, and waiting for a yes in Today."
                packed = shelf.fetch(found, "pc", self._inbox())
                sha = manifest["files"][packed.name]["sha256"]
                target = self._inbox() / f"{version}.zip"
                release.swap(packed, target)
                good, said = self.script("-Do", "stage", "-Version", version, "-Sha", sha, wait=900)
                if not good:
                    raise release.ReleaseProblem("The update couldn't be unpacked here: " + said[:200])
            except (release.ReleaseProblem, OSError, subprocess.SubprocessError) as error:
                self._outcome(f"not taken: {error}")
                return str(error)
            self._set(ready={"version": version, "number": manifest["number"]}, asked=None, tonight=None)
            self._outcome(f"{version} is fetched, signed by Nate and ready")
            return "There is an update. It's ready, and waiting for a yes in Today."
        finally:
            self.busy.release()

    def _inbox(self) -> Path:
        folder = _home() / "Incoming"
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    # ---- asking
    def card(self) -> dict | None:
        """What Today shows, or None."""
        ready = self.state.get("ready") or {}
        if not self.on or not ready or self.state.get("phase") or self.state.get("tonight") == self._today() or self.state.get("not_now") == self._today():
            return None
        return {"id": "update-" + ready["version"], "title": TITLE, "about": ABOUT, "yes": "Install now", "later": "Tonight", "no": "Not now"}

    def ask(self):
        """Once a day: the card, and aloud when he is at his desk and may be spoken to."""
        card, reach = self.card(), self.app.reach
        if card is None or self.state.get("asked") == self._today():
            return
        how = reach.tell("update", TITLE, speak=False, card=lambda: self.app.worker._needs_him(card["id"], TITLE, "Nate has an update", 600))
        if how == "held":
            return                                             # away: asked when he is back, not into an empty room
        self._set(asked=self._today())
        if how == "spoken":
            key = uuid.uuid4().hex
            if self._pi("ask", id=key):
                self._set(spoken={"id": key, "at": self.clock()})

    def heard(self, payload: dict):
        """His spoken answer, from the desk unit. It counts only for the question just asked, once."""
        spoken = self.state.get("spoken") or {}
        self._set(spoken=None)
        if not spoken or payload.get("ask") != spoken.get("id") or not 0 <= self.clock() - spoken.get("at", 0) <= ASKED_SECONDS:
            return
        if payload.get("answer") in ("yes", "tonight", "no"):
            self.answer({"yes": "now"}.get(payload["answer"], payload["answer"]))

    def answer(self, choice) -> str:
        card = self.card()
        if card is None:
            return "There's no update waiting."
        from . import screenoverlay
        screenoverlay.answered(card["id"])
        if choice == "now":
            threading.Thread(target=self.install, name="winston-update", daemon=True).start()
            return "Thank you. I'll be back in about two minutes."
        if choice == "tonight":
            self._set(tonight=self._today())
            return "All right. I'll do it this evening, once you've left the PC alone for a while."
        self._set(not_now=self._today())
        return "All right, not now. I'll ask again tomorrow."

    # ---- installing
    def install(self) -> bool:
        """The desk unit first. Only when it is on the new version and well does this PC switch."""
        if not self.busy.acquire(timeout=1200):               # he said yes while today's look was still fetching: it goes on after that
            return False
        try:
            ready = self.state.get("ready") or {}
            if not self.on or not ready or self.state.get("phase"):
                return False
            version, key = ready["version"], uuid.uuid4().hex
            if self.app.worker.status().get("current"):
                self._set(tonight=self._today())
                self._outcome("waiting: Winston is in the middle of a task")
                return False
            known = self._pi("status")
            if not known.get("available"):
                self._outcome("not started: the desk unit isn't connected, or it can't fetch updates yet")
                return False
            self._set(phase="desk", version=version, before=self.mine.get("version"), request=key, since=self.clock(), tonight=None)
            if not self._pi("install", id=key, version=version):
                self._set(phase=None)
                self._outcome("not started: the desk unit didn't take the request")
                return False
            how, says = self._desk(version, key)
            if how != "awaiting" and how != "done":
                self._pi("back", id=uuid.uuid4().hex, version=version)
                gone = how in ("back", "trouble")               # it was tried and didn't work; a broken download may be tried again
                self._set(phase=None, ready=None if gone else ready, not_now=self._today(), **({"came_off": self._came_off(version)} if gone else {}))
                self._outcome(f"{version} was not installed on either: the desk unit said: {says or 'nothing in time'}")
                return False
            self._set(phase="switch", since=self.clock())
            self.script("-Do", "switch", "-Version", version)
            return True
        finally:
            self.busy.release()

    def _desk(self, version, key) -> tuple:
        """Wait for the desk unit. It restarts its own parts meanwhile, so the connection may drop for a while."""
        while self.clock() - self.state["since"] < PI_SECONDS and not self._stop.is_set():
            now = self._pi("status").get("status") or {}
            if now.get("request") == key and now.get("version") == version and now.get("state") in ("awaiting", "done", "failed", "back", "trouble"):
                return now["state"], now.get("says", "")
            self._pause(3)
        return "", ""

    def _pause(self, seconds):
        self._stop.wait(seconds)

    def settle(self):
        """After a start, or when the switch never came: make the PC and the desk unit end on the same version."""
        phase, version = self.state.get("phase"), self.state.get("version")
        if phase == "desk" and self.began > self.state.get("since", 0):              # this PC was restarted while the desk unit was busy
            if self._pi("back", id=uuid.uuid4().hex, version=version):
                self._set(phase=None)
                self._outcome(f"{version} was given up: this PC restarted in the middle, so the desk unit goes back too")
            return
        if phase != "switch":
            return
        since = self.state.get("since", 0)
        if self.mine.get("version") == version:                                       # the new one, running
            known = self._pi("status")
            now = known.get("status") or {}
            if now.get("version") == version and now.get("state") == "awaiting":
                self._pi("confirm", id=uuid.uuid4().hex, version=version)
                return                                                                # said again until it answers "done"
            if (known.get("installed") or {}).get("version") == version and now.get("state") == "done":
                self._set(phase=None, ready=None, version=None, before=None)
                self._outcome(f"{version} is on, on this PC and the desk unit")
                self.app.reach.tell("updated", "The update is on. Everything is as you left it.", minor=True)
            elif now.get("state") in ("back", "failed", "trouble") or (not known and self.clock() - since > SETTLE_SECONDS):
                self._set(phase="back", came_off=self._came_off(version))
                self._outcome(f"{version} came off again: " + (now.get("says") or "the desk unit can't be reached"))
                self.script("-Do", "back")
        elif self.began > since or self.clock() - since > SWITCH_SECONDS:             # the old one, back again or never left
            if self._pi("back", id=uuid.uuid4().hex, version=version):
                self._set(phase=None, ready=None, version=None, before=None, not_now=self._today(), came_off=self._came_off(version))
                there = self._pi("status").get("status") or {}
                stays = there.get("version") == version and there.get("state") == "done"       # it was put there by hand, so it isn't this update's to take off
                self._outcome(f"{version} didn't start on this PC, so this PC is on the version before. " + (
                    "The desk unit had it already and keeps it: Nate has to bring them together" if stays else "The desk unit goes back too"))

    # ---- all day
    def turn(self):
        if not self.on:
            return
        if self.state.get("phase") == "back" and self.mine.get("version") != self.state.get("version"):
            self._set(phase=None, ready=None, version=None, before=None, not_now=self._today())
            return
        if self.state.get("phase"):
            return self.settle()
        if self.clock() - self.state.get("checked", 0) > DAY and self.key():
            self.check()
        now = dt.datetime.fromtimestamp(self.clock())
        if self.state.get("ready") and self.state.get("tonight") == self._today():
            if EVENING <= now.hour < NIGHT and self.app.reach.idle() >= STILL and not self.app.reach.on_a_call():
                self.install()
            return
        self.ask()

    def start(self):
        def run():
            while not self._stop.wait(15):
                try:
                    self.turn()
                except Exception as error:                     # noqa: BLE001 - looking for an update must never stop Winston
                    self.app.worker.event(f"The updater stumbled: {type(error).__name__}", "warn")
        threading.Thread(target=run, name="winston-updates", daemon=True).start()

    def stop(self):
        self._stop.set()

    def view(self) -> dict:
        """For Settings."""
        return {"on": self.on, "key_saved": _key_file().is_file(), "version": self.mine.get("version", ""), "checked": self.state.get("checked", 0),
                "ready": (self.state.get("ready") or {}).get("version", ""), "busy": bool(self.state.get("phase")), "outcome": self.state.get("outcome", ""),
                "outcome_at": self.state.get("outcome_at", 0)}
