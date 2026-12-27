"""Send Winston's sandbox to the Pi and install it there. Started by "Set up Winston workshop.cmd".

Nathan types his key's passphrase and the Pi's password, in this window. The installer tries to break out of the sandbox, and takes it off
again if anything gets out.
"""
from __future__ import annotations

import io
import os
import sys
import tarfile

import finish_pi
import update_pi
from setup_talk import PI

FILES = ("install_workshop.py", "workshop_run.py", "winston-workshop.socket", "winston-workshop@.service")
FOLDER = "winston-updates/workshop"


def bundle() -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name in FILES:
            data = (PI / name).read_bytes().replace(b"\r\n", b"\n")
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o644
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def main(argv) -> int:
    env = finish_pi.unlock()
    os.environ.update(env)
    try:
        host = update_pi.find_pi()
        if not host:
            print("I can't reach Winston's Pi. Is it switched on?")
            return 1
        if update_pi.ssh(host, f"umask 077 && mkdir -p ~/{FOLDER} && tar xzf - -C ~/{FOLDER}", bundle()):
            print("The files didn't arrive. Nothing was changed on the Pi.")
            return 1
        print("\nThe Pi now asks for its password (nothing shows while you type).", flush=True)
        return update_pi.ssh(host, f"sudo python3 ~/{FOLDER}/install_workshop.py {'--remove' if '--remove' in argv else '--apply'}", terminal=True)
    finally:
        finish_pi.lock(env)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
