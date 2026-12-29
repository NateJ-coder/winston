"""Send the Pi the version of Winston on the main branch, from this laptop. Usually started with "Update Winston Pi.cmd".

    python Winston/tools/update_pi.py [--wait] [--check | --rollback]

It finds the Pi over Tailscale first, then the home network, and connects with the saved `winston-admin`
SSH settings, so it only ever talks to the Pi whose key is already known. The files are copied to a holding
folder; installing them asks for the Pi's password. pi/update_winston.py does the rest on the Pi.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import re
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ALIAS = "winston-admin"
TAILSCALE_NAME = "winston-whatsapp"
LAN = ("winston.local", "192.168.3.234")
SEARCH_ROOT = "local-disk-c"      # the index his PC really has; see the 8 December WhatsApp checkpoint
FILES = {name: f"pi/{name}" for name in (
    "update_winston.py", "winston_job_gate.py", "winston_jobs.py", "winston_touch.py", "winston_whatsapp.py",
    "whatsapp_dialogue.py", "winston_maintenance.py", "winston_phone.py", "winston_voiceid.py", "winston_brain.py", "winston_workshop.py", "winston_fallback.py")} | {
    "capabilityguide.py": "Winston/winston/capabilityguide.py", "coverage.json": "Winston/winston/ui/Practice/coverage.json",
    "mailwords.py": "Winston/winston/mailwords.py", "lookup_web.py": "Winston/winston/lookup_web.py", "passkey.py": "Winston/winston/passkey.py", "asks.py": "Winston/winston/asks.py", "permissions.py": "Winston/winston/permissions.py"} | {
    name: f"pi/phone/{name}" for name in ("phone.html", "phone.css", "phone.js", "phone.webmanifest", "phone-192.png", "phone-512.png")}
# Welcome's face step: the verifier proven on the Pi's webcam on 7 December, and the program that shows the preview and takes the poses.
# What fetches a signed update when his PC asks for one.
FILES |= {name: f"pi/{name}" for name in ("winston_update.py", "winston-update.service", "winston-update.path", "winston-update.timer")} | {
    "release.py": "Winston/winston/release.py", "release.json": "Winston/winston/release.json"}
FILES |= {"face_verify.py": "pi/briefing_arrival/verify.py", "face_session.py": "pi/briefing_arrival/session.py",
          "requirements-face.txt": "pi/briefing_arrival/requirements-face.txt"}
# The two face models (OpenCV Zoo: YuNet, MIT; SFace, Apache 2.0), with the fingerprints recorded when they were proven.
FACE = {
    "face-yunet.onnx": ("https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
                        "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"),
    "face-sface.onnx": ("https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx",
                        "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"),
}
# What knows voices: sherpa-onnx (Apache 2.0) and WeSpeaker's model (CC BY 4.0). Fetched once to this laptop, and only these exact files.
VOICE = {
    "sherpa_onnx.whl": ("sherpa-onnx==2.0.4", "e6d37cbc0c68f944e22dd920b26dcabf7a83c395ed05d99165c06ab8c1fc83e8"),
    "sherpa_onnx_core.whl": ("sherpa-onnx-core==2.0.4", "a3660eb06de68740740877fc9362ef871f2ea37f9bc4b9daf1b6309f5ede54a0"),
    "voice-model.onnx": ("https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/wespeaker_en_voxceleb_resnet34_LM.onnx",
                         "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b"),
}
# Piper, the stand-in voice: one British woman's voice for piper-tts (rhasspy/piper-voices, "cori", medium quality, 22 kHz, about 63 MB).
# No fingerprint was recorded for it when this was written, so the first copy fetched is remembered beside it and any later copy must match.
PIPER = {"piper-voice.onnx": "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/cori/medium/en_GB-cori-medium.onnx",
         "piper-voice.onnx.json": "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/cori/medium/en_GB-cori-medium.onnx.json"}
KEPT = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Winston" / "Deploy" / "voiceid"


def git(*args) -> bytes:
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True).stdout


def voice_files(kept=KEPT) -> dict:
    """The voice parts, checked against the fingerprints above every time. Nothing when they can't be fetched: the rest still goes."""
    kept.mkdir(parents=True, exist_ok=True)
    out = {}
    try:
        for name, (source, digest) in VOICE.items():
            path = kept / name
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                print(f"Fetching {name}. This happens once.", flush=True)
                if source.startswith("https://"):
                    data = urllib.request.urlopen(source, timeout=120).read()
                else:
                    with tempfile.TemporaryDirectory() as folder:
                        subprocess.run([sys.executable, "-m", "pip", "download", "-q", "--no-deps", "--only-binary=:all:", "--python-version", "313",
                                        "--platform", "manylinux2014_aarch64", "--platform", "manylinux_2_17_aarch64", "-d", folder, source], check=True)
                        data = next(Path(folder).glob("*.whl")).read_bytes()
                if hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError(f"{name} isn't the file it should be")
                path.write_bytes(data)
            out[name] = path.read_bytes()
    except (OSError, ValueError, StopIteration, subprocess.SubprocessError) as exc:
        print(f"Note: Winston can't learn voices yet, because a part couldn't be fetched ({exc}).", file=sys.stderr)
        return {}
    return out


def face_files(kept=None) -> dict:
    """The two face models, checked against their fingerprints every time. Nothing when they can't be fetched: the Pi then
    uses the copies from its own 7 December trial, if they are still there and still the same."""
    kept = kept or KEPT.with_name("face")
    kept.mkdir(parents=True, exist_ok=True)
    out = {}
    try:
        for name, (source, digest) in FACE.items():
            path = kept / name
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                print(f"Fetching {name}. This happens once.", flush=True)
                data = urllib.request.urlopen(source, timeout=180).read()
                if hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError(f"{name} isn't the file it should be")
                path.write_bytes(data)
            out[name] = path.read_bytes()
    except (OSError, ValueError) as exc:
        print(f"Note: the face models couldn't be fetched ({exc}), so the Pi will look for its own copies.", file=sys.stderr)
        return {}
    return out


def piper_files(kept=None, fetch=None) -> dict:
    """Piper's voice, fetched once to this laptop. Nothing when it can't be fetched: Winston's own voice doesn't need it."""
    kept = kept or KEPT.with_name("piper")
    fetch = fetch or (lambda source: urllib.request.urlopen(source, timeout=300).read())
    kept.mkdir(parents=True, exist_ok=True)
    out = {}
    try:
        for name, source in PIPER.items():
            path, mark = kept / name, kept / (name + ".sha256")
            if not path.is_file() or not mark.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != mark.read_text(encoding="utf-8").strip():
                print(f"Fetching {name}. This happens once.", flush=True)
                data = fetch(source)
                if name.endswith(".json"):
                    if int(json.loads(data)["audio"]["sample_rate"]) != 22050:
                        raise ValueError("Piper's voice isn't the kind Winston's speaker line plays")
                elif len(data) < 20_000_000 or data[:4] == b"<htm":
                    raise ValueError(f"{name} isn't a voice file")
                if mark.is_file() and hashlib.sha256(data).hexdigest() != mark.read_text(encoding="utf-8").strip():
                    raise ValueError(f"{name} has changed since it was first fetched")
                path.write_bytes(data)
                mark.write_text(hashlib.sha256(data).hexdigest(), encoding="utf-8")
            out[name] = path.read_bytes()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Note: Piper, the stand-in voice, couldn't be fetched ({exc}). Winston's own voice is not affected.", file=sys.stderr)
        return {}
    return out


def number(version) -> int:
    """When it was committed, in seconds. A later build has a higher one, which is how "newer" is decided."""
    return int(git("show", "-s", "--format=%ct", version).decode().strip())


def bundle(ref=None, extra=None) -> tuple[str, bytes]:
    """The committed files, never half-finished edits, with a fingerprint of each. The main branch, unless WINSTON_PI_REF
    names another one: that is how a build that isn't merged yet is tried on the Pi."""
    version = git("rev-parse", ref or os.environ.get("WINSTON_PI_REF") or "main").decode().strip()
    files = {name: data if name.endswith(".png") else data.replace(b"\r\n", b"\n") for name, path in FILES.items() for data in [git("show", f"{version}:{path}")]}
    files |= extra or {}
    files["manifest.json"] = json.dumps({"version": version, "number": number(version), "files": {
        n: hashlib.sha256(d).hexdigest() for n, d in files.items()}}, indent=1).encode()
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(data), 0o644, int(time.time())
            tar.addfile(info, io.BytesIO(data))
    return version, out.getvalue()


def tailscale_status() -> dict:
    """Tailscale isn't always on the PATH, so its usual place is tried too."""
    exe = shutil.which("tailscale") or os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Tailscale", "tailscale.exe")
    try:
        return json.loads(subprocess.run([exe, "status", "--json"], capture_output=True, timeout=10).stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def tailscale_address(status: dict, name: str = TAILSCALE_NAME) -> str:
    for peer in (status.get("Peer") or {}).values():
        if name in (peer.get("HostName", "").casefold(), peer.get("DNSName", "").split(".")[0].casefold()) and peer.get("Online"):
            return next((ip for ip in peer.get("TailscaleIPs") or [] if "." in ip), "")
    return ""


def answers(host) -> bool:
    try:
        with socket.create_connection((host, 22), timeout=4):
            return True
    except OSError:
        return False


def find_pi() -> str:
    address = tailscale_address(tailscale_status())
    return next((host for host in (address, *LAN) if host and answers(host)), "")


def ssh(host, command, data=None, terminal=False) -> int:
    args = [os.environ.get("WINSTON_SSH", "ssh"), "-o", f"HostName={host}", "-o", "ConnectTimeout=10", *(["-t"] if terminal else []), ALIAS, command]
    return subprocess.run(args, input=data).returncode


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--wait", action="store_true", help="wait for the Pi to come on")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="show what would change, change nothing")
    mode.add_argument("--rollback", action="store_true", help="put the Pi's previous version back")
    args = parser.parse_args(argv)
    host = find_pi()
    if not host and args.wait:
        print("Waiting for Winston's Pi to come on. Leave this window open, or close it to give up.", flush=True)
        while not host:
            time.sleep(10)
            host = find_pi()
        time.sleep(15)      # let his services finish starting
    if not host:
        print("I can't reach Winston's Pi. Is it switched on?", file=sys.stderr)
        return 1
    version, data = bundle(extra=voice_files() | face_files() | piper_files())
    folder = f"winston-updates/{re.sub('[^0-9a-f]', '', version)[:12]}"
    print(f"Found the Pi at {host}. Sending version {version[:12]}…", flush=True)
    if ssh(host, f"umask 077 && mkdir -p ~/{folder} && tar xzf - -C ~/{folder}", data):
        print("The files didn't arrive. Nothing was changed on the Pi.", file=sys.stderr)
        return 1
    if ssh(host, f"python3 ~/{folder}/update_winston.py --check") or args.check:
        return 0 if args.check else 1
    step = "--rollback" if args.rollback else f"--apply --search-root {SEARCH_ROOT}"
    print("\nThe Pi now asks for its password (nothing shows while you type).", flush=True)
    return ssh(host, f"sudo python3 ~/{folder}/update_winston.py {step}", terminal=True)


if __name__ == "__main__":
    raise SystemExit(main())
