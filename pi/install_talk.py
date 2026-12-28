"""Puts talking at the desk on the Pi. Nathan starts this from the laptop with "Finish Winston Pi.cmd", after the local models.

    python3 install_talk.py --check          what is there and what is missing; changes nothing
    sudo python3 install_talk.py --apply     install, start, and go back if it doesn't start
    sudo python3 install_talk.py --remove    take it off again; WhatsApp and everything else stay

It needs the speech model (install_brain.py), the updated WhatsApp service and the ElevenLabs key already kept on the Pi.
"""
from __future__ import annotations

import argparse
import json
import os
import pwd
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILES = ("winston_talk.py", "winston_ears.py", "winston_voiceid.py", "winston_voices.py", "winston_voicemaker.py")
PACKS = ("butler.json", "friendly.json", "brief.json")
USER, WORKER, GROUP, UNIT = "winstonadmin", "winston-worker", "winston-jobs", "winston-talk.service"


class Problem(RuntimeError):
    pass


def tell(text):
    try:
        print(text, flush=True)
    except OSError:
        pass


class Installer:
    def __init__(self, root="/", run=subprocess.run, say=tell, uid=None, patience=60.0):
        self.root, self.run, self.say, self.patience = Path(root), run, say, patience
        self.uid = uid if uid is not None else pwd.getpwnam(USER).pw_uid
        self.app, self.unit = self.root / "opt/winston/talk", self.root / "etc/systemd/system" / UNIT
        self.jobs, self.voiceid = self.root / "var/lib/winston/jobs", self.root / "var/lib/winston/voiceid"

    def _ok(self, *what) -> bool:
        return self.run([*what], capture_output=True).returncode == 0

    def check(self):
        missing = []
        if not (self.root / "opt/winston/ears/model/model.bin").is_file():
            missing.append("the speech model: the local models step has to finish first")
        whatsapp = self.root / "opt/winston/whatsapp/current/winston_whatsapp.py"
        if not whatsapp.is_file() or "def open_desk" not in whatsapp.read_text(encoding="utf-8"):
            missing.append("the updated WhatsApp service: the first step has to finish first")
        for tool, package in (("arecord", "alsa-utils"), ("pw-play", "pipewire-bin")):
            if not self._ok("sh", "-c", f"command -v {tool}"):
                missing.append(f"{tool}. Run: sudo apt install {package}")
        if not self.jobs.is_dir():
            missing.append(f"{self.jobs}")
        for name in PACKS:
            json.loads((HERE / name).read_text(encoding="utf-8"))
        if missing:
            raise Problem("Still missing:\n  " + "\n  ".join(missing))
        self.say("Everything talking needs is here.")

    def _own(self, path, user, group, mode):
        path.mkdir(parents=True, exist_ok=True)
        self.run(["chown", f"{user}:{group}", str(path)], check=True)
        os.chmod(path, mode)

    def apply(self, daily=5000):
        self.check()
        if not (self.root / "etc/winston/credentials.encrypted/ELEVENLABS_API_KEY").is_file():
            raise Problem("The ElevenLabs key isn't on the Pi. Run setup_provider_credentials.py there first.")
        place = self.app / time.strftime("%Y%m%d-%H%M%S")
        (place / "packs").mkdir(parents=True)
        for name in FILES:
            shutil.copyfile(HERE / name, place / name)
        for name in PACKS:
            shutil.copyfile(HERE / name, place / "packs" / name)
        for path in [place, *place.rglob("*")]:
            os.chmod(path, 0o755 if path.is_dir() else 0o644)
        self._own(self.jobs / "talk", USER, GROUP, 0o2770)
        if self.voiceid.is_dir():                       # so he is known when he speaks; made readable for that group, not for everyone
            os.chmod(self.voiceid, 0o750)
            if (self.voiceid / "voice.json").is_file():
                os.chmod(self.voiceid / "voice.json", 0o640)
        self.run(["loginctl", "enable-linger", USER], check=False)          # his speaker's sound system runs without anyone signed in
        before = (self.app / "current").resolve() if (self.app / "current").is_symlink() else None
        old = self.unit.read_text(encoding="utf-8") if self.unit.is_file() else None
        text = (HERE / UNIT).read_text(encoding="utf-8")
        for mark, value in (("@UID@", self.uid), ("@DAILY@", daily), ("@VOICEGROUP@", WORKER if self._ok("getent", "group", WORKER) else "")):
            text = text.replace(mark, str(value))
        try:
            self._point(place)
            self.unit.write_text(text, encoding="utf-8")
            os.chmod(self.unit, 0o644)
            for what in (["daemon-reload"], ["enable", UNIT], ["restart", UNIT]):
                self.run(["systemctl", *what], check=True)
            self._wait()
        except BaseException as exc:
            self.say(f"Talking didn't start ({exc or type(exc).__name__}). Putting things back.")
            self.run(["journalctl", "-u", UNIT, "-n", "15", "--no-pager", "-o", "cat"], check=False)
            self.run(["systemctl", "disable", "--now", UNIT], check=False)
            if before and old:
                self._point(before)
                self.unit.write_text(old, encoding="utf-8")
                self.run(["systemctl", "daemon-reload"], check=False)
                self.run(["systemctl", "enable", "--now", UNIT], check=False)
            else:
                (self.app / "current").unlink(missing_ok=True)
                self.unit.unlink(missing_ok=True)
                self.run(["systemctl", "daemon-reload"], check=False)
            shutil.rmtree(place, ignore_errors=True)
            raise Problem("Nothing was changed.") from None
        for left in self.app.iterdir():
            if left.is_dir() and not left.is_symlink() and left not in (place, before):
                shutil.rmtree(left, ignore_errors=True)
        self.say(f"Winston is listening for his name. He may speak {daily} characters a day, about {max(1, round(daily / 900))} minutes.")

    def _point(self, place):
        link = self.app / "current.new"
        link.unlink(missing_ok=True)
        link.symlink_to(place)
        os.replace(link, self.app / "current")

    def _wait(self):
        """Up when it says so itself, with the speech model loaded and the microphones answering."""
        state, began, end = self.jobs / "talk" / "state.json", time.time(), time.monotonic() + self.patience
        while time.monotonic() < end:
            try:
                found = json.loads(state.read_text(encoding="utf-8"))
                if found["at"] >= began and found["state"] != "off":
                    if found.get("mic"):
                        raise Problem("the microphones aren't answering")
                    return
            except (OSError, ValueError, KeyError):
                pass
            time.sleep(1)
        raise Problem("it doesn't answer")

    def remove(self):
        self.run(["systemctl", "disable", "--now", UNIT], check=False)
        self.unit.unlink(missing_ok=True)
        self.run(["systemctl", "daemon-reload"], check=False)
        shutil.rmtree(self.app, ignore_errors=True)
        self.say("Winston no longer listens at the desk. WhatsApp and the rest are as they were.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    for name in ("--check", "--apply", "--remove"):
        mode.add_argument(name, action="store_true")
    parser.add_argument("--daily", type=int, default=5000, help="characters he may speak in a day")
    args = parser.parse_args(argv)
    try:
        installer = Installer()
        if args.check:
            installer.check()
            return 0
        if os.geteuid():
            raise Problem("This needs sudo.")
        if not 0 <= args.daily <= 60000:
            raise Problem("That daily limit isn't sensible.")
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        signal.signal(signal.SIGPIPE, signal.SIG_IGN)
        installer.remove() if args.remove else installer.apply(args.daily)
    except (Problem, KeyError, ValueError, OSError, subprocess.SubprocessError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
