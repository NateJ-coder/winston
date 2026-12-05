"""Durable job store (SQLite in the user's profile).

The job ID assigned by the Pi is the primary key. A job that is already
completed is never executed again; its stored result is re-reported instead.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time

from . import paths

TERMINAL = {"completed", "partial", "failed", "rejected"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    params TEXT NOT NULL,
    status TEXT NOT NULL,
    step TEXT,
    message TEXT,
    result TEXT,
    reported INTEGER NOT NULL DEFAULT 0,
    deliveries INTEGER NOT NULL DEFAULT 1,
    source TEXT NOT NULL,
    created REAL NOT NULL,
    updated REAL NOT NULL
);
"""


class Store:
    def __init__(self, path=None):
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path or paths.state_db()), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        self._db.commit()

    def receive(self, job_id: str, kind: str, params: dict, source: str) -> tuple[dict, bool]:
        """Record a delivered job. Returns (job, is_new). Redelivery never resets state."""
        with self._lock:
            row = self._db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            now = time.time()
            if row:
                self._db.execute("UPDATE jobs SET deliveries=deliveries+1, updated=? WHERE id=?", (now, job_id))
                self._db.commit()
                return self.get(job_id), False
            self._db.execute(
                "INSERT INTO jobs (id,kind,params,status,step,message,result,reported,source,created,updated)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (job_id, kind, json.dumps(params), "received", None, "Received", None, 0, source, now, now),
            )
            self._db.commit()
            return self.get(job_id), True

    def update(self, job_id: str, **fields):
        if "result" in fields and not isinstance(fields["result"], (str, type(None))):
            fields["result"] = json.dumps(fields["result"])
        fields["updated"] = time.time()
        cols = ", ".join(f"{k}=?" for k in fields)
        with self._lock:
            self._db.execute(f"UPDATE jobs SET {cols} WHERE id=?", (*fields.values(), job_id))
            self._db.commit()

    def get(self, job_id: str):
        with self._lock:
            row = self._db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return _row(row) if row else None

    def list(self, limit=20, source=None):
        q = "SELECT * FROM jobs"
        args = []
        if source:
            q += " WHERE source=?"
            args.append(source)
        q += " ORDER BY created DESC LIMIT ?"
        args.append(limit)
        with self._lock:
            return [_row(r) for r in self._db.execute(q, args).fetchall()]

    def unfinished(self, source):
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM jobs WHERE source=? AND status NOT IN ('completed','partial','failed','rejected')"
                " ORDER BY created", (source,)).fetchall()
        return [_row(r) for r in rows]

    def unreported(self, source):
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM jobs WHERE source=? AND reported=0 AND status IN ('completed','partial','failed','rejected')",
                (source,)).fetchall()
        return [_row(r) for r in rows]

    def delete_source(self, source):
        with self._lock:
            self._db.execute("DELETE FROM jobs WHERE source=?", (source,))
            self._db.commit()


def _row(r):
    d = dict(r)
    d["params"] = json.loads(d["params"]) if d["params"] else {}
    d["result"] = json.loads(d["result"]) if d["result"] else None
    return d
