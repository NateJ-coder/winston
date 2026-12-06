"""Day-to-day tasks that do not belong to a case.

Case obligations stay in case memory, so nothing is stored twice. The briefing reads both.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from .casememory import _date, _datetime, _now

STATUSES = ("to_confirm", "open", "waiting", "done", "cancelled")

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
  id TEXT PRIMARY KEY,
  text TEXT NOT NULL,
  status TEXT NOT NULL,
  status_at TEXT NOT NULL,
  due_at TEXT,
  asked_at TEXT NOT NULL,
  asked_by TEXT,
  waiting_on TEXT,
  source TEXT NOT NULL,
  pinned INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS task_history (
  task_id TEXT NOT NULL REFERENCES tasks(id),
  at TEXT NOT NULL,
  status TEXT NOT NULL,
  reason TEXT NOT NULL,
  PRIMARY KEY(task_id, at, status)
);
"""


class TaskError(ValueError):
    pass


class Tasks:
    def __init__(self, path: str | Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    def add(self, task_id: str, text: str, *, source: str, asked_at: str | None = None, asked_by: str | None = None,
            due_at: str | None = None, confirmed: bool = True) -> dict:
        """Adding the same ID again returns the existing task, even if it is already done.

        Use confirmed=False for anything inferred from old mail or notes: it waits for the user.
        """
        if not text.strip():
            raise TaskError("A task needs a description")
        at = _datetime(asked_at) if asked_at else _now()
        with self.db:
            created = self.db.execute(
                "INSERT OR IGNORE INTO tasks(id, text, status, status_at, due_at, asked_at, asked_by, source) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (task_id, text.strip(), "open" if confirmed else "to_confirm", at, _date(due_at) if due_at else None,
                 at, asked_by, source)).rowcount == 1
        return self.get(task_id) | {"created": created}

    def get(self, task_id: str) -> dict:
        row = self.db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not row:
            raise TaskError(f"Unknown task: {task_id}")
        return dict(row) | {"pinned": bool(row["pinned"])}

    def set_status(self, task_id: str, status: str, at: str, reason: str, waiting_on: str | None = None) -> dict:
        """The newest decision wins, so replaying an old update cannot reopen finished work."""
        if status not in STATUSES:
            raise TaskError(f"Status must be one of: {', '.join(STATUSES)}")
        if status == "waiting" and not waiting_on:
            raise TaskError("Say who or what the task is waiting on")
        task, at = self.get(task_id), _datetime(at)
        waiting_on = waiting_on if status == "waiting" else None
        decided = self.db.execute("SELECT 1 FROM task_history WHERE task_id=?", (task_id,)).fetchone()
        if at < task["status_at"] or (decided and at == task["status_at"]):
            return task | {"changed": False}
        with self.db:
            self.db.execute("UPDATE tasks SET status=?, status_at=?, waiting_on=? WHERE id=?",
                            (status, at, waiting_on, task_id))
            self.db.execute("INSERT INTO task_history(task_id, at, status, reason) VALUES(?,?,?,?)",
                            (task_id, at, status, reason))
        return self.get(task_id) | {"changed": (status, waiting_on) != (task["status"], task["waiting_on"])}

    def set_due(self, task_id: str, due_at: str | None) -> dict:
        self.get(task_id)
        with self.db:
            self.db.execute("UPDATE tasks SET due_at=? WHERE id=?", (_date(due_at) if due_at else None, task_id))
        return self.get(task_id)

    def pin(self, task_id: str, pinned: bool = True) -> dict:
        """The user's own 'do this first'. It outranks every rule."""
        self.get(task_id)
        with self.db:
            self.db.execute("UPDATE tasks SET pinned=? WHERE id=?", (int(pinned), task_id))
        return self.get(task_id)

    def current(self) -> list[dict]:
        return [dict(r) | {"pinned": bool(r["pinned"])} for r in self.db.execute(
            "SELECT * FROM tasks WHERE status IN ('to_confirm','open','waiting') ORDER BY asked_at, id")]
