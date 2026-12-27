"""Puts Winston's local models on the Pi: Qwen for simple requests and short summaries, Whisper for turning speech into words.

Nathan starts this from the laptop with "Set up Winston local models.cmd".

    python3 install_brain.py --check           what this Pi has and which model fits; changes nothing
    sudo python3 install_brain.py --apply      download, check, install, start and measure
    sudo python3 install_brain.py --remove     stop it and take it off again

Every model file and program is one exact file, checked against the fingerprint below before it is used. The two speech packages come
from PyPI at a fixed version. Nothing here touches Winston's
other services, his keys or his jobs, and nothing in Winston uses these models until it is told to.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import platform
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
HF = "https://huggingface.co"
LLAMA = ("https://github.com/ggml-org/llama.cpp/releases/download/b13721/llama-b13721-bin-ubuntu-arm64.tar.gz",
         "9d7982929cde4d9c021c6792e5a0cee1716bb1ca6a0d4653776595e248de7e91")
QWEN = f"{HF}/unsloth/Qwen3.5-@-GGUF/resolve"
MODELS = {      # name: (address, fingerprint, megabytes on disk, megabytes of memory it may use)
    "0.8b": (f"{QWEN.replace('@', '0.8B')}/6ab461498e2023f6e3c1baea90a8f0fe38ab64d0/Qwen3.5-0.8B-Q4_K_M.gguf",
             "bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517", 508, 1400),
    "2b": (f"{QWEN.replace('@', '2B')}/f6d5376be1edb4d416d56da11e5397a961aca8ae/Qwen3.5-2B-Q4_K_M.gguf",
           "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223", 1222, 2600),
}
WHISPER = f"{HF}/Systran/faster-whisper-@/resolve"
EARS = {
    "base.en": (f"{WHISPER.replace('@', 'base.en')}/3d3d5dee26484f91867d81cb899cfcf72b96be6c", "2a166925539a16005f14ff328359f9b9adb9dc4fb631bb3b227526862e93e2ef", 146),
    "small.en": (f"{WHISPER.replace('@', 'small.en')}/d1d751a5f8271d482d14ca55d9e2deeebbae577f", "62b2a45b05ee59acb4a5341b33ee35e041395d378d418a18acfe4c9e768ee37a", 484),
}
SMALL = {      # the little files beside each speech model
    "base.en/config.json": "f3bc3821e9fc76a27bae538e11ae5b677dcdd352b4600429ce7951d398569aeb",
    "base.en/tokenizer.json": "929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df",
    "base.en/vocabulary.txt": "ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf",
    "small.en/config.json": "666a9605530ac1f61fa8177f3702b4dacec9966749e42610839fcc32661d5fae",
    "small.en/tokenizer.json": "929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df",
    "small.en/vocabulary.txt": "ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf",
}
PACKAGES = ("faster-whisper==1.2.1", "ctranslate2==4.9.5")
USER, UNIT = "winston-brain", "winston-brain.service"
HEALTH = "http://127.0.0.1:8791/health"


class Problem(RuntimeError):
    pass


def steady():
    """A dropped connection must not stop the work halfway: carry on to the end, with or without someone reading along."""
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    signal.signal(signal.SIGPIPE, signal.SIG_IGN)


def tell(text):
    try:
        print(text, flush=True)
    except OSError:
        pass


def memory() -> tuple:
    """(all, free now) in megabytes."""
    found = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
    return int(found["MemTotal"].split()[0]) // 1024, int(found["MemAvailable"].split()[0]) // 1024


def choose(total: int, free: int) -> str:
    """The biggest model that leaves Winston's own work at least a gigabyte."""
    for name in ("2b", "0.8b"):
        if free >= MODELS[name][3] + 1024 and total >= 2 * MODELS[name][3]:
            return name
    return ""


def fetch(url: str, digest: str, target: Path, say=print):
    """One file, kept only when it is exactly the one expected."""
    say(f"Downloading {url.rsplit('/', 1)[1]}")
    seen, part = hashlib.sha256(), target.with_name(target.name + ".part")
    with urllib.request.urlopen(url, timeout=60) as source, open(part, "wb") as out:
        while piece := source.read(1 << 20):
            seen.update(piece)
            out.write(piece)
    if digest and seen.hexdigest() != digest:
        part.unlink()
        raise Problem(f"{target.name} isn't the file it should be, so I didn't use it.")
    os.replace(part, target)


class Installer:
    def __init__(self, root="/", systemctl="systemctl", get=fetch, run=subprocess.run, say=tell):
        self.root, self.systemctl, self.get, self.run, self.say = Path(root), systemctl, get, run, say
        self.brain, self.ears = self.root / "opt/winston/brain", self.root / "opt/winston/ears"
        self.unit, self.names = self.root / "etc/systemd/system" / UNIT, self.root / "etc/winston/ears-names.json"

    def check(self, model="", ears="base.en"):
        total, free = memory()
        disk = shutil.disk_usage(self.root / "opt" if (self.root / "opt").is_dir() else self.root).free // 1_000_000
        model = model or choose(total, free)
        self.say(f"Memory: {total} MB, {free} MB free now. Card: {disk} MB free.")
        if platform.machine() not in ("aarch64", "arm64") and self.root == Path("/"):
            raise Problem("This isn't the Pi.")
        if not model:
            raise Problem("There isn't enough memory free for a local model. Winston carries on with Claude alone.")
        if free < MODELS[model][3] + 1024:
            raise Problem(f"The {model} model needs {MODELS[model][3] + 1024} MB free, to leave room for the rest of Winston.")
        need = 2 * (MODELS[model][2] + EARS[ears][2]) + 1000
        if disk < need:
            raise Problem(f"The card needs {need} MB free.")
        if importlib.util.find_spec("ensurepip") is None:
            raise Problem("One part of Python is missing on the Pi. Run: sudo apt install python3-venv")
        self.say(f"Qwen 3.5 {model} and Whisper {ears} fit.")
        return model

    def apply(self, model="", ears="base.en"):
        model = self.check(model, ears)
        inside = (self.brain / "current").resolve()
        for left in self.brain.iterdir() if self.brain.is_dir() else ():       # what an interrupted try left behind
            if left.is_dir() and not left.is_symlink() and left != inside:
                shutil.rmtree(left, ignore_errors=True)
        place = self.brain / time.strftime("%Y%m%d-%H%M%S")
        place.mkdir(parents=True)           # outside the try: a folder that was already there is never cleaned away
        try:
            self._fill(place, model)
            fresh = self._hearing(ears)
        except BaseException:
            shutil.rmtree(place, ignore_errors=True)
            raise
        if self.run(["id", USER], capture_output=True).returncode:
            self.run(["useradd", "--system", "--no-create-home", "--shell", "/usr/sbin/nologin", USER], check=True)
        before = (self.brain / "current").resolve() if (self.brain / "current").is_symlink() else None
        old_unit = self.unit.read_text(encoding="utf-8") if self.unit.is_file() else None
        try:
            self._point(place)
            self.unit.write_text((HERE / UNIT).read_text(encoding="utf-8").replace("@MEMORY@", f"{MODELS[model][3]}M"), encoding="utf-8")
            os.chmod(self.unit, 0o644)
            self._ctl("daemon-reload")
            self._ctl("enable", UNIT)
            self._ctl("restart", UNIT)
            self._wait()
        except BaseException as exc:
            self.say(f"The local model didn't start ({exc or type(exc).__name__}). Putting things back.")
            self.run([self.systemctl, "disable", "--now", UNIT], check=False)
            if before and old_unit:
                self._point(before)
                self.unit.write_text(old_unit, encoding="utf-8")
                self.run([self.systemctl, "daemon-reload"], check=False)
                self.run([self.systemctl, "enable", "--now", UNIT], check=False)
            else:
                (self.brain / "current").unlink(missing_ok=True)
                self.unit.unlink(missing_ok=True)
                self.run([self.systemctl, "daemon-reload"], check=False)
            shutil.rmtree(place, ignore_errors=True)
            shutil.rmtree(fresh, ignore_errors=True)
            raise Problem("Nothing was changed.") from None
        shutil.rmtree(self.ears, ignore_errors=True)
        fresh.rename(self.ears)
        if not self.names.is_file():
            self.names.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(HERE / "ears-names.json", self.names)
            os.chmod(self.names, 0o644)
        for old in self.brain.iterdir():
            if old.is_dir() and not old.is_symlink() and old not in (place, before):
                shutil.rmtree(old, ignore_errors=True)
        self.say("The local models are on the Pi.")

    def _fill(self, place, model):
        with tempfile.TemporaryDirectory(dir=place) as folder:
            packed = Path(folder) / "llama.tar.gz"
            self.get(*LLAMA, packed, self.say)
            with tarfile.open(packed) as tar:
                tar.extractall(Path(folder) / "out", filter="data")
            next((Path(folder) / "out").glob("**/llama-server")).parent.rename(place / "llama")
        self.get(*MODELS[model][:2], place / "model.gguf", self.say)
        (place / "version.json").write_text(json.dumps({"model": model, "llama": LLAMA[0].split("/")[-2]}), encoding="utf-8")

    def _hearing(self, ears):
        fresh = self.ears.with_name("ears.new")
        shutil.rmtree(fresh, ignore_errors=True)
        (fresh / "model").mkdir(parents=True)
        base, digest, _size = EARS[ears]
        for name in ("config.json", "tokenizer.json", "vocabulary.txt"):
            self.get(f"{base}/{name}", SMALL[f"{ears}/{name}"], fresh / "model" / name, self.say)
        self.get(f"{base}/model.bin", digest, fresh / "model" / "model.bin", self.say)
        self.say("Installing the speech packages")
        with tempfile.TemporaryDirectory() as folder:       # a throwaway pip of its own, so the Pi's Python stays as it is
            self.run([sys.executable, "-m", "venv", folder], check=True)
            self.run([f"{folder}/bin/python", "-m", "pip", "install", "-q", "--only-binary=:all:", "--target", str(fresh / "packages"), *PACKAGES], check=True)
        return fresh

    def _point(self, place):
        link = self.brain / "current.new"
        link.unlink(missing_ok=True)
        link.symlink_to(place)
        os.replace(link, self.brain / "current")

    def _ctl(self, *what):
        self.run([self.systemctl, *what], check=True)

    def _wait(self, seconds=90):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                with urllib.request.urlopen(HEALTH, timeout=3) as answer:
                    if json.load(answer).get("status") == "ok":
                        return
            except (OSError, ValueError):
                time.sleep(1)
        raise Problem("it doesn't answer")

    def remove(self):
        self.run([self.systemctl, "disable", "--now", UNIT], check=False)
        self.unit.unlink(missing_ok=True)
        self.run([self.systemctl, "daemon-reload"], check=False)
        for place in (self.brain, self.ears):
            shutil.rmtree(place, ignore_errors=True)
        self.say("The local models are off the Pi. The list of names stays in /etc/winston.")


def measure(say=print):
    """How it does on this Pi: heat, speed and right answers."""
    def heat():
        said = subprocess.run("vcgencmd measure_temp; vcgencmd get_throttled", shell=True, capture_output=True, text=True).stdout
        say(" ".join(said.split()))
    heat()
    subprocess.run([sys.executable, str(HERE / "brain_trial.py")], check=False, env=os.environ | {"PYTHONDONTWRITEBYTECODE": "1"})
    heat()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    for name in ("--check", "--apply", "--remove"):
        mode.add_argument(name, action="store_true")
    parser.add_argument("--model", choices=MODELS, default="")
    parser.add_argument("--ears", choices=EARS, default="base.en")
    args = parser.parse_args(argv)
    installer = Installer()
    try:
        if args.check:
            installer.check(args.model, args.ears)
            return 0
        if os.geteuid():
            raise Problem("This needs sudo.")
        if args.remove:
            installer.remove()
            return 0
        steady()
        installer.apply(args.model, args.ears)
        measure(tell)
    except (Problem, OSError, subprocess.SubprocessError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
