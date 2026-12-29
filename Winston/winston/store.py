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

TERMINAL = {"completed", "partial", "failed", "rejected", "cancelled"}   # cancelled: stopped by Craige at the desk
ONE_TIME_DESKTOP_ACTIONS = ("open_file", "select_screen", "watch_screen", "lookup_open")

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
CREATE TABLE IF NOT EXISTS desktop_requests (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    created REAL NOT NULL,
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS troubleshooting_sessions (
    job_id TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS approval_requests (
    id TEXT PRIMARY KEY,
    device TEXT NOT NULL,
    request_id TEXT NOT NULL,
    tool TEXT NOT NULL,
    scope_sha256 TEXT NOT NULL,
    action TEXT NOT NULL,
    status TEXT NOT NULL,
    created REAL NOT NULL,
    updated REAL NOT NULL,
    last_error TEXT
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
                if row["status"] in ("needs_input", "waiting_folder", "paused"):
                    self._db.execute(
                        "UPDATE jobs SET deliveries=deliveries+1, params=?, status='received', "
                        "updated=? WHERE id=?",
                        (json.dumps(params), now, job_id),
                    )
                else:
                    self._db.execute(
                        "UPDATE jobs SET deliveries=deliveries+1, updated=? WHERE id=?",
                        (now, job_id),
                    )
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
                "SELECT * FROM jobs WHERE source=? AND status NOT IN ('completed','partial','failed','rejected','cancelled')"
                " ORDER BY created", (source,)).fetchall()
        return [_row(r) for r in rows]

    def unreported(self, source):
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM jobs WHERE source=? AND reported=0 AND status IN ('completed','partial','failed','rejected','cancelled')",
                (source,)).fetchall()
        return [_row(r) for r in rows]

    def delete_source(self, source):
        with self._lock:
            self._db.execute("DELETE FROM jobs WHERE source=?", (source,))
            self._db.commit()

    def enqueue_desktop_request(self, request_id: str, kind: str, payload: dict) -> bool:
        """Durably enqueue one user-desktop action. True only for the first delivery."""
        now = time.time()
        with self._lock:
            cursor = self._db.execute(
                """INSERT OR IGNORE INTO desktop_requests(id,kind,payload,status,created,updated)
                   VALUES(?,?,?,?,?,?)""",
                (request_id, kind, json.dumps(payload), "pending", now, now),
            )
            self._db.commit()
            return cursor.rowcount == 1

    def next_desktop_request(self):
        with self._lock:
            row = self._db.execute(
                """SELECT * FROM desktop_requests WHERE status IN ('pending','retry')
                   ORDER BY created LIMIT 1"""
            ).fetchone()
        if not row:
            return None
        return {
            "id": row["id"],
            "kind": row["kind"],
            "payload": json.loads(row["payload"]),
            "status": row["status"],
            "attempts": row["attempts"],
        }

    def desktop_request(self, request_id: str):
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM desktop_requests WHERE id=?", (request_id,)
            ).fetchone()
        if not row:
            return None
        return {**dict(row), "payload": json.loads(row["payload"])}

    def mark_desktop_request(self, request_id: str, status: str, error: str | None = None):
        if status not in ("running", "done", "retry", "failed"):
            raise ValueError(f"Invalid desktop request status: {status}")
        with self._lock:
            self._db.execute(
                """UPDATE desktop_requests
                   SET status=?, attempts=attempts+?, last_error=?, updated=? WHERE id=?""",
                (status, 1 if status == "running" else 0, error, time.time(), request_id),
            )
            self._db.commit()

    def desktop_requests(self, limit=20):
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM desktop_requests ORDER BY created DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            {
                **dict(row),
                "payload": json.loads(row["payload"]),
            }
            for row in rows
        ]

    def recover_desktop_requests(self):
        with self._lock:
            placeholders = ",".join("?" for _ in ONE_TIME_DESKTOP_ACTIONS)
            self._db.execute(
                f"""UPDATE desktop_requests SET status='failed',
                   last_error='Winston stopped after this one-time desktop action started; it was not retried',
                   updated=? WHERE status IN ('running','retry') AND kind IN ({placeholders})""",
                (time.time(), *ONE_TIME_DESKTOP_ACTIONS),
            )
            # A tap belongs to its moment. Replaying one at start-up could open the microphone unasked.
            self._db.execute(
                """UPDATE desktop_requests SET status='failed',
                   last_error='Winston was not running when this tap was due; it was not replayed', updated=?
                   WHERE status IN ('pending','running','retry')
                   AND kind IN ('touch_listen_toggle','touch_listen_wake','touch_listen_off','touch_interrupt')""",
                (time.time(),),
            )
            cursor = self._db.execute(
                "UPDATE desktop_requests SET status='retry', updated=? "
                "WHERE status='running'",
                (time.time(),),
            )
            self._db.commit()
            return cursor.rowcount

    def touch_practice_events(self, after=0.0, limit=20):
        with self._lock:
            rows = self._db.execute(
                """SELECT * FROM desktop_requests
                   WHERE kind='touch_practice' AND created>? ORDER BY created LIMIT ?""",
                (float(after), limit),
            ).fetchall()
        return [{**dict(row), "payload": json.loads(row["payload"])} for row in rows]

    def troubleshooting_session(self, job_id: str):
        with self._lock:
            row = self._db.execute(
                "SELECT state,updated FROM troubleshooting_sessions WHERE job_id=?", (job_id,)
            ).fetchone()
        return json.loads(row["state"]) if row else None

    def recent_troubleshooting(self, limit: int = 5):
        """The latest troubleshooting sessions, newest first, as (job_id, state)."""
        with self._lock:
            rows = self._db.execute(
                "SELECT job_id,state FROM troubleshooting_sessions ORDER BY updated DESC LIMIT ?", (limit,)
            ).fetchall()
        return [(row["job_id"], json.loads(row["state"])) for row in rows]

    def save_troubleshooting_session(self, job_id: str, state: dict):
        value = json.dumps(state)
        with self._lock:
            self._db.execute(
                """INSERT INTO troubleshooting_sessions(job_id,state,updated)
                   VALUES(?,?,?) ON CONFLICT(job_id) DO UPDATE SET
                   state=excluded.state,updated=excluded.updated""",
                (job_id, value, time.time()),
            )
            self._db.commit()

    def receive_approval_request(self, item: dict) -> bool:
        now = time.time()
        with self._lock:
            cursor = self._db.execute(
                """INSERT OR IGNORE INTO approval_requests
                   (id,device,request_id,tool,scope_sha256,action,status,created,updated)
                   VALUES(?,?,?,?,?,?,?, ?,?)""",
                (
                    item["id"], item.get("device", ""), item["request_id"],
                    item["tool"], item["scope_sha256"], json.dumps(item["action"]),
                    "pending", now, now,
                ),
            )
            self._db.commit()
            return cursor.rowcount == 1

    def approval_requests(self, limit=20):
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM approval_requests ORDER BY created DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            {
                **dict(row),
                "action": json.loads(row["action"]),
            }
            for row in rows
        ]

    def approve_request(self, approval_id: str):
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM approval_requests WHERE id=?", (approval_id,)
            ).fetchone()
            if not row:
                return False
            if row["status"] not in ("pending", "unresolved"):
                return False
            self._db.execute(
                "UPDATE approval_requests SET status='confirming',updated=? WHERE id=?",
                (time.time(), approval_id),
            )
            self._db.commit()
            return True

    def approval_requests_by_status(self, *statuses):
        if not statuses:
            return []
        marks = ",".join("?" for _ in statuses)
        with self._lock:
            rows = self._db.execute(
                f"SELECT * FROM approval_requests WHERE status IN ({marks})",
                statuses,
            ).fetchall()
        return [
            {
                **dict(row),
                "action": json.loads(row["action"]),
            }
            for row in rows
        ]

    def finish_approval_request(self, approval_id: str, status: str, error=None):
        with self._lock:
            self._db.execute(
                "UPDATE approval_requests SET status=?,last_error=?,updated=? WHERE id=?",
                (status, error, time.time(), approval_id),
            )
            self._db.commit()


def _row(r):
    d = dict(r)
    d["params"] = json.loads(d["params"]) if d["params"] else {}
    d["result"] = json.loads(d["result"]) if d["result"] else None
    return d
