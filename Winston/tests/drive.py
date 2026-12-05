"""Tiny client for the running worker's local API (used by the demonstration script)."""
import json
import os
import sys
import time
import urllib.request
from pathlib import Path


def _inst():
    home = Path(os.environ.get("WINSTON_HOME") or Path(os.environ["LOCALAPPDATA"]) / "Winston" / "Companion")
    return json.loads((home / "instance.json").read_text())


def call(name, body=None):
    i = _inst()
    url = f"http://127.0.0.1:{i['port']}/api/{name}"
    if name == "status":
        req = urllib.request.Request(url, headers={"X-Winston-Token": i["token"]})
    else:
        req = urllib.request.Request(url, data=json.dumps(body or {}).encode(), method="POST",
                                     headers={"X-Winston-Token": i["token"], "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read())


def wait_for(pred, timeout=60, every=0.3):
    end = time.time() + timeout
    while time.time() < end:
        s = call("status")
        if pred(s):
            return s
        time.sleep(every)
    raise TimeoutError("condition not met")


if __name__ == "__main__":
    print(json.dumps(call(sys.argv[1], json.loads(sys.argv[2]) if len(sys.argv) > 2 else None), indent=1)[:3000])
