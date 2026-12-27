"""Bring Winston's Pi fully up to date, asking for the key's passphrase once. Started by "Finish Winston Pi.cmd".

    python Winston/tools/finish_pi.py [talk]        "talk" leaves out the local models, for when they are already there

The Pi hangs up when a passphrase isn't typed within two minutes. So the key is unlocked first, before anything connects, and
kept unlocked in memory by the key agent that comes with Git, only for as long as this window's work takes. Neither the
passphrase nor the Pi's password passes through this program. Without Git's agent each step asks for the passphrase itself.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
GIT = [Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "usr" / "bin",
       Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Git" / "usr" / "bin"]


def unlock() -> dict:
    """What the steps need to use the unlocked key: {} when that isn't possible here."""
    tools = next((folder for folder in GIT if all((folder / f"{name}.exe").is_file() for name in ("ssh", "ssh-agent", "ssh-add"))), None)
    if tools is None:
        return {}
    said = subprocess.run([str(tools / "ssh-agent.exe"), "-s"], capture_output=True, text=True).stdout
    found = dict(re.findall(r"(SSH_AUTH_SOCK|SSH_AGENT_PID)=([^;\s]+)", said))
    if len(found) != 2:
        return {}
    env = {**found, "WINSTON_SSH": str(tools / "ssh.exe")}
    keys = re.findall(r"(?m)^identityfile (.+)$", subprocess.run(["ssh", "-G", "winston-admin"], capture_output=True, text=True).stdout)
    key = next((k for k in (Path(os.path.expanduser(k.strip().strip('"'))) for k in keys) if k.is_file()), None)
    if key is None:
        lock(env)
        return {}
    print("Type the passphrase of your key once. Take your time. Nothing shows while you type.\n", flush=True)
    if subprocess.run([str(tools / "ssh-add.exe"), "-t", "7200", str(key)], env=os.environ | env).returncode:
        lock(env)
        raise SystemExit("The key wasn't unlocked, so nothing was started.")
    return env


def lock(env):
    if env:
        subprocess.run([str(Path(env["WINSTON_SSH"]).with_name("ssh-agent.exe")), "-k"], env=os.environ | env, capture_output=True)


def main(argv) -> int:
    steps = [("the latest Winston", ["update_pi.py", "--wait"]),
             ("the local models (the Pi downloads about 1.4 GB, so this takes a while)", ["setup_local_brain.py"]),
             ("talking at the desk", ["setup_talk.py"])]
    if "talk" in argv:
        del steps[1]
    env = unlock()
    try:
        for at, (what, command) in enumerate(steps, 1):
            print(f"\nSTEP {at} of {len(steps)}: {what}\n", flush=True)
            if subprocess.run([sys.executable, str(HERE / command[0]), *command[1:]], env=os.environ | env).returncode:
                print("\nIt stopped there. The steps after it were not started. Tell Claude what the last lines say.")
                return 1
    finally:
        lock(env)
    print("\nAll done. Say \"Winston\" to him.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
