"""PROPOSAL, not wired in. Target: core/winston_core/daily.py (the Pi runs it once a minute)

Reminders and scheduled health checks. Mostly, this decides when to stay quiet.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, time, timedelta
from pathlib import Path

from winston_core.casememory import LOCAL_TZ

SCHEMA = """
CREATE TABLE IF NOT EXISTS reminders (
  id TEXT PRIMARY KEY, task_id TEXT NOT NULL, text TEXT NOT NULL, at TEXT NOT NULL, told_at TEXT, done INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS findings (
  code TEXT PRIMARY KEY, seen INTEGER NOT NULL, told_at TEXT
);
"""
QUIET = (time(19, 0), time(7, 30))      # a starting point; he sets his own
REPEAT_AFTER = timedelta(days=7)


def can_speak(now: datetime, *, in_call: bool, at_desk: bool, quiet=QUIET) -> bool:
    clock, (start, end) = now.astimezone(LOCAL_TZ).time(), quiet
    night = (clock >= start or clock < end) if start > end else start <= clock < end
    return at_desk and not in_call and not night


class Daily:
    def __init__(self, path: str | Path):
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    # -------------------------------------------------------------- reminders
    def remind(self, reminder_id: str, task_id: str, text: str, at: datetime) -> str:
        """Read the day and time back, so a misheard one is caught now and not on the day."""
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO reminders(id, task_id, text, at) VALUES(?,?,?,?)",
                            (reminder_id, task_id, text, at.astimezone(LOCAL_TZ).isoformat()))
        saved = datetime.fromisoformat(self.db.execute("SELECT at FROM reminders WHERE id=?", (reminder_id,)).fetchone()["at"])
        return f"I'll remind you on {saved.strftime('%A')} {saved.day} {saved.strftime('%B')} at {saved.strftime('%H:%M')}."

    def due(self, now: datetime, open_tasks: set[str], speak: bool) -> str | None:
        """One sentence for everything that is due. Held at a bad moment, and dropped if the task is already done."""
        now = now.astimezone(LOCAL_TZ)
        rows = self.db.execute("SELECT * FROM reminders WHERE done=0 AND at<=? ORDER BY at", (now.isoformat(),)).fetchall()
        with self.db:
            for row in rows:
                if row["task_id"] not in open_tasks:
                    self.db.execute("UPDATE reminders SET done=1 WHERE id=?", (row["id"],))
            rows = [r for r in rows if r["task_id"] in open_tasks]
            if not rows or not speak:
                return None
            for row in rows:
                self.db.execute("UPDATE reminders SET done=1, told_at=? WHERE id=?", (now.isoformat(), row["id"]))
        late = now - datetime.fromisoformat(rows[0]["at"]) > timedelta(minutes=15)
        return ("While you were busy: " if late else "Reminder: ") + "; ".join(r["text"] for r in rows) + "."

    def later(self, reminder_id: str, now: datetime, minutes: int = 60) -> str:
        at = now.astimezone(LOCAL_TZ) + timedelta(minutes=minutes)
        with self.db:
            self.db.execute("UPDATE reminders SET done=0, at=? WHERE id=?", (at.isoformat(), reminder_id))
        return f"I'll remind you again at {at.strftime('%H:%M')}."

    # -------------------------------------------------------------- scheduled checks
    def worth_saying(self, findings: list[dict], now: datetime) -> dict | None:
        """After a scheduled check. One slow moment is not news: it must show up twice in a row, and is
        mentioned at most once a week. Asking "why is my PC slow?" skips this and always gets an answer."""
        codes = {f["code"] for f in findings}
        with self.db:
            for row in self.db.execute("SELECT code FROM findings").fetchall():
                if row["code"] not in codes:
                    self.db.execute("UPDATE findings SET seen=0 WHERE code=?", (row["code"],))
            for code in codes:
                self.db.execute("INSERT INTO findings(code, seen) VALUES(?,1) ON CONFLICT(code) DO UPDATE SET seen=seen+1", (code,))
            for finding in findings:
                row = self.db.execute("SELECT * FROM findings WHERE code=?", (finding["code"],)).fetchone()
                recent = row["told_at"] and now - datetime.fromisoformat(row["told_at"]) < REPEAT_AFTER
                if row["seen"] >= 2 and not recent and finding["code"] != "not_measured":
                    self.db.execute("UPDATE findings SET told_at=? WHERE code=?", (now.isoformat(), finding["code"]))
                    return finding
        return None


def check_now(now: datetime, last: datetime | None, pc_idle_s: int, in_call: bool) -> bool:
    """Once a day, while the PC is on and he has stepped away. The check itself uses some of the PC."""
    return not in_call and pc_idle_s >= 300 and (last is None or now - last >= timedelta(hours=20))
