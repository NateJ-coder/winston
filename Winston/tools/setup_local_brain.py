"""Send the local-model installer to Winston's Pi and run it there. Usually started with "Set up Winston local models.cmd".

    python Winston/tools/setup_local_brain.py [--check | --remove] [--model 0.8b|2b] [--ears base.en|small.en]

The Pi downloads the models itself. The Pi's password is typed by Nathan, in this window.
"""
from __future__ import annotations

import argparse
import io
import sys
import tarfile
from pathlib import Path

import update_pi

PI = Path(__file__).resolve().parents[2] / "pi"
FILES = ("install_brain.py", "winston-brain.service", "ears-names.json", "winston_brain.py", "winston_ears.py", "winston_voiceid.py", "brain_trial.py")


def bundle() -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name in FILES:
            data = (PI / name).read_bytes().replace(b"\r\n", b"\n")
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o644
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--remove", action="store_true")
    parser.add_argument("--model", choices=("0.8b", "2b"))
    parser.add_argument("--ears", choices=("base.en", "small.en"), default="base.en")
    args = parser.parse_args(argv)
    host = update_pi.find_pi()
    if not host:
        print("I can't reach Winston's Pi. Is it switched on?", file=sys.stderr)
        return 1
    folder, extra = "winston-updates/local-brain", f"--ears {args.ears}" + (f" --model {args.model}" if args.model else "")
    print(f"Found the Pi at {host}.", flush=True)
    if update_pi.ssh(host, f"umask 077 && mkdir -p ~/{folder} && tar xzf - -C ~/{folder}", bundle()):
        print("The files didn't arrive. Nothing was changed on the Pi.", file=sys.stderr)
        return 1
    if not args.remove and (update_pi.ssh(host, f"python3 ~/{folder}/install_brain.py --check {extra}") or args.check):
        return 0 if args.check else 1
    print("\nThe Pi now asks for its password (nothing shows while you type).", flush=True)
    return update_pi.ssh(host, f"sudo python3 ~/{folder}/install_brain.py {'--remove' if args.remove else '--apply'} {extra}", terminal=True)


if __name__ == "__main__":
    raise SystemExit(main())
