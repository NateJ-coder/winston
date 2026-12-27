"""Give Winston's Pi a new ElevenLabs key. Started by "New ElevenLabs key.cmd". Nathan types everything secret himself, in this window."""
from __future__ import annotations

import os

import finish_pi
import update_pi
from setup_talk import PI


def main() -> int:
    env = finish_pi.unlock()
    os.environ.update(env)
    try:
        host = update_pi.find_pi()
        if not host:
            print("I can't reach Winston's Pi. Is it switched on?")
            return 1
        code = (PI / "replace_voice_key.py").read_bytes().replace(b"\r\n", b"\n")
        if update_pi.ssh(host, "umask 077 && mkdir -p ~/winston-updates && cat > ~/winston-updates/replace_voice_key.py", code):
            print("That didn't reach the Pi. Nothing was changed.")
            return 1
        print("\nFirst the Pi's password, then the new key. Nothing shows while you type or paste.", flush=True)
        return update_pi.ssh(host, "sudo python3 ~/winston-updates/replace_voice_key.py", terminal=True)
    finally:
        finish_pi.lock(env)


if __name__ == "__main__":
    raise SystemExit(main())
