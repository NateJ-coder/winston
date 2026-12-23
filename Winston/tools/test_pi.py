"""Try the Pi's microphones, touch sensor and camera from this laptop. Usually started with "Test Winston Pi.cmd".

    python Winston/tools/test_pi.py [--wait] [--silent] [mics] [touch] [camera]

It waits for the Pi, asks once for the key's passphrase, and speaks each step so hands can stay on the bench.
pi/hardware_check.py does the work on the Pi. The results, a photo and a short recording stay on this laptop, in
%LOCALAPPDATA%\\Temp\\winston-pi-check, and the next run replaces them.
"""
from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from update_pi import ALIAS, ROOT, find_pi  # noqa: E402

OUT = Path(os.environ.get("LOCALAPPDATA", ".")) / "Temp" / "winston-pi-check"
FILES = {"voice.wav", "photo.jpg"}          # nothing else may come back
SPEAK = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
         "while ($null -ne ($l = [Console]::In.ReadLine())) { $s.Speak($l) }")


class Speaker:
    def __init__(self, silent=False):
        self.process = None if silent else subprocess.Popen(
            ["powershell", "-NoProfile", "-Command", SPEAK], stdin=subprocess.PIPE, text=True, creationflags=0x08000000)

    def say(self, text):
        if self.process and self.process.poll() is None:
            try:
                self.process.stdin.write(text + "\n")
                self.process.stdin.flush()
            except OSError:
                pass

    def close(self):
        if self.process:
            try:
                self.process.stdin.close()
                self.process.wait(15)
            except (OSError, subprocess.TimeoutExpired):
                self.process.kill()


def follow(lines, speaker, log) -> bool:
    """Show what the Pi reports, speak its SAY lines and keep its files. True when it got to the end."""
    finished = False
    for line in lines:
        line = line.rstrip("\r\n")
        if line.startswith("FILE "):
            _, name, data = line.split(" ", 2)
            if name in FILES:
                (OUT / name).write_bytes(base64.b64decode(data))
                line = f"     kept {name}"
            else:
                continue
        elif line.startswith("SAY "):
            speaker.say(line[4:])
            line = "  >> " + line[4:]
        finished = finished or line.startswith("RESULT ")
        print(line, flush=True)
        log.write(line + "\n")
        log.flush()
    return finished


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else argv
    parts = [p for p in args if p in ("mics", "touch", "camera")]
    host = find_pi()
    if not host and "--wait" in args:
        print("Waiting for Winston's Pi to come on. Leave this window open.\n"
              "Keep your hands off the touch sensor while it starts, because it sets itself then.", flush=True)
        while not host:
            time.sleep(3)
            host = find_pi()
        time.sleep(12)                      # let the sound card, the camera and his services finish starting
    if not host:
        print("I can't reach Winston's Pi. Is it switched on?", file=sys.stderr)
        return 1
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True, exist_ok=True)
    speaker = Speaker("--silent" in args)
    speaker.say("The Pi is on. Please type your passphrase.")
    print(f"Found the Pi at {host}. Type the passphrase when it asks (nothing shows while you type).", flush=True)
    script = (ROOT / "pi" / "hardware_check.py").read_bytes().replace(b"\r\n", b"\n")
    pi = subprocess.Popen(["ssh", "-T", "-o", f"HostName={host}", "-o", "ConnectTimeout=10", ALIAS, " ".join(["python3 -u -", *parts])],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        pi.stdin.write(script)
        pi.stdin.close()
    except OSError:
        pass                                # refused before it could start; the exit code below says so
    with open(OUT / "result.txt", "w", encoding="utf-8") as log:
        finished = follow((line.decode("utf-8", "replace") for line in pi.stdout), speaker, log)
        code = pi.wait()
        if not finished:
            print(f"The test didn't finish (ssh said {code}). Run it again; nothing was changed on the Pi.")
            log.write(f"DID NOT FINISH {code}\n")
    speaker.close()
    return 0 if finished else 1


if __name__ == "__main__":
    raise SystemExit(main())
