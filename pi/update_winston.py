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
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Staged file -> name in /usr/local/lib/winston, and whether it is added when it isn't there yet.
TOOLS = {"winston_job_gate.py": ("winston-job-gate", False), "winston_touch.py": ("winston-touch", False),
         "winston_jobs.py": ("winston_jobs.py", True)}
WHATSAPP = ("winston_whatsapp.py", "whatsapp_dialogue.py", "winston_maintenance.py", "winston_jobs.py",
            "capabilityguide.py", "coverage.json", "mailwords.py")
UNITS = {"touch": "winston-touch.service", "whatsapp": "winston-whatsapp.service"}


class UpdateProblem(RuntimeError):
    pass


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Updater:
    def __init__(self, stage=HERE, root="/", systemctl="systemctl", health="http://127.0.0.1:8787/healthz",
                 patience=20.0, say=print):
        self.stage, self.root, self.say = Path(stage), Path(root), say
        self.systemctl, self.health, self.patience = systemctl, health, patience
        self.tools = self.root / "usr/local/lib/winston"
        self.app = self.root / "opt/winston/whatsapp"
        self.env = self.root / "etc/winston/whatsapp.env"
        self.jobs = self.root / "var/lib/winston/jobs"
        self.backups = self.root / "var/backups/winston"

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
            for source, (name, add) in TOOLS.items():
                target = self.tools / name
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
                    test = subprocess.run([sys.executable, "-c", "import winston_whatsapp, whatsapp_dialogue; "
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
        if not changes and env_text is None:
            self.say("The Pi already has this version.")
            return
        self.rehearse(changes)
        running = {part: self.active(unit) for part, unit in UNITS.items()}
        backup = self.backups / time.strftime("%Y%m%d-%H%M%S")
        backup.mkdir(parents=True, mode=0o700)
        record = {"version": manifest["version"], "tools": [], "current": "", "env": False, "running": running}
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
        (backup / "record.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
        self.say(f"Backed up to {backup}")
        try:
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
        self._refresh_gate()
        self.say(f"Done. The Pi is on version {manifest['version'][:12]}.")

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
            print(f"Version {manifest['version'][:12]}")
            for kind, what, where in changes:
                print(f"  would update {where}" if kind == "tool" else f"  would update WhatsApp: {', '.join(what)}")
            print("\n".join(["  nothing to update"] * (not changes) + ["  note: " + n for n in notes]))
            return 0
        if os.geteuid():
            raise UpdateProblem("This needs sudo.")
        import fcntl
        lock = open("/run/winston-update.lock", "w")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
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
