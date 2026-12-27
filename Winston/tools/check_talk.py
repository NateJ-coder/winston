"""Why Winston does or doesn't answer at the desk. Started by "Check Winston Pi.cmd".

It only looks: one fixed command, as the ordinary account, without the Pi's password. Nathan types his key's passphrase, and the
key is locked again as soon as the answer is in. The answer is also saved, so it can be read back later. It holds no spoken words.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import finish_pi
import update_pi

SAVED = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Winston" / "Deploy" / "last-pi-check.txt"
LOOK = r"""
export XDG_RUNTIME_DIR=/run/user/$(id -u)
echo "== services"; for s in winston-whatsapp winston-talk winston-brain winston-touch; do echo "$s: $(systemctl is-active $s)"; done
echo "== talking"; date +%s; cat /var/lib/winston/jobs/talk/state.json; echo
echo "== talk log"; journalctl -u winston-talk -n 25 --no-pager -o short-iso 2>&1
echo "== model log"; journalctl -u winston-brain -n 8 --no-pager -o short-iso 2>&1
echo "== speaker"; wpctl status 2>&1 | sed -n "/^Audio/,/^Video/p"; timeout 5 bluetoothctl devices Connected 2>&1
echo "== microphones"; arecord -l 2>&1
echo "== load"; uptime; free -m | head -2; vcgencmd measure_temp 2>&1; vcgencmd get_throttled 2>&1
"""


def main() -> int:
    env = finish_pi.unlock()
    try:
        host = update_pi.find_pi()
        if not host:
            print("I can't reach Winston's Pi. Is it switched on?")
            return 1
        done = subprocess.run([env.get("WINSTON_SSH", "ssh"), "-o", f"HostName={host}", "-o", "ConnectTimeout=10", update_pi.ALIAS, LOOK],
                              env=os.environ | env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    finally:
        finish_pi.lock(env)
    text = done.stdout.decode("utf-8", "replace")
    SAVED.parent.mkdir(parents=True, exist_ok=True)
    SAVED.write_text(text, encoding="utf-8")
    sys.stdout.buffer.write(text.encode("utf-8", "replace"))
    print("\nThat's all. Claude can read this now, and the key is locked again.")
    return done.returncode


if __name__ == "__main__":
    raise SystemExit(main())
