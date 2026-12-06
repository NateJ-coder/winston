"""What Winston remembers after each job, and the lessons the user has confirmed.

A job record keeps the request, the case it matched and why, what was used or rejected, the
outputs and any correction. A lesson says "when someone says PHRASE they mean TARGET". Only a
confirmed lesson affects later work; a suggested one waits for the user.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

from .casememory import _datetime, _now
from .words import contains_phrase, normal, topic_words

OUTCOMES = ("completed", "partial", "needs_input", "failed", "cancelled")
LESSON_KINDS = ("case", "property", "person")

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY,
  request_id TEXT NOT NULL UNIQUE,
  kind TEXT NOT NULL,
  request TEXT NOT NULL,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  outcome TEXT,
  summary TEXT,
  case_id TEXT,
  case_reason TEXT,
  details TEXT
);
CREATE TABLE IF NOT EXISTS corrections (
  id TEXT PRIMARY KEY,
  job_id TEXT NOT NULL REFERENCES jobs(id),
  at TEXT NOT NULL,
  text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS lessons (
  kind TEXT NOT NULL,
  phrase TEXT NOT NULL,
  target TEXT NOT NULL,
  status TEXT NOT NULL,
  at TEXT NOT NULL,
  job_id TEXT REFERENCES jobs(id),
  reason TEXT NOT NULL,
  PRIMARY KEY(kind, phrase, target)
);
"""


class JobRecordError(ValueError):
    pass


class JobRecords:
    def __init__(self, path: str | Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    # ---------------------------------------------------------------- jobs
    def start(self, request_id: str, kind: str, request: str, at: str | None = None) -> dict:
        """Open a record. The same request ID returns the same job, so a repeated message adds no work."""
        row = self.db.execute("SELECT * FROM jobs WHERE request_id=?", (request_id,)).fetchone()
        if row:
            if (row["kind"], row["request"]) != (kind, request):
                raise JobRecordError(f"Request ID {request_id} was already used for a different request")
            return self.get(row["id"]) | {"created": False}
        job_id = "job-" + hashlib.sha256(request_id.encode("utf-8")).hexdigest()[:16]
        with self.db:
            self.db.execute("INSERT INTO jobs(id, request_id, kind, request, started_at) VALUES(?,?,?,?,?)",
                            (job_id, request_id, kind, request, _datetime(at) if at else _now()))
        return self.get(job_id) | {"created": True}

    def finish(self, job_id: str, outcome: str, summary: str, *, case_id: str | None = None,
               case_reason: str | None = None, used=(), rejected=(), outputs=(), at: str | None = None) -> dict:
        """Record the result. `needs_input` can be followed by a final outcome; a final outcome is kept."""
        if outcome not in OUTCOMES:
            raise JobRecordError(f"Outcome must be one of: {', '.join(OUTCOMES)}")
        if case_id and not case_reason:
            raise JobRecordError("Say why this case was chosen")
        job = self.get(job_id)
        if job["outcome"] not in (None, "needs_input"):
            return job | {"changed": False}
        details = json.dumps({"used": list(used), "rejected": list(rejected), "outputs": list(outputs)})
        with self.db:
            self.db.execute(
                "UPDATE jobs SET outcome=?, summary=?, case_id=?, case_reason=?, details=?, finished_at=? WHERE id=?",
                (outcome, summary, case_id, case_reason, details, _datetime(at) if at else _now(), job_id))
        return self.get(job_id) | {"changed": True}

    def get(self, job_id: str) -> dict:
        row = self.db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            raise JobRecordError(f"Unknown job: {job_id}")
        job = dict(row)
        job.update(json.loads(job.pop("details") or '{"used": [], "rejected": [], "outputs": []}'))
        job["corrections"] = [dict(r) for r in self.db.execute(
            "SELECT id, at, text FROM corrections WHERE job_id=? ORDER BY at, id", (job_id,))]
        return job

    def similar(self, request: str, limit: int = 5) -> list[dict]:
        """Earlier finished jobs that share subject words. Corrected jobs stay visible and are marked."""
        wanted = topic_words(request)
        found = []
        for row in self.db.execute("SELECT id, request FROM jobs WHERE outcome IN ('completed','partial')"):
            shared = wanted & topic_words(row["request"])
            if shared:
                found.append((len(shared) / len(wanted | topic_words(row["request"])), row["id"], sorted(shared)))
        found.sort(key=lambda f: (-f[0], f[1]))
        return [self.get(job_id) | {"shared_words": shared} for _, job_id, shared in found[:limit]]

    # ---------------------------------------------------------------- learning
    def correct(self, job_id: str, text: str, at: str, *, kind: str | None = None, phrase: str | None = None,
                target: str | None = None) -> dict:
        """Record the user's correction. With kind, phrase and target it also becomes a confirmed lesson."""
        self.get(job_id)
        at = _datetime(at)
        given = (kind, phrase, target)
        if any(given) and not all(given):
            raise JobRecordError("A lesson needs its kind, phrase and target")
        if kind:
            self._check_lesson(kind, phrase)
        correction_id = "cor-" + hashlib.sha256(json.dumps([job_id, text, at]).encode("utf-8")).hexdigest()[:16]
        with self.db:
            created = self.db.execute("INSERT OR IGNORE INTO corrections(id, job_id, at, text) VALUES(?,?,?,?)",
                                      (correction_id, job_id, at, text)).rowcount == 1
        lesson = self.confirm_lesson(kind, phrase, target, at, reason=text, job_id=job_id) if kind else None
        return {"correction_id": correction_id, "created": created, "lesson": lesson}

    def suggest_lesson(self, kind: str, phrase: str, target: str, reason: str, at: str | None = None,
                       job_id: str | None = None) -> dict:
        """Store a guess for review. It never replaces a decision the user has already made."""
        phrase = self._check_lesson(kind, phrase)
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO lessons(kind, phrase, target, status, at, job_id, reason) "
                            "VALUES(?,?,?,'suggested',?,?,?)",
                            (kind, phrase, target, _datetime(at) if at else _now(), job_id, reason))
        return self._lesson(kind, phrase, target)

    def confirm_lesson(self, kind: str, phrase: str, target: str, at: str, reason: str = "Confirmed by the user",
                       job_id: str | None = None) -> dict:
        """The newest statement about a phrase wins. Replaying an older one changes nothing."""
        return self._decide(kind, phrase, target, "confirmed", at, reason, job_id)

    def retire_lesson(self, kind: str, phrase: str, target: str, at: str, reason: str = "Retired by the user") -> dict:
        return self._decide(kind, phrase, target, "retired", at, reason, None)

    def _decide(self, kind, phrase, target, status, at, reason, job_id) -> dict:
        phrase, at = self._check_lesson(kind, phrase), _datetime(at)
        newest = self.db.execute("SELECT MAX(at) FROM lessons WHERE kind=? AND phrase=? AND status!='suggested'",
                                 (kind, phrase)).fetchone()[0]
        if newest is None or at > newest:
            with self.db:
                if status == "confirmed":       # one phrase has one current meaning
                    self.db.execute("UPDATE lessons SET status='retired', at=? WHERE kind=? AND phrase=? "
                                    "AND status='confirmed'", (at, kind, phrase))
                self.db.execute(
                    "INSERT INTO lessons(kind, phrase, target, status, at, job_id, reason) VALUES(?,?,?,?,?,?,?) "
                    "ON CONFLICT(kind, phrase, target) DO UPDATE SET status=excluded.status, at=excluded.at, "
                    "job_id=excluded.job_id, reason=excluded.reason", (kind, phrase, target, status, at, job_id, reason))
        return self._lesson(kind, phrase, target)

    def _check_lesson(self, kind: str, phrase: str) -> str:
        if kind not in LESSON_KINDS:
            raise JobRecordError(f"Lesson kind must be one of: {', '.join(LESSON_KINDS)}")
        if len(normal(phrase)) < 3:
            raise JobRecordError("That phrase is too short to learn from")
        return normal(phrase)

    def _lesson(self, kind, phrase, target) -> dict | None:
        row = self.db.execute("SELECT * FROM lessons WHERE kind=? AND phrase=? AND target=?",
                              (kind, phrase, target)).fetchone()
        return dict(row) if row else None

    def lessons(self, status: str = "confirmed") -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM lessons WHERE status=? ORDER BY kind, phrase, target", (status,))]

    def lessons_in(self, text: str, kind: str) -> list[dict]:
        """Confirmed lessons whose whole phrase appears in the text."""
        return [item for item in self.lessons() if item["kind"] == kind and contains_phrase(text, item["phrase"])]
