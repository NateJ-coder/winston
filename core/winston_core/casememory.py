"""Offline, source-linked case memory.

The database is a derived working copy. Source evidence remains elsewhere and
is represented by stable source IDs, dates, locations and optional hashes.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, time, timedelta, timezone
from pathlib import Path


SOURCES = ("WeConnectU", "Outlook", "Teams", "OneDrive", "SharePoint", "approved PC folders")
OPEN_ACTIONS = ("candidate", "open", "waiting")
USER_SOURCE = "user correction"
LOCAL_TZ = timezone(timedelta(hours=2), "SAST")     # South Africa has no daylight saving
SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
  id TEXT PRIMARY KEY,
  property_id TEXT NOT NULL,
  unit TEXT,
  title TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS source_coverage (
  source TEXT PRIMARY KEY,
  available INTEGER NOT NULL,
  covered_through TEXT,
  detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS evidence (
  id TEXT PRIMARY KEY,
  version INTEGER NOT NULL DEFAULT 1,
  source TEXT NOT NULL,
  source_id TEXT NOT NULL,
  occurred_at TEXT NOT NULL,
  kind TEXT NOT NULL,
  title TEXT NOT NULL,
  summary TEXT NOT NULL,
  property_id TEXT,
  unit TEXT,
  evidence_location TEXT NOT NULL,
  sha256 TEXT,
  metadata TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS evidence_source_id ON evidence(source, source_id);
-- Every version seen. change: first, source (the item itself changed) or summary (only our wording did).
CREATE TABLE IF NOT EXISTS evidence_versions (
  evidence_id TEXT NOT NULL REFERENCES evidence(id),
  version INTEGER NOT NULL,
  change TEXT NOT NULL,
  occurred_at TEXT NOT NULL,
  kind TEXT NOT NULL,
  title TEXT NOT NULL,
  summary TEXT NOT NULL,
  evidence_location TEXT NOT NULL,
  sha256 TEXT,
  metadata TEXT NOT NULL,
  recorded_at TEXT NOT NULL,
  PRIMARY KEY(evidence_id, version)
);
-- One message or document can belong to several cases, with its own relevance in each.
CREATE TABLE IF NOT EXISTS case_evidence (
  case_id TEXT NOT NULL REFERENCES cases(id),
  evidence_id TEXT NOT NULL REFERENCES evidence(id),
  property_id TEXT,
  unit TEXT,
  relevance TEXT NOT NULL,
  relevance_reason TEXT,
  decided_by TEXT NOT NULL,
  PRIMARY KEY(case_id, evidence_id)
);
CREATE TABLE IF NOT EXISTS actions (
  id TEXT PRIMARY KEY,
  case_id TEXT NOT NULL REFERENCES cases(id),
  request_text TEXT NOT NULL,
  responsible TEXT,
  status TEXT NOT NULL,
  due_at TEXT,
  created_event_id TEXT NOT NULL REFERENCES evidence(id),
  closed_at TEXT,
  closed_by_event_id TEXT REFERENCES evidence(id),
  closure_reason TEXT
);
CREATE INDEX IF NOT EXISTS actions_case ON actions(case_id, status);
-- Status changes ordered by the date of the evidence behind them, so replaying old evidence changes nothing.
CREATE TABLE IF NOT EXISTS action_history (
  action_id TEXT NOT NULL REFERENCES actions(id),
  evidence_id TEXT NOT NULL REFERENCES evidence(id),
  status TEXT NOT NULL,
  at TEXT NOT NULL,
  reason TEXT NOT NULL,
  PRIMARY KEY(action_id, evidence_id, status)
);
CREATE TABLE IF NOT EXISTS evidence_links (
  id TEXT PRIMARY KEY,
  case_id TEXT NOT NULL REFERENCES cases(id),
  action_id TEXT NOT NULL REFERENCES actions(id),
  evidence_id TEXT NOT NULL REFERENCES evidence(id),
  evidence_version INTEGER NOT NULL,
  relation TEXT NOT NULL,
  decision TEXT NOT NULL,
  confidence TEXT NOT NULL,
  reason TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(action_id, evidence_id, relation)
);
CREATE INDEX IF NOT EXISTS evidence_links_case ON evidence_links(case_id, action_id);
CREATE TABLE IF NOT EXISTS pending_matches (
  id TEXT PRIMARY KEY,
  case_id TEXT NOT NULL REFERENCES cases(id),
  evidence_id TEXT NOT NULL REFERENCES evidence(id),
  candidate_action_id TEXT NOT NULL REFERENCES actions(id),
  confidence TEXT NOT NULL,
  reason TEXT NOT NULL,
  created_at TEXT NOT NULL,
  status TEXT NOT NULL,
  resolved_at TEXT,
  resolution_reason TEXT,
  UNIQUE(case_id, evidence_id, candidate_action_id)
);
CREATE TABLE IF NOT EXISTS instructions (
  id TEXT PRIMARY KEY,
  recorded_at TEXT NOT NULL,
  scope TEXT NOT NULL,
  case_id TEXT,
  text TEXT NOT NULL,
  active INTEGER NOT NULL,
  retired_at TEXT,
  metadata TEXT NOT NULL
);
"""


class CaseMemoryError(ValueError):
    pass


class CaseMemory:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path))
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version != SCHEMA_VERSION and self.db.execute("SELECT 1 FROM sqlite_master").fetchone():
            self.db.close()
            raise CaseMemoryError(f"{self.path.name} uses case memory format {version}, expected {SCHEMA_VERSION}")
        self.db.executescript(SCHEMA + f"PRAGMA user_version={SCHEMA_VERSION};")
        self.db.executemany(
            "INSERT OR IGNORE INTO source_coverage(source, available, covered_through, detail) VALUES(?,?,?,?)",
            [(source, 0, None, "not checked in this checkpoint") for source in SOURCES],
        )
        self.db.commit()

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def add_case(self, case_id: str, property_id: str, unit: str | None, title: str) -> dict:
        self.db.execute(
            "INSERT INTO cases(id, property_id, unit, title) VALUES(?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET property_id=excluded.property_id, unit=excluded.unit, title=excluded.title",
            (case_id, property_id, unit, title),
        )
        self.db.commit()
        return {"case_id": case_id, "property_id": property_id, "unit": unit, "title": title}

    def cases(self) -> list[dict]:
        return [dict(row) for row in self.db.execute("SELECT * FROM cases ORDER BY id")]

    def case_subject(self, case_id: str) -> str:
        """The case title and what was requested, for matching a new request by subject."""
        rows = self.db.execute("SELECT title FROM cases WHERE id=? UNION ALL SELECT request_text FROM actions WHERE case_id=?",
                               (case_id, case_id))
        return " ".join(row[0] for row in rows)

    def open_actions(self) -> list[dict]:
        """Unfinished obligations across every case, with who asked and when."""
        rows = self.db.execute(
            "SELECT a.*, e.occurred_at, e.metadata FROM actions a JOIN evidence e ON e.id=a.created_event_id "
            "WHERE a.status IN ('candidate','open','waiting') ORDER BY e.occurred_at, a.id")
        return [
            {
                "kind": "case",
                "id": row["id"],
                "case_id": row["case_id"],
                "text": row["request_text"],
                "status": row["status"],
                "due_at": row["due_at"],
                "asked_at": row["occurred_at"],
                "asked_by": json.loads(row["metadata"]).get("from"),
                "responsible": row["responsible"],
            }
            for row in rows
        ]

    def set_source_coverage(
        self, source: str, available: bool, covered_through: str | None, detail: str
    ) -> dict:
        if source not in SOURCES:
            raise CaseMemoryError(f"Unknown source: {source}")
        through = _date(covered_through) if covered_through else None
        self.db.execute(
            "UPDATE source_coverage SET available=?, covered_through=COALESCE(?, covered_through), detail=? "
            "WHERE source=?",
            (int(available), through, detail, source),
        )
        self.db.commit()
        through = self.db.execute(
            "SELECT covered_through FROM source_coverage WHERE source=?", (source,)
        ).fetchone()["covered_through"]
        return {"source": source, "available": available, "covered_through": through, "detail": detail}

    def add_dated_evidence(
        self,
        *,
        evidence_id: str,
        source: str,
        source_id: str,
        occurred_at: str,
        kind: str,
        title: str,
        summary: str,
        property_id: str | None = None,
        unit: str | None = None,
        evidence_location: str,
        sha256: str | None = None,
        case_id: str | None = None,
        metadata: dict | None = None,
    ) -> dict:
        if source not in SOURCES and source != USER_SOURCE:
            raise CaseMemoryError(f"Unknown source: {source}")
        if case_id and not self.db.execute("SELECT 1 FROM cases WHERE id=?", (case_id,)).fetchone():
            raise CaseMemoryError(f"Unknown case: {case_id}")
        if evidence_location and Path(evidence_location).is_file() and sha256 is None:
            sha256 = sha256_file(Path(evidence_location))
        item = {
            "occurred_at": _datetime(occurred_at), "kind": kind, "title": title, "summary": summary,
            "evidence_location": evidence_location, "sha256": sha256,
            "metadata": json.dumps(metadata or {}, sort_keys=True),
        }
        existing = self.db.execute(
            "SELECT * FROM evidence WHERE id=? OR (source=? AND source_id=?)",
            (evidence_id, source, source_id),
        ).fetchone()
        if existing and existing["id"] != evidence_id:
            raise CaseMemoryError(f"Source item {source}/{source_id} is already evidence {existing['id']}")
        if existing and (existing["source"], existing["source_id"]) != (source, source_id):
            raise CaseMemoryError(f"Evidence {evidence_id} already refers to another source item")
        with self.db:
            if existing:
                change = self._revise(existing, item)
            else:
                change = "first"
                self.db.execute(
                    "INSERT INTO evidence(id, source, source_id, property_id, unit, occurred_at, kind, title, summary, "
                    "evidence_location, sha256, metadata) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (evidence_id, source, source_id, property_id, unit, *item.values()),
                )
                self._save_version(evidence_id, 1, change, item)
            link = self._place_in_case(case_id, evidence_id, source, property_id, unit) if case_id else None
        return {
            "evidence_id": evidence_id,
            "created": not existing,
            "change": change,
            "relevance": link["relevance"] if link else "unassigned",
            "exclusion": link["relevance_reason"] if link else None,
        }

    def _save_version(self, evidence_id: str, version: int, change: str, item: dict):
        self.db.execute(
            "INSERT INTO evidence_versions(evidence_id, version, change, occurred_at, kind, title, summary, "
            "evidence_location, sha256, metadata, recorded_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (evidence_id, version, change, *item.values(), _now()),
        )

    def _revise(self, existing, item: dict) -> str | None:
        """Keep a changed item as a new version. A version seen before is a replay and changes nothing."""
        evidence_id = existing["id"]
        wording = ("occurred_at", "kind", "title", "summary")

        def same(old):
            return (all(old[k] == item[k] for k in wording)
                    and (None in (old["sha256"], item["sha256"]) or old["sha256"] == item["sha256"]))

        if same(existing):
            # Same content: a first hash or a new location is bookkeeping, not a new version.
            self.db.execute(
                "UPDATE evidence SET sha256=COALESCE(sha256, ?), evidence_location=? WHERE id=?",
                (item["sha256"], item["evidence_location"], evidence_id),
            )
            return None
        if any(same(old) for old in self.db.execute(
                "SELECT * FROM evidence_versions WHERE evidence_id=?", (evidence_id,)).fetchall()):
            return "older_version_ignored"
        same_bytes = item["sha256"] is not None and item["sha256"] == existing["sha256"]
        change = "summary" if same_bytes else "source"
        version = existing["version"] + 1
        self.db.execute(
            "UPDATE evidence SET occurred_at=?, kind=?, title=?, summary=?, evidence_location=?, sha256=?, "
            "metadata=?, version=? WHERE id=?",
            (*item.values(), version, evidence_id),
        )
        self._save_version(evidence_id, version, change, item)
        return change

    def _place_in_case(self, case_id, evidence_id, source, property_id, unit):
        """Judge relevance for one case. A person's decision is never overwritten by a rescan."""
        where = "SELECT * FROM case_evidence WHERE case_id=? AND evidence_id=?"
        old = self.db.execute(where, (case_id, evidence_id)).fetchone()
        if old and old["decided_by"] == "user":
            return old
        if old:
            property_id, unit = property_id or old["property_id"], unit or old["unit"]
        case = self.db.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
        relevance, reason = "related", None
        if source == USER_SOURCE:
            pass                                    # the user named the case
        elif property_id and property_id != case["property_id"]:
            relevance = "unrelated"
            reason = f"property {property_id!r} does not match case property {case['property_id']!r}"
        elif unit and case["unit"] and unit != case["unit"]:
            relevance = "unrelated"
            reason = f"unit {unit!r} does not match case unit {case['unit']!r}"
        elif not property_id:
            relevance, reason = "uncertain", "no property identified"
        self.db.execute(
            "INSERT INTO case_evidence(case_id, evidence_id, property_id, unit, relevance, relevance_reason, decided_by) "
            "VALUES(?,?,?,?,?,?,'rule') ON CONFLICT(case_id, evidence_id) DO UPDATE SET property_id=excluded.property_id, "
            "unit=excluded.unit, relevance=excluded.relevance, relevance_reason=excluded.relevance_reason",
            (case_id, evidence_id, property_id, unit, relevance, reason),
        )
        return self.db.execute(where, (case_id, evidence_id)).fetchone()

    def decide_relevance(self, *, case_id: str, evidence_id: str, related: bool, reason: str) -> dict:
        """Record a person's decision about uncertain or wrongly sorted evidence."""
        with self.db:
            cursor = self.db.execute(
                "UPDATE case_evidence SET relevance=?, relevance_reason=?, decided_by='user' "
                "WHERE case_id=? AND evidence_id=?",
                ("related" if related else "unrelated", reason, case_id, evidence_id),
            )
        if not cursor.rowcount:
            raise CaseMemoryError("That evidence is not attached to this case")
        return {"evidence_id": evidence_id, "relevance": "related" if related else "unrelated"}

    def _case_evidence(self, case_id: str, evidence_id: str):
        return self.db.execute(
            "SELECT e.*, c.relevance, c.relevance_reason FROM evidence e JOIN case_evidence c ON c.evidence_id=e.id "
            "WHERE c.case_id=? AND e.id=?", (case_id, evidence_id)
        ).fetchone()

    def evidence_versions(self, evidence_id: str) -> list[dict]:
        return [dict(row) for row in self.db.execute(
            "SELECT * FROM evidence_versions WHERE evidence_id=? ORDER BY version", (evidence_id,))]

    def create_action(
        self,
        *,
        action_id: str,
        case_id: str,
        request_event_id: str,
        request_text: str,
        responsible: str | None = None,
        due_at: str | None = None,
        status: str = "open",
    ) -> dict:
        if status not in OPEN_ACTIONS:
            raise CaseMemoryError(f"Action must start in one of: {', '.join(OPEN_ACTIONS)}")
        due_at = _date(due_at) if due_at else None
        existing = self.db.execute("SELECT * FROM actions WHERE id=?", (action_id,)).fetchone()
        if existing:
            return _action(existing) | {"created": False}
        event = self._case_evidence(case_id, request_event_id)
        if not event or event["relevance"] != "related":
            raise CaseMemoryError("The request event must be related evidence for this case")
        self.db.execute(
            """INSERT INTO actions(
              id, case_id, request_text, responsible, status, due_at, created_event_id
            ) VALUES(?,?,?,?,?,?,?)""",
            (action_id, case_id, request_text, responsible, status, due_at, request_event_id),
        )
        self.db.commit()
        created_action = _action(self.db.execute("SELECT * FROM actions WHERE id=?", (action_id,)).fetchone())
        self.link_evidence_to_action(
            case_id=case_id,
            action_id=action_id,
            evidence_id=request_event_id,
            relation="created_by",
            decision="exact_identity",
            confidence="confirmed",
            reason="The action was created from this exact request evidence ID.",
        )
        return created_action | {
            "created": True
        }

    def confirm_action_owed(
        self, *, instruction_id: str | None, case_id: str, action_id: str, recorded_at: str, text: str
    ) -> dict:
        """Record that the user still owes this. Opens a candidate, or reopens an action closed on older evidence."""
        action = self._action_in_case(case_id, action_id)
        instruction_id = instruction_id or confirmation_fingerprint(
            case_id=case_id,
            action_id=action_id,
            reporter="user",
            recorded_at=recorded_at,
            event_type="confirmation",
            text=text,
        )
        imported = self.add_dated_evidence(
            evidence_id=instruction_id,
            source="user correction",
            source_id=instruction_id,
            occurred_at=recorded_at,
            kind="confirmation",
            title="User confirmation",
            summary=text,
            case_id=case_id,
            evidence_location=f"user-confirmation:{instruction_id}",
            metadata={"reported_by": "user", "scope": "this action"},
        )
        self.link_evidence_to_action(
            case_id=case_id,
            action_id=action_id,
            evidence_id=instruction_id,
            relation="confirms_owed",
            decision="explicit_target",
            confidence="confirmed",
            reason="Caller explicitly identified the action; confirmation came from the user.",
        )
        with self.db:
            newest = self._record_status(action_id, instruction_id, "open", text)
            changed = newest and action["status"] in ("candidate", "completed")
            if changed:
                self.db.execute(
                    "UPDATE actions SET status='open', closed_at=NULL, closed_by_event_id=NULL, closure_reason=NULL "
                    "WHERE id=?", (action_id,)
                )
        return {
            "evidence": imported,
            "action": _action(
                self.db.execute("SELECT * FROM actions WHERE id=?", (action_id,)).fetchone()
            ),
            "changed": changed,
        }

    def _action_in_case(self, case_id: str, action_id: str):
        action = self.db.execute("SELECT * FROM actions WHERE id=? AND case_id=?", (action_id, case_id)).fetchone()
        if not action:
            raise CaseMemoryError("The action must belong to this case")
        return action

    def _record_status(self, action_id: str, evidence_id: str, status: str, reason: str) -> bool:
        """Log a status decision. True only if its evidence is newer than every earlier decision."""
        at = self.db.execute("SELECT occurred_at FROM evidence WHERE id=?", (evidence_id,)).fetchone()[0]
        latest = self.db.execute("SELECT MAX(at) FROM action_history WHERE action_id=?", (action_id,)).fetchone()[0]
        added = self.db.execute(
            "INSERT OR IGNORE INTO action_history(action_id, evidence_id, status, at, reason) VALUES(?,?,?,?,?)",
            (action_id, evidence_id, status, at, reason),
        ).rowcount
        return bool(added) and (latest is None or at > latest)

    def action_history(self, action_id: str) -> list[dict]:
        return [dict(row) for row in self.db.execute(
            "SELECT * FROM action_history WHERE action_id=? ORDER BY at, rowid", (action_id,))]

    def link_evidence_to_action(
        self,
        *,
        case_id: str,
        action_id: str,
        evidence_id: str,
        relation: str,
        decision: str,
        confidence: str,
        reason: str,
    ) -> dict:
        if decision not in ("exact_identity", "explicit_target", "user_confirmed", "reviewed_match"):
            raise CaseMemoryError("Auto-link decisions must be deterministic or explicitly confirmed")
        if confidence not in ("confirmed", "high", "medium", "low"):
            raise CaseMemoryError("Unknown link confidence")
        link_id = fingerprint(
            "evidence-link", {"action_id": action_id, "evidence_id": evidence_id, "relation": relation}
        )
        self._action_in_case(case_id, action_id)
        evidence = self._case_evidence(case_id, evidence_id)
        if not evidence or evidence["relevance"] != "related":
            raise CaseMemoryError("Only related evidence from the same case can be linked to an action")
        self.db.execute(
            """INSERT OR IGNORE INTO evidence_links(
              id, case_id, action_id, evidence_id, evidence_version, relation, decision, confidence, reason, created_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (link_id, case_id, action_id, evidence_id, evidence["version"], relation, decision, confidence, reason,
             _now()),
        )
        self.db.commit()
        return {
            "id": link_id,
            "action_id": action_id,
            "evidence_id": evidence_id,
            "relation": relation,
            "decision": decision,
            "confidence": confidence,
        }

    def suggest_evidence_action_match(
        self,
        *,
        case_id: str,
        evidence_id: str,
        candidate_action_id: str,
        confidence: str,
        reason: str,
    ) -> dict:
        """Queue semantic/AI matching for review; this never changes action state."""
        if confidence not in ("high", "medium", "low"):
            raise CaseMemoryError("Suggested confidence must be high, medium or low")
        self._action_in_case(case_id, candidate_action_id)
        evidence = self._case_evidence(case_id, evidence_id)
        if not evidence or evidence["relevance"] == "unrelated":
            raise CaseMemoryError("A suggestion needs evidence that is attached to this case and not excluded")
        match_id = fingerprint(
            "pending-match",
            {"case_id": case_id, "evidence_id": evidence_id, "action_id": candidate_action_id},
        )
        self.db.execute(
            """INSERT OR IGNORE INTO pending_matches(
              id, case_id, evidence_id, candidate_action_id, confidence, reason, created_at, status
            ) VALUES(?,?,?,?,?,?,?,'pending')""",
            (
                match_id,
                case_id,
                evidence_id,
                candidate_action_id,
                confidence,
                reason,
                _now(),
            ),
        )
        self.db.commit()
        row = self.db.execute("SELECT * FROM pending_matches WHERE id=?", (match_id,)).fetchone()
        return {"id": match_id, "status": row["status"], "confidence": row["confidence"], "auto_linked": False}

    def resolve_action_match(self, match_id: str, *, accept: bool, reason: str) -> dict:
        """A person accepts or rejects a suggestion. Accepting links the evidence; it never closes the action."""
        row = self.db.execute("SELECT * FROM pending_matches WHERE id=?", (match_id,)).fetchone()
        if not row:
            raise CaseMemoryError(f"Unknown suggestion: {match_id}")
        if row["status"] != "pending":
            return {"id": match_id, "status": row["status"], "changed": False}
        if accept:
            self.link_evidence_to_action(
                case_id=row["case_id"], action_id=row["candidate_action_id"], evidence_id=row["evidence_id"],
                relation="supports", decision="reviewed_match", confidence="confirmed", reason=reason,
            )
        status = "accepted" if accept else "rejected"
        with self.db:
            self.db.execute("UPDATE pending_matches SET status=?, resolved_at=?, resolution_reason=? WHERE id=?",
                            (status, _now(), reason, match_id))
        return {"id": match_id, "status": status, "changed": True}

    def pending_action_matches(self, case_id: str) -> list[dict]:
        return [
            dict(row)
            for row in self.db.execute(
                "SELECT * FROM pending_matches WHERE case_id=? AND status='pending' ORDER BY created_at, id",
                (case_id,),
            )
        ]

    def close_action(
        self, *, action_id: str, event_id: str, reason: str, closed_at: str, corrected_by_user: bool = False
    ) -> dict:
        closed_at = _datetime(closed_at)
        action = self.db.execute("SELECT * FROM actions WHERE id=?", (action_id,)).fetchone()
        if not action:
            raise CaseMemoryError(f"Unknown action: {action_id}")
        event = self._case_evidence(action["case_id"], event_id)
        if not event:
            raise CaseMemoryError("Closure evidence must belong to the action's case")
        if event["relevance"] != "related":
            raise CaseMemoryError(f"Closure evidence is {event['relevance']}: {event['relevance_reason']}")
        request = self.db.execute("SELECT occurred_at FROM evidence WHERE id=?", (action["created_event_id"],)).fetchone()
        if event_id == action["created_event_id"] or event["occurred_at"] < request["occurred_at"]:
            raise CaseMemoryError("Closure evidence must be later than the request")
        # A completed action only changes when the user reaffirms it, which replaces weaker closure evidence.
        if action["status"] not in OPEN_ACTIONS and not corrected_by_user:
            return _action(action) | {"changed": False}
        with self.db:
            if not self._record_status(action_id, event_id, "completed", reason):
                return _action(action) | {"changed": False}
            self.db.execute(
                """UPDATE actions SET status='completed', closed_at=?, closed_by_event_id=?, closure_reason=?
                   WHERE id=?""",
                (closed_at, event_id, reason + (" [user correction]" if corrected_by_user else ""), action_id),
            )
        self.link_evidence_to_action(
            case_id=action["case_id"],
            action_id=action_id,
            evidence_id=event_id,
            relation="closes",
            decision="user_confirmed" if corrected_by_user else "explicit_target",
            confidence="confirmed",
            reason=reason,
        )
        return _action(self.db.execute("SELECT * FROM actions WHERE id=?", (action_id,)).fetchone()) | {
            "changed": True
        }

    def record_correction(
        self, *, correction_id: str | None, case_id: str, action_id: str, recorded_at: str, text: str
    ) -> dict:
        self._action_in_case(case_id, action_id)
        correction_id = correction_id or confirmation_fingerprint(
            case_id=case_id,
            action_id=action_id,
            reporter="user",
            recorded_at=recorded_at,
            event_type="phone-correction",
            text=text,
        )
        imported = self.add_dated_evidence(
            evidence_id=correction_id,
            source="user correction",
            source_id=correction_id,
            occurred_at=recorded_at,
            kind="correction",
            title="User correction",
            summary=text,
            case_id=case_id,
            evidence_location=f"user-correction:{correction_id}",
            metadata={"reported_by": "user", "out_of_band": "phone"},
        )
        closed = self.close_action(
            action_id=action_id,
            event_id=correction_id,
            reason=text,
            closed_at=recorded_at,
            corrected_by_user=True,
        )
        return {"evidence": imported, "action": closed}

    def add_instruction(
        self, *, instruction_id: str, recorded_at: str, scope: str, text: str, case_id: str | None = None,
        metadata: dict | None = None
    ) -> dict:
        if scope not in ("one_off", "standing"):
            raise CaseMemoryError("Instruction scope must be one_off or standing")
        self.db.execute(
            """INSERT INTO instructions(id, recorded_at, scope, case_id, text, active, metadata)
               VALUES(?,?,?,?,?,1,?)
               ON CONFLICT(id) DO UPDATE SET recorded_at=excluded.recorded_at, scope=excluded.scope,
                 case_id=excluded.case_id, text=excluded.text, active=1, retired_at=NULL, metadata=excluded.metadata
               WHERE excluded.recorded_at > MAX(instructions.recorded_at, COALESCE(instructions.retired_at, ''))""",
            (
                instruction_id,
                _datetime(recorded_at),
                scope,
                case_id,
                text,
                json.dumps(metadata or {}, sort_keys=True),
            ),
        )
        self.db.commit()
        row = self.db.execute("SELECT * FROM instructions WHERE id=?", (instruction_id,)).fetchone()
        return {"instruction_id": instruction_id, "scope": row["scope"], "active": bool(row["active"])}

    def retire_standing_instruction(self, instruction_id: str, retired_at: str | None = None) -> bool:
        """Only an instruction given after this date can bring the preference back."""
        cursor = self.db.execute(
            "UPDATE instructions SET active=0, retired_at=? WHERE id=? AND scope='standing' AND active=1",
            (_datetime(retired_at) if retired_at else _now(), instruction_id),
        )
        self.db.commit()
        return cursor.rowcount == 1

    def future_preferences(self, case_id: str) -> list[dict]:
        rows = self.db.execute(
            "SELECT * FROM instructions WHERE active=1 AND scope='standing' "
            "AND (case_id IS NULL OR case_id=?) ORDER BY recorded_at, id",
            (case_id,),
        ).fetchall()
        return [
            {
                "id": row["id"],
                "recorded_at": row["recorded_at"],
                "text": row["text"],
                "scope": row["scope"],
                "metadata": json.loads(row["metadata"]),
            }
            for row in rows
        ]

    def context_pack(self, case_id: str, *, timeline_limit: int = 100) -> dict:
        """Bounded case context suitable for a model or offline briefing."""
        history = self.what_happened(case_id)
        obligations = self.what_still_needs_doing(case_id)
        links = [
            dict(row)
            for row in self.db.execute(
                """SELECT * FROM evidence_links WHERE case_id=?
                   ORDER BY created_at DESC, id DESC LIMIT ?""",
                (case_id, max(1, min(timeline_limit, 500))),
            )
        ]
        return {
            "case": history["case"],
            "archive_cutoff": history["archive_cutoff"],
            "coverage": history["coverage"],
            "timeline": history["answer"][-max(1, min(timeline_limit, 500)):],
            "timeline_exclusions": history["excluded_evidence"],
            "uncertain_evidence": history["uncertain_evidence"],
            "confirmed_obligations": obligations["answer"],
            "candidate_obligations": obligations["candidate_review"],
            "closure_review": obligations["closure_review"],
            "evidence_links": links,
            "pending_matches": self.pending_action_matches(case_id),
            "standing_instructions": self.future_preferences(case_id),
            "unknowns": sorted(set(history["unknowns"] + obligations["unknowns"])),
        }

    def what_happened(self, case_id: str, as_of: str | None = None) -> dict:
        cutoff = _end_of(as_of) if as_of else None
        case = self.db.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
        if not case:
            raise CaseMemoryError(f"Unknown case: {case_id}")
        rows = [
            _evidence(row)
            for row in self.db.execute(
                "SELECT e.*, c.case_id, c.relevance, c.relevance_reason FROM evidence e "
                "JOIN case_evidence c ON c.evidence_id=e.id WHERE c.case_id=? AND (? IS NULL OR e.occurred_at<=?) "
                "ORDER BY e.occurred_at, e.id",
                (case_id, cutoff, cutoff),
            )
        ]
        timeline = [row for row in rows if row["relevance"] == "related"]
        coverage = self.coverage()
        return {
            "case": dict(case),
            "answer": [
                {
                    "evidence_id": item["id"],
                    "at": item["occurred_at"],
                    "kind": item["kind"],
                    "event": item["summary"],
                    "source": item["source"],
                    "evidence": item["evidence_location"],
                }
                for item in timeline
            ],
            "excluded_evidence": [row for row in rows if row["relevance"] == "unrelated"],
            "uncertain_evidence": [row for row in rows if row["relevance"] == "uncertain"],
            "coverage": coverage,
            "archive_cutoff": self.archive_cutoff(),
            "unknowns": self._unknowns(case_id, coverage),
        }

    def what_still_needs_doing(self, case_id: str) -> dict:
        rows = [
            _action(row)
            for row in self.db.execute(
                "SELECT * FROM actions WHERE case_id=? AND status IN ('candidate','open','waiting') "
                "ORDER BY due_at IS NULL, due_at, id",
                (case_id,),
            )
        ]
        actions = [row for row in rows if row["status"] in ("open", "waiting")]
        candidates = [row for row in rows if row["status"] == "candidate"]
        coverage = self.coverage()
        return {
            "actions": actions,
            "candidates": candidates,
            "answer": [
                {
                    "action_id": action["id"],
                    "text": action["request_text"],
                    "status": action["status"],
                    "source": action["created_event_id"],
                }
                for action in actions
            ],
            "candidate_review": [
                {
                    "action_id": action["id"],
                    "text": action["request_text"],
                    "status": action["status"],
                    "reason": "Old request has no later completion evidence.",
                    "source": action["created_event_id"],
                }
                for action in candidates
            ],
            "closure_review": self.closure_review(case_id),
            "coverage": coverage,
            "archive_cutoff": self.archive_cutoff(),
            "unknowns": self._unknowns(case_id, coverage),
        }

    def closure_review(self, case_id: str) -> list[dict]:
        """Completed actions whose closing evidence has since changed or turned out not to belong."""
        rows = self.db.execute(
            """SELECT a.id, a.request_text, a.closed_by_event_id, c.relevance,
                 EXISTS(SELECT 1 FROM evidence_versions v WHERE v.evidence_id=a.closed_by_event_id
                        AND v.change='source' AND v.version>l.evidence_version) AS changed
               FROM actions a
               JOIN case_evidence c ON c.case_id=a.case_id AND c.evidence_id=a.closed_by_event_id
               JOIN evidence_links l ON l.action_id=a.id AND l.evidence_id=a.closed_by_event_id AND l.relation='closes'
               WHERE a.case_id=? AND a.status='completed' ORDER BY a.id""", (case_id,))
        return [
            {
                "action_id": row["id"],
                "text": row["request_text"],
                "source": row["closed_by_event_id"],
                "reason": "The closing evidence changed after it was used." if row["changed"]
                          else f"The closing evidence is now {row['relevance']}.",
            }
            for row in rows if row["changed"] or row["relevance"] != "related"
        ]

    def coverage(self) -> list[dict]:
        return [
            {
                "source": row["source"],
                "available": bool(row["available"]),
                "covered_through": row["covered_through"],
                "detail": row["detail"],
            }
            for row in self.db.execute("SELECT * FROM source_coverage ORDER BY rowid")
        ]

    def archive_cutoff(self) -> str | None:
        """Earliest last-covered date. An offline source still counts; a never-checked one is in `unknowns`."""
        rows = self.db.execute(
            "SELECT covered_through FROM source_coverage "
            "WHERE covered_through IS NOT NULL ORDER BY covered_through"
        ).fetchall()
        return rows[0]["covered_through"] if rows else None

    def counts(self) -> dict:
        return {
            "evidence": self.db.execute("SELECT COUNT(*) FROM evidence").fetchone()[0],
            "actions": self.db.execute("SELECT COUNT(*) FROM actions").fetchone()[0],
            "instructions": self.db.execute("SELECT COUNT(*) FROM instructions").fetchone()[0],
        }

    def _unknowns(self, case_id: str, coverage: list[dict]) -> list[str]:
        unknowns = [
            f"{item['source']} unavailable: {item['detail']}"
            + (f" (last covered {item['covered_through']})" if item["covered_through"] else "")
            for item in coverage
            if not item["available"]
        ]
        if any(
            row["status"] in ("candidate", "open")
            for row in self.db.execute("SELECT status FROM actions WHERE case_id=?", (case_id,))
        ):
            unknowns.append("No available source evidence confirms completion of the pending request.")
        return unknowns


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fingerprint(namespace: str, value: dict) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return f"{namespace}-" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def confirmation_fingerprint(
    *,
    case_id: str,
    action_id: str,
    reporter: str,
    recorded_at: str,
    event_type: str,
    text: str,
) -> str:
    """Stable identity for a source-less user event.

    Text participates so distinct statements made at the same normalized time
    remain distinct. Callers should retain the returned ID for network retries.
    """
    return fingerprint(
        "user-event",
        {
            "case_id": case_id,
            "action_id": action_id,
            "reporter": reporter.strip().casefold(),
            "recorded_at": _datetime(recorded_at),
            "event_type": event_type.strip().casefold(),
            "text": " ".join(text.split()).casefold(),
        },
    )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _local(value: str) -> datetime:
    """Parse a date or time. One without an offset is South African local time."""
    dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    return dt.replace(tzinfo=LOCAL_TZ) if dt.tzinfo is None else dt.astimezone(LOCAL_TZ)


def _datetime(value: str) -> str:
    return _local(value).astimezone(timezone.utc).isoformat(timespec="seconds")


def _date(value: str) -> str:
    return _local(value).date().isoformat()


def _end_of(value: str) -> str:
    """A bare date means the whole of that day."""
    if len(value.strip()) == 10:
        return _datetime(datetime.combine(_local(value).date(), time(23, 59, 59), LOCAL_TZ).isoformat())
    return _datetime(value)


def _evidence(row) -> dict:
    return {
        "id": row["id"],
        "case_id": row["case_id"],
        "source": row["source"],
        "source_id": row["source_id"],
        "occurred_at": row["occurred_at"],
        "kind": row["kind"],
        "title": row["title"],
        "summary": row["summary"],
        "property_id": row["property_id"],
        "unit": row["unit"],
        "evidence_location": row["evidence_location"],
        "sha256": row["sha256"],
        "relevance": row["relevance"],
        "relevance_reason": row["relevance_reason"],
        "version": row["version"],
        "metadata": json.loads(row["metadata"]),
    }


def _action(row) -> dict:
    return dict(row)
