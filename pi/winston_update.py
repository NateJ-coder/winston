"""The Pi's half of an update Nate published. It fetches; nobody gets a way in.

    sudo winston-update --look               what is published, and what runs here; changes nothing
    sudo winston-update <version>            install that version by hand (12 letters and digits), then stop
    sudo winston-update --back               put back what ran before the last update
    sudo winston-update --key                type the read-only GitHub key for the one repository; it is kept for root only

winston-update.service runs it as `--requested` when his PC asks, after a start, and once a day (which only looks). The PC can
say three things, and none of them is trusted for more than it says: "install" a version, "confirm" and "back". Whatever it asks,
only a release signed with Nate's key and newer than the one here is installed. After an install for the PC it waits for "confirm";
when that doesn't come, it puts the old version back, so the Pi and the PC end on the same version.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import release  # noqa: E402

CONFIRM_SECONDS, STALE_SECONDS = 20 * 60, 15 * 60
UUID = re.compile(r"[0-9a-f]{32}")


def tell(text):
    try:
        print(text, flush=True)
    except OSError:
        pass


class Update:
    def __init__(self, root="/", shelf=release.Shelf, run=subprocess.run, say=tell, clock=time.time, sleep=time.sleep, source=None):
        self.root, self.make_shelf, self.run, self.say, self.clock, self.sleep = Path(root), shelf, run, say, clock, sleep
        self.place = self.root / "var/lib/winston-update"           # root's own; the others may read it
        self.wanted = self.root / "var/lib/winston/jobs/release/request.json"      # written by the PC's gate
        self.key = self.root / "etc/winston/release-key"
        self.talk, self.unit = self.root / "opt/winston/talk", self.root / "etc/systemd/system/winston-talk.service"
        self.backups = self.root / "var/backups/winston"
        self.where = release.source(source)

    # ---- what is known
    def _read(self, path) -> dict:
        try:
            found = json.loads(Path(path).read_text(encoding="utf-8"))
            return found if isinstance(found, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write(self, name, data):
        self.place.mkdir(parents=True, exist_ok=True)
        os.chmod(self.place, 0o755)
        fresh = self.place / (name + ".new")
        fresh.write_text(json.dumps(data, indent=1), encoding="utf-8")
        os.chmod(fresh, 0o644)
        release.swap(fresh, self.place / name)

    def running(self) -> dict:
        return self._read(self.place / "installed.json")

    def status(self, state, version="", says="", **more):
        self._write("status.json", {"state": state, "version": version, "says": says, "at": self.clock(), "running": self.running(), **more})
        self.say(f"{state}: {says}" if says else state)

    def request(self) -> dict:
        """What the PC asked, read as untrusted: a small plain file, never a link, with only the words expected."""
        try:
            handle = os.open(self.wanted, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
            with os.fdopen(handle, "rb") as data:
                if not stat.S_ISREG(os.fstat(data.fileno()).st_mode):
                    return {}
                found = json.loads(data.read(2000))
        except (OSError, ValueError):
            return {}
        if (not isinstance(found, dict) or found.get("do") not in ("install", "confirm", "back") or not UUID.fullmatch(str(found.get("id")))
                or not release.VERSION.fullmatch(str(found.get("version"))) or not isinstance(found.get("at"), (int, float))
                or not -120 < self.clock() - found["at"] < STALE_SECONDS):
            return {}
        return found

    # ---- fetching
    def shelf(self):
        if not self.where:
            raise release.ReleaseProblem("Updates aren't set up in this build.")
        try:
            token = self.key.read_text(encoding="ascii").strip()
        except (OSError, ValueError):
            raise release.ReleaseProblem("The GitHub key isn't on the Pi yet. Run: sudo winston-update --key") from None
        return self.make_shelf(self.where, token)

    def look(self) -> dict:
        found = self.shelf().find()["manifest"]
        fresh = release.newer(found, self.running())
        return {"version": found["version"], "newer": fresh}

    # ---- changing
    def unpack(self, packed, folder):
        """Two flat folders of plain files, pi/ and talk/, and nothing else."""
        with tarfile.open(packed, "r:gz") as tar:
            for item in tar:
                if not item.isreg() or not re.fullmatch(r"(?:pi|talk)/[A-Za-z0-9_.-]+", item.name) or item.name.rsplit("/", 1)[1].startswith("."):
                    raise release.Refused("The update has something odd in it, so it was refused.")
                target = Path(folder) / item.name
                target.parent.mkdir(exist_ok=True)
                with tar.extractfile(item) as data, open(target, "wb") as out:
                    shutil.copyfileobj(data, out)
        if not all((Path(folder) / n).is_file() for n in ("pi/update_winston.py", "pi/manifest.json", "talk/install_talk.py")):
            raise release.Refused("The update isn't complete, so it was refused.")

    def _records(self) -> set:
        return {str(p.parent.name) for p in self.backups.glob("*/record.json")}

    def _step(self, script, *words) -> bool:
        return self.run([sys.executable, str(script), *words], stdin=subprocess.DEVNULL).returncode == 0

    def install(self, version, wait=False, request_id=""):
        """True when the version is on and stays on. Never left halfway, also when something nobody thought of goes wrong (a full disk, say)."""
        try:
            return self._install(version, wait, request_id)
        except Exception as error:
            if self._read(self.place / "status.json").get("state") in ("installing", "awaiting"):
                self.undo(f"Something went wrong ({type(error).__name__}), so the Pi went back to the version before.", version, request_id)
            else:
                self.status("failed", version, f"Something went wrong ({type(error).__name__}). Nothing was changed.", request=request_id)
            return False

    def _install(self, version, wait, request_id):
        before = self.running()
        if before.get("version") == version:
            self.status("done", version, "This version was already here.", request=request_id)
            return True
        with tempfile.TemporaryDirectory(prefix="winston-update-") as folder:
            os.chmod(folder, 0o700)
            self.status("fetching", version, request=request_id)
            try:
                shelf = self.shelf()
                found = shelf.find(version)
                if not release.newer(found["manifest"], before):
                    raise release.Refused("That version isn't newer than the one here, so it was refused.")
                packed = shelf.fetch(found, "pi", Path(folder))
                stage = Path(folder) / "stage"
                stage.mkdir()
                self.unpack(packed, stage)
            except (release.ReleaseProblem, tarfile.TarError, OSError, EOFError) as error:
                self.status("failed", version, str(error) or type(error).__name__, request=request_id)
                return False
            self.status("installing", version, request=request_id)
            held = {"version": version, "before": before, "record": "", "talk": "", "unit": "", "at": self.clock()}
            link = self.talk / "current"
            if link.is_symlink():
                held.update(talk=str(link.resolve()), unit=self.unit.read_text(encoding="utf-8") if self.unit.is_file() else "")
            known = self._records()
            self._write("undo.json", held)                      # written before anything changes, so a power cut can be undone
            good = self._step(stage / "pi/update_winston.py", "--apply")
            held["record"] = next(iter(sorted(self._records() - known)), "")
            self._write("undo.json", held)
            if good and held["talk"]:
                daily = re.search(r"WINSTON_VOICE_DAILY=(\d+)", held["unit"])
                good = self._step(stage / "talk/install_talk.py", "--apply", *(["--daily", daily[1]] if daily else []))
            if not good:
                self.undo("The new version didn't start properly on the Pi.", version, request_id)
                return False
            self._write("installed.json", {"version": version, "number": found["manifest"]["number"]})
        if not wait:
            self._settled(version, request_id)
            return True
        self.status("awaiting", version, "Waiting for his PC to say it is on the new version too.", since=self.clock(), request=request_id)
        return self.settle()

    def _settled(self, version, request_id=""):
        self.status("done", version, "The new version is on.", request=request_id)

    def settle(self):
        """Wait for the PC. After a power cut this carries on where it was."""
        now = self._read(self.place / "status.json")
        version, since = now.get("version", ""), now.get("since", 0)
        while True:
            asked = self.request()
            if asked.get("version") == version and asked["at"] >= since - 5:
                if asked["do"] == "confirm":
                    self._settled(version, now.get("request", ""))
                    return True
                if asked["do"] == "back":
                    self.undo("His PC went back to the version before, so the Pi did too.", version, now.get("request", ""))
                    return False
            if not 0 <= self.clock() - since < CONFIRM_SECONDS:
                self.undo("His PC never said it was on the new version, so the Pi went back.", version, now.get("request", ""))
                return False
            self.sleep(2)

    def undo(self, why, version="", request_id="") -> bool:
        held = self._read(self.place / "undo.json")
        if not held:
            self.status("failed", version, "There is nothing to go back to.", request=request_id)
            return False
        good = True
        record = str(held.get("record") or "")
        if not record:                                          # the power went between the backup being made and being written down
            fresh = [p.parent for p in self.backups.glob("*/record.json") if p.stat().st_mtime >= held["at"] - 1]
            record = max(fresh).name if fresh else ""
        if record and (self.backups / record / "record.json").is_file():
            tool = HERE / "update_winston.py"
            good = self._step(tool, "--rollback") and good      # puts back the newest backup, which is this one
        old = Path(held["talk"]) if held.get("talk") else None
        link = self.talk / "current"
        if old and old.is_dir() and link.resolve() != old.resolve():
            fresh = self.talk / "current.new"
            fresh.unlink(missing_ok=True)
            fresh.symlink_to(old)
            os.replace(fresh, link)
            if held.get("unit"):
                self.unit.write_text(held["unit"], encoding="utf-8")
            for what in (["daemon-reload"], ["restart", "winston-talk.service"]):
                good = self.run(["systemctl", *what], stdin=subprocess.DEVNULL).returncode == 0 and good
        self._write("installed.json", held.get("before") or {})
        (self.place / "undo.json").unlink(missing_ok=True)
        self.status("back" if good else "trouble", version, why + ("" if good else " Not everything could be put back: Nate has to look."), request=request_id)
        return good

    # ---- as the service
    def requested(self):
        """One turn: finish what a power cut left, then do what the PC asked, or just look."""
        now = self._read(self.place / "status.json")
        if now.get("state") == "awaiting":
            self.settle()
            return
        if now.get("state") == "installing":
            self.undo("The power went during the update, so the Pi went back to the version before.", now.get("version", ""), now.get("request", ""))
            return
        if now.get("state") == "fetching":              # nothing had been changed yet
            self.status("failed", now.get("version", ""), "The power went while the update was coming in. Nothing was changed.", request=now.get("request", ""))
        asked = self.request()
        if asked.get("do") == "install" and asked["id"] != self._read(self.place / "seen.json").get("id"):
            self._write("seen.json", {"id": asked["id"]})
            self.install(asked["version"], wait=True, request_id=asked["id"])
            return
        if asked or self.clock() - self._read(self.place / "looked.json").get("at", 0) < 20 * 3600 or not self.where or not self.key.is_file():
            return
        try:
            found = self.look()
        except release.ReleaseProblem as error:
            found = {"says": str(error)}
        self._write("looked.json", {"at": self.clock(), **found})

    def keep_key(self, token):
        if not re.fullmatch(r"(?:github_pat_[A-Za-z0-9_]{20,250}|gh[a-z]_[A-Za-z0-9]{20,250})", token):
            raise release.ReleaseProblem("That doesn't look like a GitHub key. Nothing was saved.")
        self.key.parent.mkdir(parents=True, exist_ok=True)
        fresh = self.key.with_name("release-key.new")
        fresh.unlink(missing_ok=True)
        with os.fdopen(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="ascii") as out:
            out.write(token)
        os.replace(fresh, self.key)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="winston-update", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("version", nargs="?", default="")
    for name in ("--look", "--back", "--key", "--requested"):
        what.add_argument(name, action="store_true")
    args = parser.parse_args(argv)
    if os.geteuid():
        print("This needs sudo.", file=sys.stderr)
        return 1
    import fcntl
    lock = open("/run/winston-update-fetch.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("An update is already busy.", file=sys.stderr)
        return 1
    update = Update()
    try:
        if args.key:
            update.keep_key(getpass.getpass("The read-only GitHub key (nothing shows while you type): ").strip())
            print("Saved, for root only.")
        elif args.look:
            print("Runs now:", update.running().get("version") or "a version from before this updater")
            found = update.look()
            print("Published:", found["version"], "(newer)" if found["newer"] else "(not newer)")
        elif args.back:
            return 0 if update.undo("Put back by hand.", update.running().get("version", "")) else 1
        elif args.requested:
            update.requested()
        else:
            if not release.VERSION.fullmatch(args.version):
                raise release.ReleaseProblem("A version is 12 letters and digits, like 965023b4679e.")
            return 0 if update.install(args.version) else 1
    except release.ReleaseProblem as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
