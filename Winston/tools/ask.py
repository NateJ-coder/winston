"""Claude's way to ask Nathan's window (watch.py, "Let Claude test tonight") for a look at the Pi or at Craige's PC. It holds no key.

    python Winston/tools/ask.py pi check | errors | exercise | test 1
    python Winston/tools/ask.py pc check | look | errors | report | matrix | exercise
    python Winston/tools/ask.py all overnight          a round of all of them now and every hour, written to Winston\\Reports

The window only looks. It refuses anything that would change the Pi or the PC.
"""
from __future__ import annotations

import json
import os
import secrets
import sys
import time
from pathlib import Path

REQUESTS = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Winston" / "Requests"


def ask(where, word, args=(), folder=None, patience=1800, wait=time.sleep, clock=time.time) -> dict:
    folder = Path(folder or REQUESTS)
    try:
        open_until = json.loads((folder / "open.json").read_text(encoding="utf-8")).get("until", 0)
    except (OSError, ValueError, AttributeError):
        open_until = 0
    if open_until < clock():
        return {"ok": False, "code": 3, "decided": "closed", "text": "Nathan's window is not open. He starts it with “Let Claude test tonight”."}
    mark = secrets.token_hex(8)
    part = folder / f"{mark}.ask.part"
    part.write_text(json.dumps({"where": where, "word": word, "args": list(args), "at": clock()}), encoding="utf-8")
    part.replace(folder / f"{mark}.ask.json")
    answer, end = folder / f"{mark}.answer.json", clock() + patience
    while clock() < end:
        if answer.is_file():
            try:
                return json.loads(answer.read_text(encoding="utf-8"))
            finally:
                answer.unlink(missing_ok=True)
        wait(0.5)
    (folder / f"{mark}.ask.json").unlink(missing_ok=True)
    return {"ok": False, "code": 5, "decided": "no answer", "text": "The window did not answer. It may have been closed."}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 2:
        print(__doc__)
        return 2
    answer = ask(argv[0], argv[1], argv[2:])
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    print(f"[{answer.get('decided')}] code {answer.get('code')}")
    print(answer.get("text") or "")
    return int(answer.get("code") or 0)


if __name__ == "__main__":
    raise SystemExit(main())
