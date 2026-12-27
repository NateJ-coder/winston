"""Puts a new ElevenLabs key on Winston's Pi, in place of the one there. Nathan starts this from the laptop with "New ElevenLabs key.cmd".

The key is typed here, hidden, and goes nowhere but ElevenLabs. It is tried first; one that doesn't work changes nothing.
"""
from __future__ import annotations

import getpass
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import warnings
from pathlib import Path

NAME = "ELEVENLABS_API_KEY"
PLACE = Path("/etc/winston/credentials.encrypted") / NAME
API = "https://api.elevenlabs.io/v1"
QUIET = bytes(3200)                       # a tenth of a second of nothing, to see whether the key may listen


class Problem(RuntimeError):
    pass


def tidy(typed: str) -> str:
    """Without the marks some windows put around what is pasted."""
    key = re.sub(r"\x1b\[20[01]~", "", typed).strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,200}", key):
        raise Problem("That doesn't look like a whole key. Copy it again on the ElevenLabs website. Nothing was changed.")
    return key


def asks(key, path, body=None, kind="application/json", opener=urllib.request.urlopen):
    """(worked, ElevenLabs' own word for what is wrong)."""
    request = urllib.request.Request(f"{API}/{path}", data=body, headers={"xi-api-key": key, "Accept": "application/json", **({"Content-Type": kind} if body else {})})
    try:
        with opener(request, timeout=20) as reply:
            reply.read()
        return True, ""
    except urllib.error.HTTPError as error:
        try:
            detail = json.loads(error.read())["detail"]
            return False, str(detail.get("code") or detail.get("status") or error.code) if isinstance(detail, dict) else str(error.code)
        except (ValueError, KeyError, TypeError):
            return False, str(error.code)
    except OSError as error:
        raise Problem(f"ElevenLabs can't be reached from the Pi ({type(error).__name__}). Nothing was changed.") from None


def try_out(key, opener=urllib.request.urlopen) -> list:
    """What this key may not do yet. Problem when it is no use at all."""
    for path, what in (("models", "Models"), ("voices", "Voices")):
        good, why = asks(key, path, opener=opener)
        if not good:
            if "permission" in why:
                raise Problem(f"The key works, but it may not read {what}. Switch that on for it on the ElevenLabs website, then run this again. Nothing was changed.")
            raise Problem(f"ElevenLabs doesn't accept that key ({why}). Nothing was changed.")
    mark = "winston-key-check"
    body = b"".join(f'--{mark}\r\nContent-Disposition: form-data; name="{n}"\r\n\r\n{v}\r\n'.encode() for n, v in (("model_id", "scribe_v2"), ("file_format", "pcm_s16le_16")))
    body += f'--{mark}\r\nContent-Disposition: form-data; name="file"; filename="q.pcm"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode() + QUIET + f"\r\n--{mark}--\r\n".encode()
    good, why = asks(key, "speech-to-text", body, f"multipart/form-data; boundary={mark}", opener)
    return ["Speech to Text"] if not good and ("permission" in why or why in ("401", "403")) else []


def keep(key, place=PLACE, run=subprocess.run):
    with tempfile.TemporaryDirectory(dir=place.parent) as staging:
        fresh = Path(staging) / NAME
        run(["systemd-creds", "encrypt", "--with-key=host", f"--name={NAME}", "-", str(fresh)], input=key.encode(), check=True, stderr=subprocess.DEVNULL)
        run(["systemd-creds", "decrypt", f"--name={NAME}", str(fresh), "-"], stdout=subprocess.DEVNULL, check=True)
        fresh.chmod(0o600)
        os.replace(fresh, place)


def present(place=PLACE, run=subprocess.run, opener=urllib.request.urlopen) -> str:
    """Which key is there now, by its last four characters as the ElevenLabs website shows them, and what ElevenLabs says to it."""
    if not place.is_file():
        return "There is no ElevenLabs key on the Pi."
    raw = run(["systemd-creds", "decrypt", f"--name={NAME}", str(place), "-"], capture_output=True, check=True).stdout.decode("utf-8", "replace")
    key = raw.strip()
    said = [f"The key on the Pi ends in {key[-4:] if re.fullmatch(r'[A-Za-z0-9_-]{4,}', key) else '(odd characters)'}, and is {len(key)} characters long."]
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,200}", key):
        return said[0] + " It wasn't pasted whole, or picked up odd characters."
    for path in ("models", "voices"):
        good, why = asks(key, path, opener=opener)
        said.append(f"  {path}: " + ("it may read them" if good else f"ElevenLabs says {why}"))
    return "\n".join(said)


def main() -> int:
    if os.geteuid() or not sys.stdin.isatty():
        print("Start this with New ElevenLabs key.cmd on the laptop.")
        return 1
    os.umask(0o077)
    warnings.simplefilter("error", getpass.GetPassWarning)
    try:
        print(present())
        typed = getpass.getpass("To replace it, paste the new key (nothing shows) and press Enter. To leave it, just press Enter: ")
        if not typed.strip():
            print("Nothing was changed.")
            return 0
        key = tidy(typed)
        lacks = try_out(key)
        keep(key)
        del key
        subprocess.run(["systemctl", "restart", "winston-talk"], check=False)
        print("The new key works, and Winston is using it.")
        if lacks:
            print("It may not listen yet. For test 8, switch on Speech to Text for this key on the ElevenLabs website.")
        return 0
    except (Problem, getpass.GetPassWarning, subprocess.CalledProcessError, OSError) as problem:
        print(problem if isinstance(problem, Problem) else f"That didn't work ({type(problem).__name__}). The old key is still there.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
