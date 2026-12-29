"""Install a staged Winston update on the Pi, check it, and put the old version back if it doesn't work.

Nathan runs this from the laptop with "Update Winston Pi.cmd"; it isn't normally started by hand.

    python3 update_winston.py --check              what would change; needs no password
    sudo python3 update_winston.py --apply         back up, install, restart, check
    sudo python3 update_winston.py --rollback      put the last backup back

It only replaces Winston's own program files. It never touches credentials, contacts, SSH keys, the job
queue or the message database.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Staged file -> name in /usr/local/lib/winston, and whether it is added when it isn't there yet.
TOOLS = {"winston_job_gate.py": ("winston-job-gate", False), "winston_touch.py": ("winston-touch", False),
         "winston_jobs.py": ("winston_jobs.py", True), "winston_phone.py": ("winston_phone.py", True), "winston_voiceid.py": ("winston_voiceid.py", True),
         "passkey.py": ("passkey.py", True), "asks.py": ("asks.py", True)}
WHATSAPP = ("winston_whatsapp.py", "whatsapp_dialogue.py", "winston_maintenance.py", "winston_jobs.py",
            "capabilityguide.py", "coverage.json", "mailwords.py", "lookup_web.py", "winston_brain.py", "winston_phone.py", "passkey.py", "asks.py",
            "permissions.py", "winston_workshop.py", "winston_fallback.py",
            "phone.html", "phone.css", "phone.js", "phone.webmanifest", "phone-192.png", "phone-512.png")
VOICE = ("sherpa_onnx.whl", "sherpa_onnx_core.whl", "voice-model.onnx")       # sent when the laptop has them
# Welcome's face step. The program files come with every update; the models come along when the laptop has them.
FACE = {"face_verify.py": "verify.py", "face_session.py": "session.py"}
FACE_MODELS = {"face-yunet.onnx": ("yunet.onnx", "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"),
               "face-sface.onnx": ("sface.onnx", "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79")}
FACE_TRIAL = "home/winstonadmin/winston-acceptance-20261207/face"      # where it was proven on 7 December
# Piper, who stands in when Winston's own voice can't be used (winston_talk.py): one voice file and its description, sent when the laptop has them.
PIPER = {"piper-voice.onnx": "voice.onnx", "piper-voice.onnx.json": "voice.onnx.json"}
# What fetches a signed update when his PC asks (winston_update.py). Installed with every update, for root only to change.
FETCHER = ("winston_update.py", "update_winston.py", "release.py", "release.json")
FETCHER_UNITS = ("winston-update.service", "winston-update.path", "winston-update.timer")
GATE_USER, GROUP = "winston-worker", "winston-jobs"
# Two accounts work in these: the gateway's own and the one that listens for his PC, which turns his yes into a job. On 29 December
# "requests" belonged to one of them alone, and every yes from his PC failed with "Permission denied".
SHARED = ("requests", "queue", "approvals", "replies")
UNITS = {"touch": "winston-touch.service", "whatsapp": "winston-whatsapp.service"}


class UpdateProblem(RuntimeError):
    pass


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def steady():
    """A dropped connection must not stop the work halfway: carry on to the end, with or without someone reading along."""
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    signal.signal(signal.SIGPIPE, signal.SIG_IGN)


def tell(text):
    try:
        print(text, flush=True)
    except OSError:
        pass


class Updater:
    def __init__(self, stage=HERE, root="/", systemctl="systemctl", health="http://127.0.0.1:8787/healthz",
                 patience=20.0, say=tell):
        self.stage, self.root, self.say = Path(stage), Path(root), say
        self.systemctl, self.health, self.patience = systemctl, health, patience
        self.tools = self.root / "usr/local/lib/winston"
        self.app = self.root / "opt/winston/whatsapp"
        self.env = self.root / "etc/winston/whatsapp.env"
        self.jobs = self.root / "var/lib/winston/jobs"
        self.backups = self.root / "var/backups/winston"
        self.voice = self.root / "opt/winston/voiceid"
        self.face = self.root / "var/lib/winston/face"
        self.piper = self.root / "var/lib/winston/piper"
        self.trial = self.root / FACE_TRIAL
        self.drop_in = self.root / "etc/systemd/system/winston-whatsapp.service.d/phone.conf"

    # ---- looking
    def verify_stage(self):
        manifest = json.loads((self.stage / "manifest.json").read_text(encoding="utf-8"))
        for name, digest in manifest["files"].items():
            if Path(name).name != name or not (self.stage / name).is_file() or sha(self.stage / name) != digest:
                raise UpdateProblem(f"The staged copy of {name} is damaged. Nothing was changed.")
        if missing := (set(TOOLS) | set(WHATSAPP)) - set(manifest["files"]):
            raise UpdateProblem(f"The update is incomplete ({', '.join(sorted(missing))}). Nothing was changed.")
        return manifest

    def plan(self):
        """What would change. Files that aren't where the records say are reported, never guessed at."""
        changes, notes = [], []
        if not self.tools.is_dir():
            notes.append(f"{self.tools} isn't there, so the job gate and touch files are skipped.")
        else:
            # Python looks for the gate's own modules beside the file the link points to, not beside the link.
            home = (self.tools / "winston-job-gate").resolve().parent if (self.tools / "winston-job-gate").is_file() else self.tools
            for source, (name, add) in TOOLS.items():
                target = (home if add else self.tools) / name
                if target.is_file():
                    if sha(target) != sha(self.stage / source):
                        changes.append(("tool", source, target.resolve()))
                elif add:
                    changes.append(("tool", source, target))
                else:
                    notes.append(f"{target} isn't there, so it is skipped.")
        current = self.app / "current"
        if not current.is_dir():
            notes.append("WhatsApp isn't installed here, so it is skipped.")
        else:
            changed = [n for n in WHATSAPP if not (current / n).is_file() or sha(current / n) != sha(self.stage / n)]
            if changed:
                changes.append(("whatsapp", changed, current.resolve()))
        return changes, notes

    def active(self, unit):
        return subprocess.run([self.systemctl, "is-active", "--quiet", unit]).returncode == 0

    # ---- trying the new files before they go live
    def rehearse(self, changes):
        with tempfile.TemporaryDirectory() as folder:
            trial = Path(folder)
            for name in {*TOOLS, *WHATSAPP}:
                shutil.copy(self.stage / name, trial / name)
                if name.endswith(".py"):
                    try:
                        compile((trial / name).read_text(encoding="utf-8"), name, "exec")
                    except (SyntaxError, ValueError):
                        raise UpdateProblem(f"{name} has a fault in it. Nothing was changed.") from None
            said = subprocess.run([sys.executable, str(trial / "winston_job_gate.py"), "--device", "selftest",
                                   "--state-dir", str(trial / "jobs")], input='{"op":"hello","rid":1}\n',
                                  capture_output=True, text=True, timeout=30, env=os.environ | {"PYTHONDONTWRITEBYTECODE": "1"})
            # The gate answers on a thread, so an empty reply only means it closed first; a traceback is a fault.
            if said.returncode or "Traceback" in said.stderr:
                raise UpdateProblem("The new job gate doesn't start on this Pi. Nothing was changed.")
            for kind, _what, where in changes:
                if kind == "whatsapp":
                    test = subprocess.run([sys.executable, "-c", "import winston_whatsapp, whatsapp_dialogue, cryptography; "
                                           "from twilio.http.http_client import TwilioHttpClient; TwilioHttpClient(timeout=20)"],
                                          cwd=trial, capture_output=True, text=True, timeout=60,
                                          env=os.environ | {"PYTHONPATH": f"{trial}:{where / 'packages'}", "PYTHONDONTWRITEBYTECODE": "1"})
                    if test.returncode:
                        raise UpdateProblem("The new WhatsApp code doesn't load on this Pi. Nothing was changed.\n"
                                            + (test.stderr.strip().splitlines() or [""])[-1])

    # ---- changing
    def replace(self, source, target):
        """Swap a file in one move, keeping the old one's owner and permissions."""
        fresh = target.with_name(f".{target.name}.new")
        shutil.copyfile(source, fresh)
        like = target if target.exists() else target.parent
        old = like.stat()
        os.chmod(fresh, old.st_mode & 0o777 if target.exists() else 0o644)
        if os.geteuid() == 0:
            os.chown(fresh, old.st_uid, old.st_gid)
        os.replace(fresh, target)

    def point(self, target):
        link = self.app / "current.new"
        link.unlink(missing_ok=True)
        link.symlink_to(target)
        os.replace(link, self.app / "current")

    def apply(self, search_root=""):
        manifest = self.verify_stage()
        changes, notes = self.plan()
        for note in notes:
            self.say("Note: " + note)
        env_text = self._search_setting(search_root)
        around = self._around()
        if not changes and env_text is None and not around:
            self.say("The Pi already has this version.")
            self._note_version(json.dumps({"version": manifest["version"][:12], "number": manifest.get("number", 0)}))
            return
        self.rehearse(changes)
        running = {part: self.active(unit) for part, unit in UNITS.items()}
        backup = self.backups / time.strftime("%Y%m%d-%H%M%S")
        backup.mkdir(parents=True, mode=0o700)
        record = {"version": manifest["version"], "tools": [], "current": "", "env": False, "running": running, "installed": self._version_now()}
        for kind, what, where in changes:
            if kind == "tool":
                existed = where.exists()
                if existed:
                    shutil.copy2(where, backup / where.name)
                record["tools"].append({"path": str(where), "existed": existed})
            else:
                record["current"] = str(where)
        if env_text is not None:
            shutil.copy2(self.env, backup / "whatsapp.env")
            record["env"] = True
        record["drop_in"] = "phone page" in around
        (backup / "record.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
        self.say(f"Backed up to {backup}")
        try:
            for part, install in around.items():
                if install() is not False:
                    self.say(f"Installed the {part}")
            for kind, what, where in changes:
                if kind == "tool":
                    self.replace(self.stage / what, where)
                    self.say(f"Updated {where}")
                else:
                    self._new_release(where)
            if env_text is not None:
                self.replace_text(self.env, env_text)
                self.say(f"WhatsApp searches now use the {search_root} index")
            self._restart(running)
            self._check(running)
        except BaseException as exc:
            self.say(f"That didn't work ({exc or type(exc).__name__}), so I'm putting the old version back.")
            self.restore(backup)
            raise UpdateProblem("The update was undone. Winston is running the version he had before.") from None
        self._note_version(json.dumps({"version": manifest["version"][:12], "number": manifest.get("number", 0)}))
        self._refresh_gate()
        self.say(f"Done. The Pi is on version {manifest['version'][:12]}.")

    # ---- what the phone page and the voice need around them
    DROP_IN = """# Written by update_winston.py: the phone page keeps his phones here and answers Winston's questions.
[Service]
ReadWritePaths=/var/lib/winston/jobs/phone /var/lib/winston/jobs/approvals
"""

    def _group(self):
        """The group both accounts are in. On anything but the real Pi, whatever the job folder has."""
        if self.root == Path("/"):
            import grp
            try:
                return grp.getgrnam(GROUP).gr_gid
            except KeyError:
                pass
        return self.jobs.stat().st_gid

    def _closed(self):
        """The shared job folders one of the two accounts can't work in. Left out when this account may not look."""
        try:
            group, out = self._group(), []
            for name in SHARED:
                now = (self.jobs / name).stat() if (self.jobs / name).is_dir() else None
                if now is None or now.st_gid != group or now.st_mode & 0o2070 != 0o2070:
                    out.append(name)
            return out
        except OSError:
            return []

    def _open_folders(self):
        """The group may work in them, and what is made there stays the group's. Owners, files and everybody else's rights stay as they are."""
        for name in self._closed():
            place = self.jobs / name
            place.mkdir(exist_ok=True)
            if os.geteuid() == 0:
                os.chown(place, -1, self._group())
            os.chmod(place, place.stat().st_mode & 0o7777 | 0o2070)

    def _around(self):
        """What still has to be put in place, as {name: how}."""
        out = {}
        if self.jobs.is_dir() and self._closed():
            out["rights on the job folders"] = self._open_folders

        def right(folder, file, text):
            """There, the same, and open to the ordinary accounts. A strict umask on the Pi once made these root's only."""
            try:
                return folder.stat().st_mode & 0o005 == 0o005 and file.is_file() and file.read_text(encoding="utf-8") == text
            except OSError:
                return False
        if (self.app / "current").is_dir() and not ((self.jobs / "phone").is_dir() and right(self.drop_in.parent, self.drop_in, self.DROP_IN)):
            out["phone page"] = self._phone_place
        if all((self.stage / n).is_file() for n in VOICE):
            mark = hashlib.sha256("".join(sha(self.stage / n) for n in VOICE).encode()).hexdigest()
            if not right(self.voice / "packages", self.voice / "version", mark):
                out["voice learning"] = lambda: self._voice_place(mark)
        else:
            self.say("Note: the voice files didn't come along, so Winston can't learn voices yet.")
        if all((self.stage / n).is_file() for n in (*FACE, "requirements-face.txt")):
            mark = hashlib.sha256("".join([sha(self.stage / n) for n in (*FACE, "requirements-face.txt")] + [d for _n, d in FACE_MODELS.values()]).encode()).hexdigest()
            if not ((self.face / "private").is_dir() and right(self.face, self.face / "version", mark)):
                if all(self._face_model(staged, name, digest) for staged, (name, digest) in FACE_MODELS.items()):
                    out["face step"] = lambda: self._face_place(mark)
                else:
                    self.say("Note: the two face models didn't come along and aren't on this Pi, so Welcome can't learn a face yet. "
                             "Run the update again while the laptop is online.")
        if all((self.stage / n).is_file() for n in PIPER):
            mark = hashlib.sha256("".join(sha(self.stage / n) for n in PIPER).encode()).hexdigest()
            if not right(self.piper, self.piper / "version", mark):
                out["Piper, the stand-in voice"] = lambda: self._piper_place(mark)
        if all((self.stage / n).is_file() for n in (*FETCHER, *FETCHER_UNITS)):
            place, units = self.root / "usr/local/lib/winston-update", self.root / "etc/systemd/system"
            if not all((folder / n).is_file() and sha(folder / n) == sha(self.stage / n) for folder, names in ((place, FETCHER), (units, FETCHER_UNITS)) for n in names):
                out["signed updates"] = self._fetcher_place
        return out

    def _fetcher_place(self):
        """The fetcher and its three units. Nothing listens: it runs when his PC leaves a request, after a start, and to look."""
        place, units, command = self.root / "usr/local/lib/winston-update", self.root / "etc/systemd/system", self.root / "usr/local/sbin/winston-update"
        for folder in (place, units, command.parent):
            folder.mkdir(parents=True, exist_ok=True)
        os.chmod(place, 0o755)
        for folder, names in ((place, FETCHER), (units, FETCHER_UNITS)):
            for name in names:
                self.replace(self.stage / name, folder / name)
                os.chmod(folder / name, 0o644)
                if os.geteuid() == 0:
                    os.chown(folder / name, 0, 0)
        command.write_text('#!/bin/sh\nexec /usr/bin/python3 /usr/local/lib/winston-update/winston_update.py "$@"\n', encoding="ascii")
        os.chmod(command, 0o755)
        asked = self.jobs / "release"
        asked.mkdir(exist_ok=True)
        if os.geteuid() == 0:
            os.chown(asked, 0, self.jobs.stat().st_gid)
            os.chmod(asked, 0o2770)
        subprocess.run([self.systemctl, "daemon-reload"], check=True)
        for unit in FETCHER_UNITS[1:]:
            subprocess.run([self.systemctl, "enable", "--now", unit], check=True)

    def _note_version(self, text):
        """What runs here, for the next update to be newer than."""
        place = self.root / "var/lib/winston-update"
        place.mkdir(parents=True, exist_ok=True)
        os.chmod(place, 0o755)
        fresh = place / "installed.new"
        fresh.write_text(text, encoding="utf-8")
        os.chmod(fresh, 0o644)
        os.replace(fresh, place / "installed.json")

    def _version_now(self) -> str:
        try:
            return (self.root / "var/lib/winston-update/installed.json").read_text(encoding="utf-8")
        except OSError:
            return "{}"

    def _piper_place(self, mark):
        """Piper's voice file and a small Python of her own with the piper-tts package (MIT), owned by root. She is tried once here:
        if she can't say a word on this Pi, nothing is put in place and Winston simply stays silent when his own voice is out."""
        fresh = self.piper.with_name("piper.new")
        shutil.rmtree(fresh, ignore_errors=True)
        fresh.mkdir(parents=True)
        for staged, name in PIPER.items():
            shutil.copyfile(self.stage / staged, fresh / name)
        python = fresh / ".venv" / "bin" / "python"
        made = subprocess.run([sys.executable, "-m", "venv", str(fresh / ".venv")], capture_output=True, text=True, timeout=180)
        if not made.returncode:
            subprocess.run([str(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "piper-tts"], capture_output=True, text=True, timeout=900)
        try:
            spoken = b"" if made.returncode else subprocess.run([str(python), "-m", "piper", "--model", str(fresh / "voice.onnx"), "--output-raw"],
                                                                input=b"Piper here.\n", capture_output=True, timeout=180).stdout
        except (OSError, subprocess.SubprocessError):
            spoken = b""
        if len(spoken) < 8000:                   # less than a fifth of a second of sound: she didn't speak
            shutil.rmtree(fresh, ignore_errors=True)
            self.say("Note: Piper, the stand-in voice, couldn't be set up on this Pi (it needs the internet once). Winston's own voice is not affected.")
            return False
        (fresh / "version").write_text(mark, encoding="utf-8")
        for path in (fresh, *(p for p in fresh.rglob("*") if not p.is_symlink())):
            os.chmod(path, 0o755 if path.is_dir() or os.access(path, os.X_OK) else 0o644)
        old = self.piper.with_name("piper.old")
        shutil.rmtree(old, ignore_errors=True)
        if self.piper.exists():
            self.piper.rename(old)
        fresh.rename(self.piper)
        shutil.rmtree(old, ignore_errors=True)
        return True

    def _phone_place(self):
        for name in ("phone", "approvals"):
            place = self.jobs / name
            place.mkdir(exist_ok=True)
            if os.geteuid() == 0:
                like = self.jobs.stat()
                os.chown(place, place.stat().st_uid, like.st_gid)
                os.chmod(place, 0o2770)
        self.drop_in.parent.mkdir(parents=True, exist_ok=True)
        self.drop_in.write_text(self.DROP_IN, encoding="utf-8")
        os.chmod(self.drop_in.parent, 0o755)
        os.chmod(self.drop_in, 0o644)
        subprocess.run([self.systemctl, "daemon-reload"], check=True)

    def _voice_place(self, mark):
        """Its own folder, owned by root. Only the restricted account that listens for the PC gets to use the microphones."""
        fresh = self.voice.with_name("voiceid.new")
        shutil.rmtree(fresh, ignore_errors=True)
        (fresh / "packages").mkdir(parents=True)
        for wheel in VOICE[:2]:
            with zipfile.ZipFile(self.stage / wheel) as parts:
                parts.extractall(fresh / "packages")
        shutil.copyfile(self.stage / VOICE[2], fresh / "model.onnx")
        test = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1] + '/packages'); import sherpa_onnx as s; "
                               "s.SpeakerEmbeddingExtractor(s.SpeakerEmbeddingExtractorConfig(model=sys.argv[1] + '/model.onnx'))", str(fresh)],
                              capture_output=True, text=True, timeout=120, env=os.environ | {"PYTHONDONTWRITEBYTECODE": "1"})
        if test.returncode:
            shutil.rmtree(fresh, ignore_errors=True)
            raise UpdateProblem("The part that knows voices doesn't start on this Pi")
        (fresh / "version").write_text(mark, encoding="utf-8")
        for path in (fresh, *fresh.rglob("*")):               # whatever the umask was
            os.chmod(path, 0o755 if path.is_dir() else 0o644)
        shutil.rmtree(self.voice, ignore_errors=True)
        fresh.rename(self.voice)
        if os.geteuid() == 0 and self.root == Path("/"):
            # audio for the microphones; video for the camera; gpio for the touch pad (a group that may not exist yet)
            groups = ",".join(g for g in ("audio", "video", "gpio") if subprocess.run(["getent", "group", g], capture_output=True).returncode == 0)
            subprocess.run(["usermod", "-aG", groups, GATE_USER], check=True)

    def _face_model(self, staged, name, digest):
        """A model with the fingerprint it was proven with: the one sent along, else the Pi's own copy from the trial. None if neither."""
        for path in (self.stage / staged, self.trial / "models" / name, self.face / "models" / name):
            if path.is_file() and sha(path) == digest:
                return path
        return None

    def _face_tools(self, python, models):
        """Whether OpenCV starts here and loads both models."""
        return subprocess.run([str(python), "-c", "import sys, cv2, numpy; cv2.FaceDetectorYN.create(sys.argv[1] + '/yunet.onnx', '', (640, 480)); "
                               "cv2.FaceRecognizerSF.create(sys.argv[1] + '/sface.onnx', '')", str(models)],
                              capture_output=True, text=True, timeout=180, env=os.environ | {"PYTHONDONTWRITEBYTECODE": "1"}).returncode == 0

    def _face_place(self, mark):
        """What Welcome's face step needs, beside the job folder: the two programs, the two models and OpenCV, owned by root;
        and a private folder only the account that listens for the PC can open. His template, if there is one, is kept."""
        fresh = self.face.with_name("face.new")
        shutil.rmtree(fresh, ignore_errors=True)
        (fresh / "models").mkdir(parents=True)
        for staged, name in FACE.items():
            shutil.copyfile(self.stage / staged, fresh / name)
        for staged, (name, digest) in FACE_MODELS.items():
            shutil.copyfile(self._face_model(staged, name, digest), fresh / "models" / name)
        made = subprocess.run([sys.executable, "-m", "venv", "--system-site-packages", str(fresh / ".venv")], capture_output=True, text=True, timeout=180)
        python = fresh / ".venv" / "bin" / "python"
        works = lambda: python.exists() and self._face_tools(python, fresh / "models")
        if not made.returncode and not works():
            # The camera tools from the 7 December trial are the proven ones: copy them. Only if they are gone, fetch the same versions.
            packages = next(iter(sorted((fresh / ".venv" / "lib").glob("python*/site-packages"))), None)
            proven = next(iter(sorted((self.trial / ".venv" / "lib").glob("python*/site-packages"))), None)
            if packages and proven and (proven / "cv2").is_dir():
                shutil.copytree(proven, packages, dirs_exist_ok=True, symlinks=True)
            if not works():
                subprocess.run([str(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r", str(self.stage / "requirements-face.txt")],
                               capture_output=True, text=True, timeout=900)
        if made.returncode or not works():
            # Welcome's face step waits; everything else in this update still goes on.
            shutil.rmtree(fresh, ignore_errors=True)
            self.say("Note: the camera tools (OpenCV) don't start on this Pi, so Welcome can't learn a face yet.")
            return False
        (fresh / "version").write_text(mark, encoding="utf-8")
        for path in (fresh, *(p for p in fresh.rglob("*") if not p.is_symlink())):          # whatever the umask was
            os.chmod(path, 0o755 if path.is_dir() or os.access(path, os.X_OK) else 0o644)
        private = self.face / "private"
        if private.is_dir():
            shutil.move(str(private), str(fresh / "private"))        # his template and his choice stay exactly as they were
        else:
            (fresh / "private").mkdir()
        os.chmod(fresh / "private", 0o700)
        old = self.face.with_name("face.old")
        shutil.rmtree(old, ignore_errors=True)
        if self.face.exists():
            self.face.rename(old)
        fresh.rename(self.face)
        shutil.rmtree(old, ignore_errors=True)
        if os.geteuid() == 0 and self.root == Path("/"):
            shutil.chown(self.face / "private", GATE_USER, GROUP)
            for path in (self.face / "private").iterdir():
                shutil.chown(path, GATE_USER, GROUP)
            if subprocess.run(["getent", "group", "video"], capture_output=True).returncode == 0:
                subprocess.run(["usermod", "-aG", "video", GATE_USER], check=True)

    def replace_text(self, path, text):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "text"
            source.write_text(text, encoding="utf-8")
            self.replace(source, path)

    def _search_setting(self, root):
        """WhatsApp file searches fail when they name a folder the PC doesn't know. Point them at one it does."""
        if not root or not self.env.is_file():
            return None
        text = self.env.read_text(encoding="utf-8")
        values = dict(line.split("=", 1) for line in text.splitlines() if "=" in line and not line.startswith("#"))
        if "WINSTON_WHATSAPP_SEARCH_TOOL" in values or "WINSTON_WHATSAPP_SEARCH_ROOT" in values:
            return None
        device = self.jobs / "devices" / f"{values.get('WINSTON_WINDOWS_DEVICE', '')}.json"
        if not device.is_file() or root not in json.loads(device.read_text(encoding="utf-8")).get("roots", []):
            self.say(f"Note: {root} isn't approved for the PC, so the WhatsApp search folder stays as it is.")
            return None
        return (text.rstrip("\n") + f"\nWINSTON_WHATSAPP_SEARCH_TOOL=filepath_search\nWINSTON_WHATSAPP_SEARCH_ROOT={root}\n")

    def _new_release(self, current):
        digest = hashlib.sha256("".join(sha(self.stage / n) for n in WHATSAPP).encode()).hexdigest()[:16]
        target = self.app / digest
        if not target.exists():
            with tempfile.TemporaryDirectory(dir=self.app) as folder:
                copy = Path(folder) / "release"
                shutil.copytree(current, copy, symlinks=True)      # keeps its installed packages
                for name in WHATSAPP:
                    shutil.copyfile(self.stage / name, copy / name)
                    os.chmod(copy / name, 0o644)
                copy.rename(target)
        self.point(target)
        self.say(f"WhatsApp now points at {target}")

    def _restart(self, running):
        for part, unit in UNITS.items():
            if running[part]:              # something Nathan has switched off stays off
                subprocess.run([self.systemctl, "restart", unit], check=True)

    def _check(self, running):
        end = time.time() + self.patience
        for part, unit in UNITS.items():
            while running[part]:
                if self.active(unit) and (part != "whatsapp" or self._healthy()):
                    self.say(f"{unit} is running" + (" and answering" if part == "whatsapp" else ""))
                    break
                if time.time() > end:
                    raise UpdateProblem(f"{unit} didn't come up")
                time.sleep(0.5)
        time.sleep(min(3, self.patience / 5))      # and is still there a moment later
        for part, unit in UNITS.items():
            if running[part] and not self.active(unit):
                raise UpdateProblem(f"{unit} stopped again")

    def _healthy(self):
        try:
            with urllib.request.urlopen(self.health, timeout=3) as answer:
                return answer.read() == b"ok"
        except OSError:
            return False

    def _refresh_gate(self):
        """The PC's open connection still runs the old gate. Close it when idle; the PC reconnects by itself."""
        for path in (self.jobs / "queue").glob("*.json"):
            try:
                job = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if job.get("state") == "leased" and job.get("lease_until", 0) > time.time():
                self.say("The PC is busy with a job, so it picks up the new job gate when it next reconnects.")
                return
        if self.root == Path("/"):
            subprocess.run(["pkill", "-f", "^[^ ]*python3? .*winston-job-gate --device"], check=False)

    # ---- going back
    def restore(self, backup):
        record = json.loads((backup / "record.json").read_text(encoding="utf-8"))
        for item in record["tools"]:
            path = Path(item["path"])
            if item["existed"]:
                self.replace(backup / path.name, path)
            else:
                path.unlink(missing_ok=True)
        if record["current"]:
            self.point(Path(record["current"]))
        if record["env"]:
            self.replace(backup / "whatsapp.env", self.env)
        if "installed" in record:
            self._note_version(record["installed"])
        if record.get("drop_in"):
            self.drop_in.unlink(missing_ok=True)
            subprocess.run([self.systemctl, "daemon-reload"], check=False)
        for part, unit in UNITS.items():
            if record["running"][part]:
                subprocess.run([self.systemctl, "restart", unit], check=False)

    def rollback(self):
        found = sorted(p.parent for p in self.backups.glob("*/record.json"))
        if not found:
            raise UpdateProblem("There is no backup to go back to.")
        self.restore(found[-1])
        (found[-1] / "record.json").rename(found[-1] / "record.used.json")
        self.say(f"Put back the version from {found[-1].name}.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    for name in ("--check", "--apply", "--rollback"):
        mode.add_argument(name, action="store_true")
    parser.add_argument("--search-root", default="")
    args = parser.parse_args(argv)
    updater = Updater()
    try:
        if args.check:
            manifest = updater.verify_stage()
            changes, notes = updater.plan()
            extra = updater._around()
            print(f"Version {manifest['version'][:12]}")
            for kind, what, where in changes:
                print(f"  would update {where}" if kind == "tool" else f"  would update WhatsApp: {', '.join(what)}")
            print("\n".join([f"  would install the {part}" for part in extra] + ["  nothing to update"] * (not changes and not extra) + ["  note: " + n for n in notes]))
            return 0
        if os.geteuid():
            raise UpdateProblem("This needs sudo.")
        import fcntl
        lock = open("/run/winston-update.lock", "w")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        steady()
        updater.apply(args.search_root) if args.apply else updater.rollback()
    except BlockingIOError:
        print("Another update is already running.", file=sys.stderr)
        return 1
    except (UpdateProblem, OSError, subprocess.SubprocessError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
