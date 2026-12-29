"""Test Winston's parts on the Pi from Nathan's laptop, and keep a record Claude can read while it runs. Started by "Test Winston Pi.cmd".

Nathan types his key's passphrase and chooses the tests. The key is locked again when he stops. The Pi's password is never needed, and
the keys for Claude and ElevenLabs stay on the Pi: the tests go through Winston's running services (pi/bench.py).
"""
from __future__ import annotations

import io
import os
import subprocess
import sys
import tarfile
import time

import finish_pi
import update_pi
from check_talk import SAVED

LOG = SAVED.with_name("last-pi-test.txt")
FILES = ("bench.py", "hardware_check.py", "brain_trial.py", "winston_brain.py", "winston_ears.py", "winston_voiceid.py", "winston_talk.py")
FOLDER = "winston-updates/bench"


def bundle() -> bytes:
    from setup_talk import PI
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name in FILES:
            data = (PI / name).read_bytes().replace(b"\r\n", b"\n")
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o644
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def follow(stream, log, screen=None) -> None:
    """Shows and saves every line as it comes."""
    screen = screen or sys.stdout.buffer
    for line in iter(stream.readline, b""):
        screen.write(line)
        screen.flush()
        log.write(line.decode("utf-8", "replace").rstrip() + "\n")
        log.flush()


def main() -> int:
    # "Let Claude test tonight" (watch.py) has already unlocked Nathan's key for its own window: use that, and leave it open.
    lent = os.environ.get("WINSTON_KEY_OPEN") == "1" and os.environ.get("SSH_AUTH_SOCK") and os.environ.get("WINSTON_SSH")
    env = {name: os.environ[name] for name in ("SSH_AUTH_SOCK", "SSH_AGENT_PID", "WINSTON_SSH") if os.environ.get(name)} if lent else finish_pi.unlock()
    try:
        host = update_pi.find_pi()
        if not host:
            print("I can't reach Winston's Pi. Is it switched on?")
            return 1
        ssh = [env.get("WINSTON_SSH", "ssh"), "-o", f"HostName={host}", "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=15", *(["-o", "BatchMode=yes"] if lent else []), update_pi.ALIAS]
        if subprocess.run([*ssh, f"umask 077 && mkdir -p ~/{FOLDER} && tar xzf - -C ~/{FOLDER}"], input=bundle(), env=os.environ | env).returncode:
            print("The tests didn't reach the Pi. Nothing was changed there.")
            return 1
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG, "w", encoding="utf-8") as log:
            log.write(time.strftime("Started %d %B %Y, %H:%M\n"))
            running = subprocess.Popen([*ssh, f"python3 -u ~/{FOLDER}/bench.py"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=os.environ | env)
            try:
                follow(running.stdout, log)
            except KeyboardInterrupt:
                running.terminate()
            log.write(time.strftime("Ended %H:%M\n"))
            return running.wait()
    finally:
        if not lent:
            finish_pi.lock(env)
            print("\nYour key is locked again.")


if __name__ == "__main__":
    raise SystemExit(main())
