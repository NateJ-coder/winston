#!/usr/bin/env python3
"""Restricted Winston job interface for the Pi (reference implementation).

Installed as the forced command for the Windows device key, e.g. in the
worker account's ~/.ssh/authorized_keys:

  restrict,command="/usr/local/lib/winston/winston-job-gate --device <device-id>" ssh-ed25519 AAAA... winston-device-<id>

`restrict` disables port/agent/X11 forwarding and PTYs. Whatever command the
client asks for is ignored; this program only speaks newline-delimited JSON:

  {"op":"hello"} {"op":"poll","wait":20} {"op":"progress",...} {"op":"result",...}

Jobs live as JSON files under the state directory (on the Pi system disk):
  queue/<job-id>.json   {"id","kind","params","device","state":"queued|leased|done","lease_until",
                         "progress": last {"status","text","at"} reported by the device}
  results/<job-id>.json last result reported by the device
  checkins/<device>.json last time the device was seen

New jobs are published by the operator tool (winston_jobs.py), never by this
gate. A device can only lease, report progress on, and report results for its
own jobs (or jobs with no device set).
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
        for attempt in range(20):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:  # Windows test hosts only: target briefly open by a reader. Never on Linux.
                if attempt == 19:
                    raise
                time.sleep(0.05)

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

    def _own_job(self, msg: dict):
        """Queue file and job for an ID reported by this device, or (None, None)."""
        jid = str(msg.get("id", ""))
        if not jid or "/" in jid or "\\" in jid or jid.startswith("."):
            return None, None
        f = self.dir / "queue" / f"{jid}.json"
        if not f.exists():
            return None, None
        j = json.loads(f.read_text())
        if j.get("device") not in (None, self.device):
            return None, None
        return f, j

    def handle(self, msg: dict) -> dict:
        op = msg.get("op")
        self._checkin()
        if op == "hello":
            # Jobs leased to this device in an earlier session are offered again.
            for f in (self.dir / "queue").glob("*.json"):
                j = json.loads(f.read_text())
                if j["state"] == "leased" and j.get("device") in (None, self.device):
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
            # Recorded so the operator can see the current step or a question the worker is waiting on
            # (needs_input / waiting_folder). Never changes the job state.
            f, j = self._own_job(msg)
            if f and j["state"] != "done":
                j["progress"] = {"status": str(msg.get("status", ""))[:40], "text": str(msg.get("text", ""))[:500],
                                 "at": time.time()}
                self._write(f, j)
            return {"ok": True}
        if op == "result":
            f, j = self._own_job(msg)
            if not f:
                return {"ok": False, "error": "unknown job"}
            jid = j["id"]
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
