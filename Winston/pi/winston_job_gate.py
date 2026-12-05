#!/usr/bin/env python3
"""Restricted Winston job interface for the Pi (reference implementation).

Installed as the forced command for the Windows device key, e.g. in the
worker account's ~/.ssh/authorized_keys:

  restrict,command="/usr/local/lib/winston/winston-job-gate --device <device-id>" ssh-ed25519 AAAA... winston-device-<id>

`restrict` disables port/agent/X11 forwarding and PTYs. Whatever command the
client asks for is ignored; this program only speaks newline-delimited JSON:

  {"op":"hello"} {"op":"poll","wait":20} {"op":"progress",...} {"op":"result",...}

Jobs live as JSON files under the state directory (on the Pi system disk):
  queue/<job-id>.json   {"id","kind","params","state":"queued|leased|done","lease_until"}
  results/<job-id>.json last result reported by the device
  checkins/<device>.json last time the device was seen
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

LEASE_SECONDS = 300


class Gate:
    def __init__(self, state_dir: Path, device: str):
        self.dir = Path(state_dir)
        self.device = device
        for d in ("queue", "results", "checkins"):
            (self.dir / d).mkdir(parents=True, exist_ok=True)

    def _write(self, path: Path, data):
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1))
        os.replace(tmp, path)

    def _checkin(self):
        self._write(self.dir / "checkins" / f"{self.device}.json", {"device": self.device, "seen": time.time()})

    def _next_job(self):
        now = time.time()
        for f in sorted((self.dir / "queue").glob("*.json")):
            j = json.loads(f.read_text())
            if j.get("device") not in (None, self.device):
                continue
            if j["state"] == "queued" or (j["state"] == "leased" and j.get("lease_until", 0) < now):
                j["state"] = "leased"
                j["lease_until"] = now + LEASE_SECONDS
                j["deliveries"] = j.get("deliveries", 0) + 1
                self._write(f, j)
                return {"id": j["id"], "kind": j["kind"], "params": j["params"]}
        return None

    def handle(self, msg: dict) -> dict:
        op = msg.get("op")
        self._checkin()
        if op == "hello":
            # Jobs leased to this device in an earlier session are offered again.
            for f in (self.dir / "queue").glob("*.json"):
                j = json.loads(f.read_text())
                if j["state"] == "leased":
                    j["state"] = "queued"
                    self._write(f, j)
            return {"ok": True, "server": "winston-pi"}
        if op == "poll":
            wait = max(0, min(25, float(msg.get("wait", 20))))
            end = time.time() + wait
            while True:
                job = self._next_job()
                if job or time.time() >= end:
                    return {"ok": True, "job": job}
                time.sleep(0.5)
        if op == "progress":
            return {"ok": True}
        if op == "result":
            jid = str(msg.get("id", ""))
            f = self.dir / "queue" / f"{jid}.json"
            if not jid or "/" in jid or not f.exists():
                return {"ok": False, "error": "unknown job"}
            j = json.loads(f.read_text())
            res = self.dir / "results" / f"{jid}.json"
            dup = res.exists()
            j["state"] = "done"
            if dup:  # keep the first recorded result; count the duplicate report
                j["duplicate_reports"] = j.get("duplicate_reports", 0) + 1
            else:
                j["status"] = msg.get("status")
                self._write(res, msg)
            self._write(f, j)
            return {"ok": True, "duplicate": dup}
        return {"ok": False, "error": "unsupported operation"}

    def serve(self, rfile, wfile):
        for line in rfile:
            if isinstance(line, bytes):
                line = line.decode("utf-8", "replace")
            line = line.strip()
            if not line:
                continue
            msg = None
            try:
                msg = json.loads(line)
                reply = self.handle(msg)
            except Exception as e:  # malformed input never crashes the gate
                reply = {"ok": False, "error": f"bad request: {type(e).__name__}"}
            reply["rid"] = msg.get("rid") if isinstance(msg, dict) else None
            out = json.dumps(reply) + "\n"
            try:
                wfile.write(out)
            except TypeError:
                wfile.write(out.encode())
            wfile.flush()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", required=True)
    ap.add_argument("--state-dir", default=os.environ.get("WINSTON_STATE_DIR", "/var/lib/winston/jobs"))
    a = ap.parse_args()
    Gate(Path(a.state_dir), a.device).serve(sys.stdin, sys.stdout)


if __name__ == "__main__":
    main()
