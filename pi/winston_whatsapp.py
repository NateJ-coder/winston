#!/usr/bin/env python3
"""Durable, signature-checked Twilio WhatsApp gateway for Winston."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import socketserver
import sqlite3
import sys
import threading
import time
import urllib.parse
import uuid
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from whatsapp_dialogue import minimize
from winston_jobs import (JobToolError, RELEASE_TOOLS, State, decide_approval, device_last_seen, forget_text, job_status, knowledge_module, submit_call,
                          submit_email, request_stop)
import winston_maintenance as maintenance
from whatsapp_dialogue import ACTS, asks_to_sign, his_own_ask, plain_ask, refuses_screen_action, restore
import winston_brain
from winston_phone import APP, Phone

try:
    import mailwords                          # beside this file on the Pi
except ModuleNotFoundError:                   # in a source checkout it lives with the PC's code
    spec = importlib.util.spec_from_file_location("mailwords", Path(__file__).resolve().parents[1] / "Winston" / "winston" / "mailwords.py")
    mailwords = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mailwords)


try:
    import lookup_web
except ModuleNotFoundError:
    spec = importlib.util.spec_from_file_location("lookup_web", Path(__file__).resolve().parents[1] / "Winston" / "winston" / "lookup_web.py")
    lookup_web = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lookup_web)


try:
    import permissions
except ModuleNotFoundError:
    spec = importlib.util.spec_from_file_location("permissions", Path(__file__).resolve().parents[1] / "Winston" / "winston" / "permissions.py")
    permissions = sys.modules["permissions"] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(permissions)
import winston_fallback  # noqa: E402  (these need the rules above)
import winston_workshop  # noqa: E402

DESK = "desk"               # what he says to Winston at his desk (winston_talk.py), beside APP and his WhatsApp number
PC_AWAY_SECONDS = 180        # the PC checks in every 20 seconds or so
STUCK_SECONDS = 30 * 60      # after this an unfinished request no longer holds up a new one
STALLED_SECONDS = 300        # the health check fails when the message loop has been silent this long
MAX_BODY = 1500              # Twilio refuses WhatsApp text over 1600 characters
FINISHED = ("completed", "partial", "failed", "rejected", "cancelled")
CANCELS = ("cancel", "stop that", "cancel all", "cancel everything")
GONE_MID_JOB_SECONDS = 600   # a PC that is busy can be quiet for a while; after this it has gone off in the middle
MOST_SAVED = 10              # requests kept for when his PC is back
LOST = "I’ve lost track of your last request, so please ask me again."
READING = ("outlook_read", "calendar")   # jobs that only look, and bring back what other people wrote
AFTER_READING = 2 * 3600                 # for this long after an email or invitation was read to him, only his own plain words act
NOT_HIS_ASK = ("I’ve just read you something another person wrote, so I only act on your own words. "
               "Tell me plainly what you’d like, for example who to write to and what to say.")


# What the small model on the Pi may choose for him. Both only look; anything that changes or sends something is Claude's to plan.
LOCAL_TOOLS = [
    {"name": "search_files", "description": "find a document, report, invoice, statement or minutes among his files", "ask": "Which building or document do you mean?",
     "fields": {"query": "the document he wants, in his own words"},
     "examples": [("I want the Rosewood fire certificate", {"query": "Rosewood fire certificate"}), ("have you got the painter's quote for block B", {"query": "painter's quote block B"})]},
    {"name": "get_status", "description": "what Winston is busy with now, or whether a job is finished", "fields": {},
     "examples": [("have you found it yet", {}), ("what's keeping you", {})]},
]


class ContactDenied(RuntimeError):
    pass


def delivery_failure(exc):
    """'retry' when the message certainly never left, 'failed' when Twilio refused it, otherwise unknown.

    A timeout after sending is unknown on purpose: Twilio may have accepted it, and sending it again
    could message him twice.
    """
    status = getattr(exc, "status", None)
    if isinstance(status, int):
        return "retry" if status == 429 else "failed" if 400 <= status < 500 else "outcome_unknown"
    reason = getattr(exc.args[0] if exc.args else None, "reason", None)
    names = {type(exc).__name__, type(reason).__name__}
    if names & {"ConnectTimeout", "ConnectTimeoutError", "NewConnectionError", "NameResolutionError"}:
        return "retry"
    return "outcome_unknown"


class WhatsappStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript(
                """CREATE TABLE IF NOT EXISTS inbound (
                    sid TEXT PRIMARY KEY, sender TEXT NOT NULL, body TEXT NOT NULL,
                    role TEXT NOT NULL, state TEXT NOT NULL, created REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS conversations (
                    sender TEXT PRIMARY KEY, role TEXT NOT NULL, stage TEXT NOT NULL,
                    job_id TEXT, updated REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS outbox (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, recipient TEXT NOT NULL, role TEXT NOT NULL,
                    event TEXT NOT NULL, body TEXT NOT NULL, kind TEXT NOT NULL,
                    state TEXT NOT NULL, provider_sid TEXT, attempts INTEGER NOT NULL DEFAULT 0,
                    created REAL NOT NULL, updated REAL NOT NULL, last_error TEXT, content_sid TEXT
                );
                CREATE TABLE IF NOT EXISTS contacts (
                    role TEXT PRIMARY KEY, name TEXT NOT NULL, e164 TEXT NOT NULL,
                    events TEXT NOT NULL, opted_out INTEGER NOT NULL DEFAULT 0,
                    last_inbound REAL NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS deliveries (
                    provider_sid TEXT PRIMARY KEY, status TEXT NOT NULL,
                    message_sid TEXT, error_code TEXT, updated REAL NOT NULL
                );"""
            )
            columns = {row["name"] for row in db.execute("PRAGMA table_info(outbox)")}
            if "content_sid" not in columns:
                db.execute("ALTER TABLE outbox ADD COLUMN content_sid TEXT")
            db.execute("CREATE TABLE IF NOT EXISTS dialogue_plans (sid TEXT PRIMARY KEY, plan TEXT NOT NULL)")
            # What he asked while his PC was off, kept here on the Pi. waiting: PC off. started: PC back, not finished.
            # done: he has been told the outcome. sent: a draft from here that has since gone.
            # Questions for the web. The Pi answers these itself, so they work with his PC off.
            db.execute("""CREATE TABLE IF NOT EXISTS lookups (sid TEXT PRIMARY KEY, sender TEXT NOT NULL, role TEXT NOT NULL,
                       question TEXT NOT NULL, state TEXT NOT NULL, tries INTEGER NOT NULL DEFAULT 0, asked REAL NOT NULL)""")
            db.execute("CREATE TABLE IF NOT EXISTS desk_lines (sid TEXT PRIMARY KEY, him INTEGER NOT NULL)")      # whether it was his voice
            # When an email or invitation was read to him, and who and what it was about. Never what it said.
            db.execute("CREATE TABLE IF NOT EXISTS mail_reads (sender TEXT NOT NULL, role TEXT NOT NULL, at REAL NOT NULL, note TEXT NOT NULL)")
            # What Winston did and told him, so a question about it is answered from here instead of by doing it again. Kept for a day.
            db.execute("CREATE TABLE IF NOT EXISTS records (sender TEXT NOT NULL, role TEXT NOT NULL, at REAL NOT NULL, note TEXT NOT NULL, detail TEXT NOT NULL, others INTEGER NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS found_files (sender TEXT PRIMARY KEY, job_id TEXT NOT NULL, at REAL NOT NULL)")      # his last search that found something
            # Requests that wait for his yes on the PC. They become a job, and are tracked like any other, only when he gives it.
            db.execute("""CREATE TABLE IF NOT EXISTS awaiting_yes (approval TEXT PRIMARY KEY, sender TEXT NOT NULL, role TEXT NOT NULL,
                          label TEXT NOT NULL, asked REAL NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS saved_requests (job_id TEXT PRIMARY KEY, sender TEXT NOT NULL,
                          role TEXT NOT NULL, state TEXT NOT NULL, asked REAL NOT NULL, finished REAL)""")

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            yield db


class TwilioTransport:
    def __init__(self, account_sid, api_key_sid, api_key_secret, sender, status_callback):
        from twilio.http.http_client import TwilioHttpClient
        from twilio.rest import Client

        # Without a timeout one hung connection would stop every later message.
        self.client = Client(api_key_sid, api_key_secret, account_sid, http_client=TwilioHttpClient(timeout=20))
        self.sender = sender
        self.status_callback = status_callback

    def send(self, row):
        options = {
            "from_": self.sender,
            "to": "whatsapp:" + row["recipient"],
        }
        if row.get("content_sid"):
            options["content_sid"] = row["content_sid"]
            options["content_variables"] = json.dumps(row.get("content_variables") or {
                "1": " ".join(row["body"].split())[:600],      # template values may not hold line breaks
            })
        else:
            options["body"] = row["body"]
        if self.status_callback:
            options["status_callback"] = self.status_callback
        message = self.client.messages.create(**options)
        return str(message.sid)


class WhatsappGateway:
    def __init__(
        self, *, state_dir, private_dir, contact_file, public_base_url,
        auth_token, sender, transport=None, device="win-bddc37674d8e", dialogue=None, local=None, local_first=False,
    ):
        self.state_dir = Path(state_dir)
        self.private_dir = Path(private_dir)
        self.public_base_url = public_base_url.rstrip("/")
        self.auth_token = auth_token
        self.sender = sender
        self.transport = transport
        self.device = device
        self.dialogue = dialogue
        self.mishears = []         # words Winston gets wrong in his accent, from winston_talk.py
        self.local, self.local_first = local, local_first
        self.store = WhatsappStore(self.private_dir / "whatsapp.sqlite")
        self.phone = Phone(self, self.public_base_url)
        self.contacts = json.loads(Path(contact_file).read_text(encoding="utf-8"))
        self._install_contacts()
        with self.store.connect() as db:
            maintenance.install(db)
            db.execute("UPDATE inbound SET state='queued' WHERE state='processing'")
            db.execute("UPDATE outbox SET state='outcome_unknown' WHERE state='submitting'")
            db.execute("UPDATE lookups SET state='queued' WHERE state='running'")
            db.execute("DELETE FROM lookups WHERE state IN ('done','stopped') AND asked<?", (time.time() - 7 * 86400,))
        self._next_maintenance = 0
        self._failures = {}
        self.last_cycle = None     # set once the message loop runs
        self._lock = threading.Lock()
        self._looking = None       # the thread that is searching the web
        self._making = self._working = None      # the threads that make a tool and work something out
        self.workshop = winston_workshop.Workshop(self.private_dir / "workshop.sqlite", self._ask_claude, self._look_at_pc, self._ask_him, self._settled, self._workshop_says)
        self.fallback = winston_fallback.Fallback(self.private_dir / "workshop.sqlite", self._ask_claude, lambda row, task: self.workshop.make(row["sender"], row["role"], task), self.workshop.made,
                                                  self._start_job, self._outcome, self._ask_him, self._settled, self._workshop_says, self._suspicious, self._withdraw)

    def _install_contacts(self):
        configured = {item["role"]: item for item in self.contacts.get("contacts", [])}
        if set(configured) != {"operator", "maintainer"} or len({c["e164"] for c in configured.values()}) != 2:
            raise ValueError("Two distinct operator and maintainer contacts are required")
        with self.store.connect() as db:
            db.execute("DELETE FROM contacts WHERE role NOT IN ('operator','maintainer')")
            for role, item in configured.items():
                db.execute(
                    """INSERT INTO contacts(role,name,e164,events) VALUES(?,?,?,?)
                       ON CONFLICT(role) DO UPDATE SET name=excluded.name,e164=excluded.e164,
                       last_inbound=CASE WHEN contacts.e164=excluded.e164 THEN contacts.last_inbound ELSE 0 END,
                       events=excluded.events""",
                    (role, item["name"], item["e164"], json.dumps(item.get("events", []))),
                )
            maintenance.kept_number(self, db)
            db.commit()

    def validate_signature(self, raw_params, signature):
        if not self.auth_token:
            return False
        from twilio.request_validator import RequestValidator

        url = self.public_base_url + "/twilio/whatsapp/inbound"
        return RequestValidator(self.auth_token).validate(url, raw_params, signature or "")

    def inbound(self, raw_params, signature):
        if not self.validate_signature(raw_params, signature):
            raise ContactDenied("invalid Twilio signature")
        sid = str(raw_params.get("MessageSid") or "")
        sender = str(raw_params.get("From") or "").removeprefix("whatsapp:").strip()
        body = str(raw_params.get("Body") or "").strip()[:1600]
        if str(raw_params.get("NumMedia") or "0") != "0":
            body = "[WhatsApp attachment]"
        destination = str(raw_params.get("To") or "").removeprefix("whatsapp:")
        if not sid or not sender:
            raise ContactDenied("missing Twilio message identity")
        if destination != self.sender.removeprefix("whatsapp:"):
            raise ContactDenied("message was not sent to Winston")
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            contact = db.execute("SELECT * FROM contacts WHERE e164=?", (sender,)).fetchone()
            if not contact:
                raise ContactDenied("sender is not an enrolled Winston contact")
            existing = db.execute("SELECT 1 FROM inbound WHERE sid=?", (sid,)).fetchone()
            if existing:
                return {"ok": True, "duplicate": True, "sid": sid}
            db.execute(
                "INSERT INTO inbound(sid,sender,body,role,state,created) VALUES(?,?,?,?,?,?)",
                (sid, sender, body, contact["role"], "queued", time.time()),
            )
            db.execute("UPDATE contacts SET last_inbound=? WHERE role=?", (time.time(), contact["role"]))
            db.commit()
        return {"ok": True, "duplicate": False, "sid": sid}

    def status_callback(self, params, signature):
        # Status callbacks use a distinct public URL for signature validation.
        from twilio.request_validator import RequestValidator

        url = self.public_base_url + "/twilio/whatsapp/status"
        if not RequestValidator(self.auth_token).validate(
            url, params, signature or ""
        ):
            raise ContactDenied("invalid Twilio signature")
        sid = str(params.get("MessageSid") or "")
        status = str(params.get("MessageStatus") or "unknown")
        if not sid:
            raise ContactDenied("missing status MessageSid")
        with self.store.connect() as db:
            previous = db.execute(
                "SELECT status FROM deliveries WHERE provider_sid=?", (sid,)
            ).fetchone()
            order = {"accepted": 0, "scheduled": 0, "queued": 1, "sending": 2,
                     "sent": 3, "failed": 4, "undelivered": 4, "delivered": 5, "read": 6}
            if status not in order:
                return {"ok": True, "ignored": "unknown_status"}
            if previous and order.get(previous["status"], -1) > order[status]:
                return {"ok": True, "sid": sid, "status": previous["status"], "ignored": "out_of_order"}
            db.execute(
                """INSERT INTO deliveries(provider_sid,status,message_sid,error_code,updated)
                   VALUES(?,?,?,?,?) ON CONFLICT(provider_sid) DO UPDATE SET
                   status=excluded.status,error_code=excluded.error_code,updated=excluded.updated""",
                (sid, status, sid, str(params.get("ErrorCode") or ""), time.time()),
            )
            db.execute(
                "UPDATE outbox SET state=?, provider_sid=?, updated=? WHERE provider_sid=?",
                (status, sid, time.time(), sid),
            )
            if status in ("failed", "undelivered"):
                # A note to Nate that WhatsApp took and then could not deliver (wording not approved yet, or he hasn't written
                # for a day) is kept, and goes as plain words the next time he writes to Winston.
                db.execute("""UPDATE outbox SET state='blocked_service_window', provider_sid=NULL, attempts=attempts+1
                              WHERE provider_sid=? AND kind='maintenance' AND attempts < 3""", (sid,))
            db.commit()
        return {"ok": True, "sid": sid, "status": status}

    @staticmethod
    def _fit(text):
        text = "\n".join(" ".join(line.split()) for line in str(text or "").strip().splitlines())
        return text if len(text) <= MAX_BODY else text[:MAX_BODY - 1].rsplit(" ", 1)[0] + "…"

    @staticmethod
    def _contact(db, row):
        """Who sent it. On his phone he was let in by his fingerprint, so there is no number to look up or to switch off."""
        if row["sender"] in (APP, DESK) and row["role"] == "operator":
            return {"opted_out": 0, "e164": row["sender"]}
        return db.execute("SELECT * FROM contacts WHERE role=? AND e164=?", (row["role"], row["sender"])).fetchone()

    def _queue_reply(self, db, recipient, role, body, event="command_reply", template_sid=None, force=False):
        if recipient in (APP, DESK):         # his page, or his desk, picks it up; it never goes to Twilio
            body = re.sub(r"\bWhatsApp (job|search|request|reply)\b", r"\1", str(body or ""))
            if recipient == DESK:
                body = re.sub(r"\bText (?=cancel|status|me\b)", "Say ", body).replace(" or text cancel", " or say cancel")
            now = time.time()
            return int(db.execute("""INSERT INTO outbox(recipient,role,event,body,kind,state,created,updated)
                                     VALUES(?,?,?,?,'app','sent',?,?)""", (recipient, role, event, self._fit(body), now, now)).lastrowid)
        contact = db.execute("SELECT * FROM contacts WHERE role=?", (role,)).fetchone()
        opted_out = bool(contact and contact["opted_out"])
        in_window = bool(contact and time.time() - contact["last_inbound"] < 24 * 60 * 60)
        if opted_out and not force:
            state = "blocked_opt_out"
            kind = "suppressed"
        elif in_window:
            state = "queued"
            kind = "freeform"
        elif template_sid:
            state = "queued"
            kind = "template"
        else:
            state = "blocked_service_window"
            kind = "blocked"
        cursor = db.execute(
            """INSERT INTO outbox(recipient,role,event,body,kind,state,created,updated,content_sid)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                recipient, role, event, self._fit(body), kind, state,
                time.time(), time.time(), template_sid,
            ),
        )
        return int(cursor.lastrowid)

    def notify(self, role, event, message, template_sid=None):
        with self.store.connect() as db:
            contact = db.execute("SELECT * FROM contacts WHERE role=?", (role,)).fetchone()
            if not contact:
                return {"ok": False, "state": "contact_missing"}
            allowed = json.loads(contact["events"] or "[]")
            if event not in allowed:
                return {"ok": False, "state": "event_not_allowed"}
            outbox_id = self._queue_reply(db, contact["e164"], role, message, event, template_sid)
            state = db.execute("SELECT state FROM outbox WHERE id=?", (outbox_id,)).fetchone()["state"]
            return {"ok": True, "state": state, "outbox_id": outbox_id}

    def _conversation(self, db, row):
        return db.execute(
            "SELECT * FROM conversations WHERE sender=?", (row["sender"],)
        ).fetchone()

    @staticmethod
    def _incident_reply(state):
        if state in ("delivered", "read"):
            return "Nate has received my technical alert."
        if state == "blocked_opt_out":
            return "Nate has paused alerts, so I couldn't notify him."
        if state == "rate_limited":
            return "Nate has had several alerts from me today, so this one waits for his report."
        if state == "route_unavailable":
            return "I couldn't queue an alert to Nate because the maintenance route needs setup."
        if state in ("failed", "undelivered", "blocked_contact", "blocked_service_window", "outcome_unknown"):
            return "I couldn't confirm delivery of Nate's alert. Please contact him another way."
        return "I've queued an alert to Nate; delivery isn't confirmed yet."

    def _incident(self, db, key, recipient, category):
        return self._incident_reply(
            maintenance.record_incident(db, key, recipient, category, time.time())
        )

    def incident_followups(self):
        """Report confirmed or blocked delivery without claiming a queued alert was delivered."""
        messages = {
            "delivered": "Nate has received my technical alert.",
            "blocked_opt_out": "Nate has paused alerts, so I couldn't notify him.",
            "blocked_contact": "I couldn't notify Nate because the maintenance contact needs setup.",
            "blocked_service_window": "I couldn't send Nate's alert yet: WhatsApp needs an approved template or a new message from him.",
            "failed": "WhatsApp couldn't deliver Nate's alert. Please contact him another way.",
            "undelivered": "WhatsApp couldn't deliver Nate's alert. Please contact him another way.",
            "outcome_unknown": "I can't confirm whether Nate received my alert. Please contact him another way.",
        }
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            incidents = db.execute("SELECT * FROM technical_incidents").fetchall()
            for incident in incidents:
                if not incident["outbox_id"]:
                    maintenance.record_incident(db, incident["key"], incident["operator"],
                                                incident["category"], time.time())
                    incident = db.execute("SELECT * FROM technical_incidents WHERE key=?",
                                          (incident["key"],)).fetchone()
                if not incident["outbox_id"]:
                    continue
                alert = db.execute("SELECT state FROM outbox WHERE id=?", (incident["outbox_id"],)).fetchone()
                state = alert["state"] if alert else "blocked_contact"
                if state == "read":
                    state = "delivered"
                if state in messages and state != incident["last_notice"]:
                    self._queue_reply(db, incident["operator"], "operator", messages[state], "job_completed")
                    db.execute("UPDATE technical_incidents SET last_notice=? WHERE key=?",
                               (state, incident["key"]))

    def _preferences(self):
        """What he chose on the PC. Empty until the PC has sent it."""
        try:
            chosen = json.loads((Path(self.state_dir) / "preferences" / f"{self.device}.json").read_text(encoding="utf-8"))
            return chosen if isinstance(chosen, dict) else {}
        except (OSError, ValueError):
            return {}

    def _plan_dialogue(self):
        self._seen = None                         # the message this round is about
        if self.dialogue is None:
            with self.store.connect() as db:
                item = db.execute("SELECT sid,role,body FROM inbound WHERE state='queued' ORDER BY created,rowid LIMIT 1").fetchone()
            if item and item["role"] == "operator":
                plan = plain_ask(item["body"])
                if plan and plan[0] in ("point_at_screen", "watch_screen"):
                    return item["sid"], plan
            return None, None
        with self.store.connect() as db:
            item = db.execute("SELECT * FROM inbound WHERE state='queued' ORDER BY created,rowid LIMIT 1").fetchone()
            self._seen = item["sid"] if item else None
            if not item:
                return None, None
            saved = db.execute("SELECT plan FROM dialogue_plans WHERE sid=?", (item["sid"],)).fetchone()
            if saved:
                return item["sid"], json.loads(saved[0])
            contact = self._contact(db, item)
            body = item["body"].strip()
            if (not contact or contact["opted_out"] or maintenance.PREFIX.match(body)
                    or body.casefold() in {"stop", "opt out", "unsubscribe", "start", "opt in", "subscribe",
                                           *CANCELS, "yes", "confirm", "send it", "status"}
                    or body.startswith("[WhatsApp attachment]") or re.match(r"(?i)^yes.*send", body)):
                return None, None
            reset = db.execute("""SELECT max(created) FROM inbound WHERE sender=? AND role=? AND state='done'
                               AND lower(trim(body)) IN ('stop','opt out','unsubscribe','start','opt in','subscribe',
                                                         'cancel','stop that','cancel all','cancel everything')""", (item["sender"], item["role"])).fetchone()[0]
            since = max(time.time()-86400, reset or 0)
            history = db.execute("""SELECT speaker,body FROM (
                SELECT 'user' speaker,body,created FROM inbound
                WHERE sender=? AND role=? AND state='done' AND created>?
                UNION ALL SELECT 'assistant',body,created FROM outbox
                WHERE recipient=? AND role=? AND event='command_reply' AND created>?
                AND state IN ('sent','submitted','delivered','read')
                UNION ALL SELECT 'assistant',note,at FROM mail_reads WHERE sender=? AND role=? AND at>?
                UNION ALL SELECT 'assistant',note,at FROM records WHERE sender=? AND role=? AND at>?
                ) ORDER BY created DESC LIMIT 12""", (item["sender"], item["role"], since) * 4).fetchall()
            records = db.execute("SELECT at,detail,others FROM records WHERE sender=? AND role=? AND at>? ORDER BY at DESC LIMIT 3",
                                 (item["sender"], item["role"], since)).fetchall()
        if self.mishears and item["sender"] == DESK:
            self.dialogue.mishears = self.mishears
        self.dialogue.manner = self._preferences().get("manner_prompt", "")
        self.dialogue.about = str(self._preferences().get("about") or "")[:1200]
        before = next((r[1] for r in history if r[0] == "user"), "")
        plan = plain_ask(body) if item["role"] == "operator" else None
        plan = plan or (self._local_plan(item, body, before) if self.local_first else None)
        try:
            plan = plan or self.dialogue.plan(item["role"], [(r[0], r[1]) for r in reversed(history)], body, **({"spoken": True} if item["sender"] == DESK else {}),
                                              **({"walk": walk} if (walk := self.fallback.walking(item["sender"])) else {}))
            if plan[0] == "about_last_answer":
                plan = ("followed_up", {"text": self.dialogue.follow_up(plan[1]["question"], body, [(r[0], r[1]) for r in reversed(history)], [r["detail"] for r in records],
                                                                        spoken=item["sender"] == DESK), "others": any(r["others"] for r in records)}
                        ) if records else ("reply", {"text": "I don't have a record of what that's about. What would you like me to look at?"})
        except (OSError, ValueError, KeyError, TypeError, TimeoutError) as error:
            print("WhatsApp dialogue unavailable:", type(error).__name__, getattr(error, "code", ""), flush=True)
            plan = (None if self.local_first else self._local_plan(item, body, before)) or ("offline", {})
        # Preserve the exact request across a crash between job submission and the reply.
        with self.store.connect() as db:
            db.execute("INSERT OR IGNORE INTO dialogue_plans(sid,plan) VALUES(?,?)", (item["sid"], json.dumps(plan)))
            saved = db.execute("SELECT plan FROM dialogue_plans WHERE sid=?", (item["sid"],)).fetchone()
        return item["sid"], json.loads(saved[0]) if saved and saved[0] else None

    def _local_plan(self, item, body, before):
        """What the model on the Pi makes of a simple request, or None. It answers when Claude can't be reached, and first
        when WINSTON_LOCAL_FIRST=1, once it has shown on this Pi that it is quick enough."""
        if self.local is None or item["role"] != "operator":
            return None
        try:
            chosen = winston_brain.Brain(LOCAL_TOOLS, self.local, summaries=False).plan(body, before)
        except Exception as error:
            print("WhatsApp local model failed:", type(error).__name__, flush=True)
            return None
        if chosen["do"] == "tool":
            return chosen["tool"], chosen["inputs"]
        return ("reply", {"text": chosen["question"]}) if chosen["do"] == "ask" else None

    # ---- the request being tracked, and whether his PC is there to do it
    def _job(self, conversation):
        """The tracked job, or None when there is none or its record is gone."""
        if not conversation or not conversation["job_id"]:
            return None
        try:
            return job_status(str(self.state_dir), conversation["job_id"])
        except JobToolError:
            return None

    def _pc_away(self):
        seen = device_last_seen(str(self.state_dir), self.device)
        return not seen or time.time() - seen > PC_AWAY_SECONDS

    @staticmethod
    def _about(job):
        """A request in a few words, for "I’ve saved the ..."."""
        kind, params = job["kind"], job.get("params") or {}
        if kind in ("doc_search", "filepath_search"):
            return f"search for “{str(params.get('query') or params.get('description') or '')[:80]}”"
        if kind == "email_write":
            to = re.sub(r"\s*<[^>]*>", "", str(params.get("to") or "")).strip()[:80]
            return f"email to {to}" if to else "email you told me to send"
        if kind == "azores_financials_draft":
            return "Azores Unit 3 draft for " + ", ".join(map(str, params.get("years") or []))
        if kind in READING:
            return "look at your calendar" if kind == "calendar" else "look in your inbox"
        if kind == "screen_observe":
            return "look at your screen"
        if kind == "pdf_sign":
            return "document for your signature"
        if kind in ("pc_check", "print_file"):
            return "check of your PC" if kind == "pc_check" else f"printing of “{str(params.get('query') or '')[:80]}”"
        return "change you asked for" if kind == "preference_change" else kind.replace("_", " ")

    @staticmethod
    def _save(db, sender, role, job_id, state):
        db.execute("INSERT OR IGNORE INTO saved_requests(job_id,sender,role,state,asked) VALUES(?,?,?,?,?)",
                   (job_id, sender, role, state, time.time()))
        db.execute("DELETE FROM saved_requests WHERE state IN ('done','sent') AND finished<?", (time.time() - 7 * 86400,))

    def _set_down(self, db, conversation):
        """Another request is about to take this one's place as the last thing he asked. Keep it, so he still hears how it ended."""
        if conversation and conversation["stage"] == "queued" and self._job(conversation):
            self._save(db, conversation["sender"], conversation["role"], conversation["job_id"],
                       "waiting" if self._pc_away() else "started")

    def _track(self, db, sender, role, job_id):
        """This is now the last thing he asked. With his PC off, it is also saved until the PC is back."""
        current = db.execute("SELECT * FROM conversations WHERE sender=?", (sender,)).fetchone()
        if current and current["job_id"] != job_id:
            self._set_down(db, current)
        db.execute("""INSERT INTO conversations(sender,role,stage,job_id,updated) VALUES(?,?,'queued',?,?)
                   ON CONFLICT(sender) DO UPDATE SET stage='queued',job_id=excluded.job_id,updated=excluded.updated""",
                   (sender, role, job_id, time.time()))
        if self._pc_away():
            self._save(db, sender, role, job_id, "waiting")

    def _open(self, db, sender):
        """His unfinished requests, oldest first: the saved ones and the last one he asked."""
        ids = [row[0] for row in db.execute("""SELECT job_id FROM saved_requests WHERE sender=? AND state IN ('waiting','started')
                                            ORDER BY asked,rowid""", (sender,))]
        last = db.execute("SELECT job_id FROM conversations WHERE sender=? AND stage='queued' AND job_id IS NOT NULL", (sender,)).fetchone()
        ids += [last[0]] if last and last[0] not in ids else []
        jobs = [self._job({"job_id": job_id}) for job_id in ids]
        return [job for job in jobs if job and job["state"] not in FINISHED and not job.get("stop_requested")]

    def _list(self, jobs):
        return "; ".join(self._about(job) for job in jobs)

    def _status_reply(self, db, item, conversation):
        if db.execute("SELECT 1 FROM lookups WHERE sender=? AND state IN ('queued','running')", (item["sender"],)).fetchone():
            return "I’m looking something up on the web for you. " + self._work_reply(db, item, conversation).removeprefix("I’m here. ").removesuffix(" What would you like me to find?")
        if making := self.fallback.busy(item["sender"]) or self.workshop.busy(item["sender"]):
            return making + " " + self._work_reply(db, item, conversation).removeprefix("I’m here. ").removesuffix(" What would you like me to find?")
        return self._work_reply(db, item, conversation)

    def _work_reply(self, db, item, conversation):
        jobs = self._open(db, item["sender"])
        if len(jobs) > 1 and self._pc_away():
            return (f"Your PC looks off or asleep. I’ve saved {len(jobs)} requests and start on them when it’s back: {self._list(jobs)}. "
                    "Text cancel to drop the last one, or cancel all.")
        if len(jobs) > 1:
            return f"I’m working through {len(jobs)} requests: {self._list(jobs)}."
        away = " Your PC looks off or asleep." if self._pc_away() else ""
        if not conversation or not conversation["job_id"]:
            return "I’m here. There’s no WhatsApp job in progress." + (away or " What would you like me to find?")
        current = self._job(conversation)
        if current is None:
            return LOST
        kind, state = current["kind"].replace("_", " "), current["state"].replace("_", " ")
        if away and current["state"] not in FINISHED:
            return f"Your {kind} is {state}.{away} I’ll carry on when it’s back, or text cancel to drop it."
        return f"Your {kind} is {state}."

    def _still_busy(self, db, conversation):
        """What to say when an earlier request is in the way, or nothing when he can ask something new.
        With his PC off, or still working through what was saved, requests are simply added to the list."""
        waiting = self._open(db, conversation["sender"]) if conversation else []
        if len(waiting) >= MOST_SAVED:
            return f"I already have {len(waiting)} requests waiting for your PC. Text cancel to drop the last one, or cancel all."
        if waiting and (self._pc_away() or db.execute("SELECT 1 FROM saved_requests WHERE sender=? AND state IN ('waiting','started')",
                                                      (conversation["sender"],)).fetchone()):
            return ""
        current = self._job(conversation) if conversation and conversation["stage"] == "queued" else None
        if current is None or current["state"] in FINISHED:
            return ""
        if time.time() - conversation["updated"] > STUCK_SECONDS:
            return ""
        if conversation["sender"] == DESK:
            return "I’m still busy with the last thing you asked. Ask me again once you’ve heard my answer."
        return "I’m still tracking your last request. Text status to check it."

    def _drop(self, db, sender, job_id):
        db.execute("DELETE FROM saved_requests WHERE job_id=?", (job_id,))
        db.execute("DELETE FROM conversations WHERE sender=? AND job_id=?", (sender, job_id))

    def _cancel(self, db, item, conversation, everything=False):
        sender, jobs, away = item["sender"], self._open(db, item["sender"]), self._pc_away()
        if asked := db.execute("SELECT * FROM awaiting_yes WHERE sender=? ORDER BY asked DESC", (sender,)).fetchall():
            for row in asked if everything else asked[:1]:
                self._withdraw(row["approval"])
                db.execute("DELETE FROM awaiting_yes WHERE approval=?", (row["approval"],))
            if not (everything and jobs):
                return "Cancelled. You don’t have to answer the question on your PC."
        if everything and jobs:
            busy = False
            for job in jobs:
                if request_stop(str(self.state_dir), job["job_id"]) == "asked" and not away:
                    busy = True                     # it says itself when it has stopped
                else:
                    self._drop(db, sender, job["job_id"])
            return ("Cancelled." if len(jobs) == 1 else f"Cancelled all {len(jobs)}.") + (
                " Your PC is busy with one, which stops at its next step." if busy else "")
        if not conversation and not jobs:
            return "There is no pending WhatsApp request to cancel."
        asking = conversation and not conversation["job_id"]                  # only "which year?" is open
        current = None if asking else jobs[-1] if jobs else self._job(conversation)
        outcome = "withdrawn" if current is None else request_stop(str(self.state_dir), current["job_id"])
        if outcome in ("withdrawn", "unknown") or (outcome == "asked" and away):
            if current is None:
                db.execute("DELETE FROM conversations WHERE sender=?", (sender,))
            else:
                self._drop(db, sender, current["job_id"])
            rest = self._open(db, sender)
            left = ("" if not rest else f" I still have the {self._about(rest[-1])} saved. Text cancel again to drop that too." if len(rest) == 1
                    else f" I still have {len(rest)} others saved. Text cancel again to drop the next one, or cancel all.")
            if outcome == "asked":
                return "Cancelled. Your PC had started on it before it went off, and it won’t carry on when it’s back." + left
            return "Cancelled. It hadn’t reached your PC." + left
        if outcome == "finished" or current["state"] in FINISHED:
            return "There’s nothing to cancel. Your last request has finished."
        return ("Stopping. Your PC has that one, so it finishes the step it is on and then stops. "
                "I’ll tell you what was done before it stopped.")

    def _execute_dialogue(self, db, item, conversation, plan):
        name, args = plan
        if name == "get_status":
            return self._status_reply(db, item, conversation if item["role"] == "operator" else None)
        if name == "get_help":
            topic = args["topic"]
            if item["role"] == "operator" and re.search(r"(?i)\b(file|files|report|search|here|whatsapp)\b", topic):
                return ("Tell me which file to look for, for example ‘Find the 2023 Azores report’. "
                        "I can search your approved PC folder and report matches here. I can also prepare "
                        "an unsent Azores Unit 3 draft. You review sends in Winston on your PC.")
            return knowledge_module().explain(topic, RELEASE_TOOLS, channel="whatsapp", role=item["role"])["answer"]
        if name == "reply":
            return args["text"]
        if name == "followed_up":                 # Winston's own step, never one the model can name: the answer was made without any tools
            if args["others"]:                    # it may repeat other people's words, so it counts as reading to him
                db.execute("INSERT INTO mail_reads(sender,role,at,note) VALUES(?,?,?,?)", (item["sender"], item["role"], time.time(),
                                                                                         "[Winston read him more about what he was told before.]"))
            return args["text"]
        if name == "get_results" and item["role"] == "operator":
            if not conversation or not conversation["job_id"]:
                return "There’s no tracked WhatsApp search yet. Which document would you like me to find?"
            current = self._job(conversation)
            if current is None:
                return LOST
            if current["kind"] in ("doc_search", "filepath_search") and current["state"] in ("completed", "partial"):
                return self._search_result(current)
            if current["kind"] == "screen_observe" and current["state"] in FINISHED:
                return "I’ve finished that look. Say “look at my screen” and I’ll take a fresh one."
            return f"Your last {current['kind'].replace('_', ' ')} is {current['state']}."
        if name == "offline":
            # One alert an hour: every message during an outage would otherwise text Nate again.
            alert = self._incident(db, time.strftime("technical-dialogue/%Y%m%d%H", time.gmtime()), item["sender"],
                                   "the conversation service is unavailable") if item["role"] == "operator" else ""
            return ("My conversation service is temporarily unavailable. You can still text status or cancel. "
                    + alert)
        if name == "check_pc":                    # it only looks, so Nate may ask for it too
            try:
                result = submit_call(str(self.state_dir), self.device, "pc_check", {"what": args["what"][:300]}, request_id="whatsapp-" + item["sid"])
            except JobToolError:
                return "I couldn’t ask the PC just now."
            self._track(db, item["sender"], item["role"], result["job_id"])
            return self._saved_reply("check") if self._pc_away() else "I’m checking the PC now."
        if item["role"] != "operator" or name not in {"print_document", "work_it_out", "answer_step", "keep_that_tool", "search_files", "prepare_azores_draft", "change_preference", "sign_document",
                                                      "write_email", "send_last_draft", "look_up_online", "read_email", "read_calendar", "open_meeting_link", "look_at_screen", "point_at_screen", "watch_screen"}:
            return "That action is unavailable on this WhatsApp channel."
        if name in ("point_at_screen", "watch_screen") and refuses_screen_action(item["body"]):
            return "All right, I won't do that."
        # Checked here in code, whatever the model made of it: an email or invitation that was read to him can't set anything going.
        if name in ACTS and not his_own_ask(name, item["body"]) and db.execute(
                "SELECT 1 FROM mail_reads WHERE sender=? AND at>?", (item["sender"], time.time() - AFTER_READING)).fetchone():
            return NOT_HIS_ASK
        if name == "send_last_draft":
            return self._send_last(db, item, conversation)
        if name == "look_up_online":
            if re.search(r"\[(?:email|number|key)", args["question"]):
                return "That has a private address or number in it, so I haven’t sent it to the web. Please ask me again without it."
            db.execute("INSERT OR IGNORE INTO lookups(sid,sender,role,question,state,asked) VALUES(?,?,?,?,'queued',?)",
                       (item["sid"], item["sender"], item["role"], args["question"], time.time()))
            if item["sender"] == DESK and not self._pc_away():       # asked aloud at his desk: the page opens beside what he hears
                try:
                    submit_call(str(self.state_dir), self.device, "lookup_show", {"question": args["question"][:300]}, request_id="lookup-" + item["sid"])
                except JobToolError:
                    pass                                      # he still gets the spoken answer
            return "I’m looking that up now. It can take up to a minute."
        if name == "work_it_out":
            if self.workshop.kept(args["task"]):
                return self.workshop.add(item["sender"], item["role"], args["task"])
            return self.fallback.add(item["sender"], item["role"], args["task"])
        if name == "answer_step":
            return "Thank you, one moment." if self.fallback.answer(item["sender"], minimize(item["body"])) else "We’ve finished with that one. What would you like to do?"
        if name == "keep_that_tool":
            return self.workshop.keep(item["sender"])
        if busy := self._still_busy(db, conversation):
            return busy
        root = os.environ.get("WINSTON_WHATSAPP_ROOT", "work-documents")
        if name == "search_files":
            root = os.environ.get("WINSTON_WHATSAPP_SEARCH_ROOT", root)
            kind = os.environ.get("WINSTON_WHATSAPP_SEARCH_TOOL", "doc_search")
            if kind not in ("doc_search", "filepath_search"):
                alert = self._incident(db, "technical-submit/" + item["sid"], item["sender"],
                                       "the file search route is misconfigured")
                return "My file search route needs setup. " + alert
            params = {"folder": root, "query" if kind == "filepath_search" else "description": args["query"]}
            label = "search for “" + args["query"] + "”"
        elif name == "read_email":
            kind, label = "outlook_read", "look in your inbox"
            params = {key: args[key][:120] for key in ("sender", "subject", "when", "unread", "want")}
            if str(args.get("mailbox") or "main").strip().casefold() not in ("", "main"):
                params["mailbox"] = str(args["mailbox"])[:80]
                label = "look in that mailbox"
        elif name in ("read_calendar", "open_meeting_link"):
            kind, label = "calendar", "look at your calendar"
            params = {"want": "join", "which": args["which"][:120]} if name == "open_meeting_link" else {"when": args["when"][:40], "want": args["want"][:40]}
            asked = str(args.get("calendar") or "all").strip()
            if asked.casefold() in ("", "all", "any", "every", "his"):           # one he named is never answered from another
                other = re.search(r"(?i)\b(proton|fuzio|google|gmail|icloud)\b[^.?!]*\bcalend[ae]r", item["body"])
                asked = other[1] if other else ""
            if asked and name == "read_calendar":
                params["calendar"] = asked[:80]
        elif name == "look_at_screen":
            kind, label = "screen_observe", "look at your screen"
            params = {"question": args["question"][:900]}
        elif name == "point_at_screen":
            kind, label = "screen_point", "show you where"
            params = {"question": args["question"][:500]}
        elif name == "watch_screen":
            kind, label = "screen_watch", "watch your screen for 10 seconds"
            params = {"question": args["question"][:900], "duration": 10}
        elif name == "sign_document":
            # His own word "sign" and his own naming of the document, checked here whatever the model made of it. A bare "yes",
            # "do as it says", or a name that only an email or a document gave, signs nothing. So does this: it only opens the
            # page on his PC, where he sees the place and gives his fingerprint.
            said = item["body"].casefold()
            if not asks_to_sign(args["document"], item["body"]):
                return "I only get a document ready for your signature when you ask me yourself and name it, like “sign the lease for unit 4”."
            # A date goes beside it only when he says so himself.
            kind, label = "pdf_sign", "getting that ready to sign"
            params = {"document": str(args["document"])[:200], **({"date": True} if re.search(r"\b(?:date|dated)\b", said) else {})}
        elif name == "print_document":
            # Only he can say that a long one may be printed whole; the model can't decide that for him.
            whole = bool(re.search(r"(?i)\bprint (?:all|the whole|every|everything)\b", item["body"]))
            kind, params, label = "print_file", {"query": args["query"], **({"everything": True} if whole else {})}, "printing"
        elif name == "change_preference":
            # In his own words, not a rewording of them: the PC works out which setting he means.
            said = item["body"].strip()
            kind, params, label = "preference_change", {"request": said if len(said) <= 300 and len(said.split()) > 2 else args["request"]}, "change"
        elif name == "write_email":
            # Only his own word decides between draft and send, never the model's. When it isn't clear, it's a draft.
            before = [] if re.search(r"(?i)\be?-?mail|\bdraft|\bsend", item["body"]) else self._said_before(db, item)
            said = [item["body"], *before]
            whole = {key: restore(args[key], "\n".join(said)) for key in ("to", "subject", "message")}
            if None in whole.values():
                return "I lost track of an address or number there. Please send me the whole email request again in one message."
            addresses = re.findall(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "\n".join(said))
            if "@" not in whole["to"] and len(set(addresses)) == 1 and not re.search(r"(?i),|\band\b", whole["to"]):
                whole["to"] += f" <{addresses[0]}>"
            if (found := self._found(db, item, conversation)) and mailwords.that_file(item["body"]):
                return self._email(db, item, said[:1], "I'm writing it with that file attached. I'll tell you which file and who it's for, and it won't go until you say “send it”.",
                                   found=found, **whole)
            send = next(filter(None, map(mailwords.wish, said)), "") == "send"
            return self._email(db, item, said, (
                "I’m writing it and sending it now. I’ll tell you when it’s gone." if send and mailwords.names_them(whole["to"], said)
                else next(filter(None, map(mailwords.held, said)), "") if "send" in item["body"].casefold() and any(map(mailwords.held, said))
                else "I’m writing it now. It won’t be sent until you say “send it”."),
                sends=send and mailwords.names_them(whole["to"], said), **whole)
        else:
            year = args["year"]
            # The year and the word "draft" must come from Craige himself, but they may be split across
            # his last two messages: "Draft the Azores report" ... "Which year?" ... "2022".
            said = [item["body"], *self._said_before(db, item)]
            wish = next(filter(None, map(mailwords.wish, said)), "")
            if not (re.fullmatch(r"(19|20)\d{2}", year)
                    and any(re.search(rf"(?<!\d){year}(?!\d)", text) for text in said)
                    and wish):
                return "To prepare that email, tell me “Draft the Azores Unit 3 report for” and the year. Say “Send” instead when you want it to go."
            kind = "azores_financials_draft"
            params = {"building": "Azores", "unit": "3", "years": [int(year)], "root_id": root}
            label = f"Azores Unit 3 draft for {year}"
        if RELEASE_TOOLS[kind]["approval"] == "ask":
            if self._pc_away():                      # the question would run out long before he is back at it
                return f"Your PC looks off or asleep, so I can’t {label} now. Ask me again when it’s on."
            if db.execute("SELECT 1 FROM awaiting_yes WHERE sender=? AND label=?", (item["sender"], label)).fetchone():
                return "I’m still waiting for your yes on your PC."
        try:
            result = submit_call(str(self.state_dir), self.device, kind, params, request_id="whatsapp-" + item["sid"],
                                 origin="craige" if self._his_own(db, item, name) else "")
        except JobToolError:
            alert = self._incident(db, "technical-submit/" + item["sid"], item["sender"],
                                   "a PC request could not be queued")
            return "I couldn’t queue that request. Check the enrolled PC and its approved documents folder in Winston. " + alert
        if result.get("ok") and result.get("approval_id") and not result.get("job_id"):      # not refused: it waits for his yes
            db.execute("INSERT OR IGNORE INTO awaiting_yes(approval,sender,role,label,asked) VALUES(?,?,?,?,?)",
                       (result["approval_id"], item["sender"], item["role"], label, time.time()))
            return ("I’ll take one look at your screen. If your PC asks first, say yes there." if kind == "screen_observe"
                    else f"I can {label}. Say yes on your PC first.")
        if not result.get("ok") or not result.get("job_id"):
            alert = self._incident(db, "technical-submit/" + item["sid"], item["sender"],
                                   "a PC request was not accepted")
            return "The PC tool didn’t accept that request. " + alert
        self._track(db, item["sender"], item["role"], result["job_id"])
        if self._pc_away():
            return self._saved_reply(label, " It won’t be sent until you say “send it”." if kind == "azores_financials_draft" else "")
        if kind == "azores_financials_draft":
            return "I’m getting that email ready. I’ll tell you who it’s for, and it won’t be sent until you say “send it”."
        if kind in READING:
            return "I’m opening that meeting on your PC." if params.get("want") == "join" else "One moment, I’m looking." if kind == "calendar" else "One moment, I’m fetching that from your inbox."
        if item["sender"] == DESK and name == "search_files":
            return "One moment, I’m looking."
        return f"I’ve queued the {label} on your PC. I’ll let you know when it finishes."

    @staticmethod
    def _his_own(db, item, name):
        """Whether Craige asked for this himself, in words of his own: his WhatsApp number, a line typed at his PC, or a voice the desk
        unit recognised as his. Always his own plain words, also when nothing was read to him. Anything unsure is not."""
        if item["role"] != "operator" or not his_own_ask(name, item["body"]):
            return False
        if item["sender"] != DESK:
            return True
        known = db.execute("SELECT him FROM desk_lines WHERE sid=?", (item["sid"],)).fetchone()
        return bool(known and known[0])

    @staticmethod
    def _saved_reply(label, more=""):
        return f"Your PC looks off or asleep, so I’ve saved the {label}. I’ll start on it as soon as the PC is back.{more}"

    @staticmethod
    def _said_before(db, item):
        """His previous message, when it was in the last ten minutes: the answer to "Which year?" belongs to it."""
        return [row[0] for row in db.execute(
            """SELECT body FROM inbound WHERE sender=? AND role=? AND state='done' AND created>?
               ORDER BY created DESC LIMIT 1""", (item["sender"], item["role"], time.time() - 600)).fetchall()]

    def _drafted(self, conversation):
        current = self._job(conversation)
        return bool(current) and current["kind"] in ("email_write", "azores_financials_draft")

    def _drafts(self, db, sender, conversation):
        """Finished, unsent drafts he may mean by "send it", newest last. Several can be ready at once after his PC was off."""
        ready = lambda job: (job and job["kind"] in ("email_write", "azores_financials_draft") and job["state"] in FINISHED
                             and (job.get("result") or {}).get("draft_file") and not (job.get("result") or {}).get("sent"))
        last = self._job(conversation)
        # Next to a draft he was just told about, only others from about the same time are in question.
        since = conversation["updated"] - 3600 if ready(last) else time.time() - 86400
        ids = [row[0] for row in db.execute("SELECT job_id FROM saved_requests WHERE sender=? AND state='done' AND finished>? ORDER BY asked,rowid",
                                            (sender, since))]
        ids = [job_id for job_id in ids if not last or job_id != last["job_id"]] + ([last["job_id"]] if last else [])
        return [job for job in map(lambda job_id: self._job({"job_id": job_id}), ids) if ready(job)]

    def _email(self, db, item, words, reply, sends=False, **email):
        """Queue it with his own words. The sender was checked when the message came in; the PC reads the words again before sending."""
        channel = "app" if item["sender"] == APP else "whatsapp"
        if item["sender"] == DESK:
            known = db.execute("SELECT him FROM desk_lines WHERE sid=?", (item["sid"],)).fetchone()
            channel = "his voice" if known and known[0] else "unknown voice"           # the PC sends only for a channel it trusts
            if channel != "his voice" and sends:
                if email.get("from_job"):
                    return "I’m not certain that was you, so I haven’t sent it. Type “send it” to me on your PC, or tell me on WhatsApp."
                reply = "I’m not certain that was your voice, so I’ll only draft it. Say “send it” on your PC or on WhatsApp and it goes."
        try:
            job = submit_email(str(self.state_dir), self.device, words, channel, item["created"], request_id="whatsapp-" + item["sid"], **email)
        except JobToolError as problem:
            return str(problem)
        self._track(db, item["sender"], item["role"], job["job_id"])
        if not self._pc_away():
            return reply
        return self._saved_reply(self._about({"kind": "email_write", "params": email}), (
            " Then it goes. If that’s more than 12 hours from now, I’ll keep it as a draft and ask you first." if sends
            else " It won’t be sent until you say “send it”."))

    def _send_last(self, db, item, conversation):
        """"Send it": he has been told who the draft is for and what it's about, so this is his yes."""
        current, drafts = self._job(conversation), self._drafts(db, item["sender"], conversation)
        if len(drafts) > 1:
            said = set(re.findall(r"\w+", item["body"].casefold())) - {"send", "it", "to", "the", "one", "email", "mail", "and", "please", "yes"}
            who = lambda job: f"{(job.get('params') or {}).get('to') or ''} {(job.get('result') or {}).get('recipient') or ''}"
            named = [job for job in drafts if said & set(re.findall(r"\w+", who(job).split("@")[0].casefold()))]
            if len(named) != 1:
                return (f"I have {len(drafts)} drafts ready: {self._list(drafts)}. Which one? Tell me “send it to” and the name.")
            current = named[0]
        elif drafts:
            current = drafts[0]
        if current is None or not (drafts or self._drafted(conversation)):
            return "I don’t have a draft waiting here. Tell me “send an email to” someone and what to say, and it goes."
        if current["state"] not in FINISHED:
            return "I’m still busy with it. Tell me “send it” again when it’s done."
        if (current.get("result") or {}).get("sent"):
            return "That one has already gone. Please look in Outlook before sending it again."
        if not (current.get("result") or {}).get("draft_file"):
            return "There’s no finished draft to send. Please ask me to write it again."
        if mailwords.wish(item["body"]) != "send":
            return "Say “send it” and it goes."
        db.execute("UPDATE saved_requests SET state='sent' WHERE job_id=?", (current["job_id"],))
        return self._email(db, item, [item["body"]], "Sending it now. I’ll tell you when it’s gone.", sends=True, from_job=current["job_id"])

    def process_one(self):
        with self._lock:
            try:
                return self._process_one()
            except sqlite3.Error:
                raise                      # the database is busy or full; the message is not to blame
            except Exception as error:
                self._set_aside(error)
                return True

    def _set_aside(self, error):
        """A message that can't be handled gets three tries, then an apology, so the next ones still get through."""
        print("WhatsApp message failed:", type(error).__name__, flush=True)
        with self.store.connect() as db:
            item = db.execute("SELECT * FROM inbound WHERE state='queued' ORDER BY created,rowid LIMIT 1").fetchone()
            if not item:
                return
            count = self._failures[item["sid"]] = self._failures.get(item["sid"], 0) + 1
            if count < 3:
                return
            self._failures.pop(item["sid"])
            db.execute("UPDATE inbound SET state='failed' WHERE sid=?", (item["sid"],))
            db.execute("DELETE FROM dialogue_plans WHERE sid=?", (item["sid"],))
            alert = self._incident(db, "technical-message/" + item["sid"], item["sender"],
                                   "a message could not be handled") if item["role"] == "operator" else ""
            self._queue_reply(db, item["sender"], item["role"], "Something went wrong with that message, so I didn’t act on it. "
                              "Please try it another way. " + alert)

    def _process_one(self):
        # HTTP runs outside SQLite's write transaction so inbound webhooks can still be acknowledged.
        planned_sid, plan = self._plan_dialogue()
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            item = db.execute(
                "SELECT * FROM inbound WHERE state='queued' ORDER BY created,rowid LIMIT 1"
            ).fetchone()
            if not item or (self.dialogue is not None and item["sid"] != self._seen):
                return False                      # nothing, or it came in after Claude was asked: the next round takes it properly
            contact = self._contact(db, item)
            if not contact:
                db.execute("UPDATE inbound SET state='blocked_contact' WHERE sid=?", (item["sid"],))
                return True
            lower = item["body"].strip().casefold()
            conversation = self._conversation(db, item)
            force_reply = False
            if lower in ("stop", "opt out", "unsubscribe"):
                db.execute("UPDATE contacts SET opted_out=1 WHERE role=?", (item["role"],))
                reply = "Winston notifications are off. Text START to opt back in."
                force_reply = True
            elif lower in ("start", "opt in", "subscribe"):
                db.execute("UPDATE contacts SET opted_out=0,last_inbound=? WHERE role=?",
                           (time.time(), item["role"]))
                reply = "Winston WhatsApp replies are on again."
            elif contact["opted_out"]:
                db.execute("UPDATE inbound SET state='blocked_opt_out' WHERE sid=?", (item["sid"],))
                return True
            elif item["body"] == "[WhatsApp attachment]":
                reply = ("I can’t open voice notes, photos or documents here yet. Please type your request. "
                         "If you added words to it, send them again as their own message.")
            elif maintenance.PREFIX.match(item["body"].strip()):
                if item["role"] != "operator":
                    reply = "Only Craige’s operator contact can submit a note to Nate."
                else:
                    note = maintenance.PREFIX.sub("", item["body"].strip(), count=1)
                    reply = maintenance.record_feedback(db, "whatsapp/" + item["sid"], note, time.time())
            elif planned_sid == item["sid"] and plan is not None:
                reply = self._execute_dialogue(db, item, conversation, plan)
            elif planned_sid is not None:
                return False
            elif knowledge_module().help_request(lower):
                reply = knowledge_module().explain(lower, RELEASE_TOOLS, channel="whatsapp", role=item["role"])["answer"]
            elif item["role"] != "operator":
                reply = "Your maintenance channel is available for Winston feedback and service reports."
            elif lower == "status":
                reply = self._status_reply(db, item, conversation)
            elif lower in CANCELS and any([self.fallback.stop(item["sender"]), self.workshop.stop(item["sender"])]):
                reply = "Stopped. I’ve left that."
            elif lower in CANCELS and db.execute("UPDATE lookups SET state='stopped' WHERE sender=? AND state IN ('queued','running')",
                                                 (item["sender"],)).rowcount:
                reply = "I’ve stopped looking that up."
                if lower in CANCELS[2:] and (conversation or db.execute("SELECT 1 FROM saved_requests WHERE sender=? AND state<>'done'", (item["sender"],)).fetchone()):
                    reply += " " + self._cancel(db, item, conversation, everything=True)
            elif lower in CANCELS:
                reply = self._cancel(db, item, conversation, everything=lower in CANCELS[2:])
            elif "azores" in lower and "report" in lower and (busy := self._still_busy(db, conversation)):
                reply = busy
            elif "azores" in lower and "report" in lower:
                self._set_down(db, conversation)
                db.execute(
                    """INSERT INTO conversations(sender,role,stage,job_id,updated)
                       VALUES(?,?,?,NULL,?) ON CONFLICT(sender) DO UPDATE SET
                       stage=excluded.stage,job_id=NULL,updated=excluded.updated""",
                    (item["sender"], item["role"], "awaiting_year", time.time()),
                )
                reply = "Which year should I use? The file folder has more than one."
            elif ((asked := re.fullmatch(r"(?:only )?((?:19|20)\d{2})(?: only)?[.!]?", lower))
                  and conversation and conversation["stage"] == "awaiting_year"):
                request_id = "whatsapp-" + item["sid"]
                try:
                    result = submit_call(str(self.state_dir), self.device, "azores_financials_draft",
                                         {"building": "Azores", "unit": "3", "years": [int(asked[1])],
                                          "root_id": os.environ.get("WINSTON_WHATSAPP_ROOT", "work-documents")},
                                         request_id=request_id)
                except JobToolError:
                    alert = self._incident(db, "technical-submit/" + item["sid"], item["sender"],
                                           "a report request could not be queued")
                    reply = "I could not queue the report. Check the enrolled PC and its approved documents folder in Winston. " + alert
                else:
                    self._track(db, item["sender"], item["role"], result["job_id"])
                    reply = self._saved_reply(f"Azores Unit 3 draft for {asked[1]}", " Sending it needs your review in Winston.") if self._pc_away() else f"I queued the {asked[1]} report. I’ll send the outcome when your PC finishes. Sending email requires review in Winston."
            elif mailwords.send_last(lower) and (self._drafted(conversation) or self._drafts(db, item["sender"], conversation)):
                reply = self._send_last(db, item, conversation)
            elif lower in ("yes", "confirm", "send it") or (
                lower.startswith("yes") and "send" in lower
            ):
                reply = "Press Yes on the question itself, here on this page." if item["sender"] == APP and self.phone.needs() else (
                    "There's nothing waiting for a yes just now." if item["sender"] == APP else
                    "A bare WhatsApp reply cannot approve a send. Open the exact preview in Winston "
                    "and confirm the sender, recipient, body and attachment there."
                )
            else:
                reply = (
                    "I did not match that to a supported remote command. Try 'find the Azores report', "
                    "'status' or 'cancel'."
                )
            db.execute("UPDATE inbound SET state='done' WHERE sid=?", (item["sid"],))
            db.execute("DELETE FROM dialogue_plans WHERE sid=?", (item["sid"],))
            # An answer about something he was told may repeat other people's words, so it stays out of what the next plan is made from.
            self._queue_reply(db, item["sender"], item["role"], reply, "opt_out_ack" if force_reply else
                              "job_completed" if planned_sid == item["sid"] and plan and plan[0] == "followed_up" else "command_reply", force=force_reply)
            return True

    WHERE = {"calendar": "the main calendar of the Microsoft mailbox connected on his PC. No shared or other calendars were checked",
             "screen_observe": "one picture of his PC's screen, taken when he said yes",
             "doc_search": "the documents folder on his PC", "filepath_search": "the file index on his PC", "pc_check": "his PC itself",
             "lookup": "the public web"}

    def _record(self, db, sender, role, kind, asked, state, told, where="", others=True):
        """Keep what was asked, where Winston looked, how it ended and what he said. The short note that goes with later messages
        has only Winston's own words in it; the rest is used only by follow_up, which carries no tools."""
        at, what = time.time(), {"outlook_read": "email look", "calendar": "calendar look", "screen_observe": "look at his screen", "lookup": "web search"}.get(kind, kind.replace("_", " "))
        where = where or self.WHERE.get(kind, "")
        clock = time.strftime("%H:%M", time.localtime(at))
        note = f"[Winston's record: {what}, {state} at {clock}, and he was told the result.]"
        detail = f"What: {what}\nHe asked for: {asked[:500]}\nWhere: {where or 'not recorded'}\nWhen: {clock}\nEnded: {state}\nWhat he was told: {told[:2500]}"
        db.execute("INSERT INTO records(sender,role,at,note,detail,others) VALUES(?,?,?,?,?,?)", (sender, role, at, note, detail, int(others)))
        db.execute("DELETE FROM records WHERE at<?", (at - 86400,))

    @staticmethod
    def _found(db, item, conversation):
        """The search "that file" can mean: his last one that found something, for fifty minutes."""
        row = db.execute("SELECT job_id FROM found_files WHERE sender=? AND at>?", (item["sender"], time.time() - 3000)).fetchone()
        return row[0] if row else ""

    def _record_job(self, db, conversation, message):
        job = self._job(conversation)
        if not job:
            return
        if job["kind"] in ("doc_search", "filepath_search") and (job.get("result") or {}).get("candidates"):
            db.execute("INSERT OR REPLACE INTO found_files(sender,job_id,at) VALUES(?,?,?)", (conversation["sender"], conversation["job_id"], time.time()))
        params = {k: v for k, v in (job.get("params") or {}).items() if not k.startswith("_") and v not in ("", None, [])}
        mailbox = {"fuzio": "the inbox of the fuzio.co.za mailbox", "proton": "the inbox of the Proton mailbox"}.get(str(params.get("mailbox")), "the inbox of the main Microsoft mailbox connected on his PC")
        where = str((job.get("result") or {}).get("looked_in") or "")[:200] or (mailbox if job["kind"] == "outlook_read" else "")
        self._record(db, conversation["sender"], conversation["role"], job["kind"], json.dumps(params, ensure_ascii=False), job["state"], message, where)

    @staticmethod
    def _search_result(status):
        result = status.get("result") or {}
        candidates = result.get("candidates") or []

        def where(c):
            parts = [p for p in str(c.get("path") or c.get("ref") or "").replace("\\", "/").split("/") if p]
            return parts[-1][:100] + (f", in {parts[-2][:60]}" if len(parts) > 1 else "") if parts else "a file"
        params = status.get("params") or {}
        wanted = str(params.get("query") or params.get("description") or "that")[:80]
        unsure = status["state"] == "partial" or (result.get("coverage") or {}).get("complete") is False
        if not candidates:
            return f"I didn't find a file like “{wanted}” on your PC. Try a word that's in its name, or who it's from." + (
                " Some files could not be checked, so it may still be there." if unsure else "")
        best = next((c for c in candidates if result.get("best") and c.get("ref") == result["best"]), candidates[0] if len(candidates) == 1 else None)
        if best:
            others = len(candidates) - 1
            return f"I found {where(best)}." + (f" {others} other{'' if others == 1 else 's'} came close." if others else "")\
                + (" Some files could not be checked." if unsure and status["kind"] == "doc_search" else "")
        some = candidates[:3]
        return (f"I found {len(candidates) if len(candidates) < 20 else 'a lot'} that could be it. The closest: " + "; ".join(
            f"{n}, {where(c)}" for n, c in zip(("first", "second", "third"), some)) + ". Which one do you mean?")

    def look_up(self):
        """One question at a time, beside the message loop, so a slow search never holds up his next message."""
        with self.store.connect() as db:
            if self._looking and self._looking.is_alive() and db.execute("SELECT 1 FROM lookups WHERE state='running'").fetchone():
                return                             # one he stopped is left to finish by itself, unheard
            row = db.execute("SELECT * FROM lookups WHERE state='queued' ORDER BY asked,rowid LIMIT 1").fetchone()
            if not row:
                return
            db.execute("UPDATE lookups SET state='running',tries=tries+1 WHERE sid=?", (row["sid"],))
        self._looking = threading.Thread(target=self._look_up, args=(dict(row),), daemon=True)
        self._looking.start()

    def _look_up(self, row):
        try:
            if row["tries"] >= 2:                          # it stopped the service twice; don't let it happen again
                raise lookup_web.SearchFailed("I couldn’t finish looking that up. Please try asking it another way.")
            found = lookup_web.search(row["question"], self.dialogue.key, model=os.environ.get("WINSTON_LOOKUP_MODEL", lookup_web.MODEL))
            reply = (lookup_web.as_speech(found) if row["sender"] == DESK else lookup_web.as_text(found)) if found else "I searched the web and found nothing that clearly answers that, so I’d rather not guess."
        except lookup_web.SearchFailed as problem:
            reply = str(problem)
        except Exception as error:
            print("WhatsApp lookup failed:", type(error).__name__, flush=True)
            reply = "Something went wrong while I was looking that up. Please ask me again."
        with self.store.connect() as db:
            if db.execute("UPDATE lookups SET state='done' WHERE sid=? AND state='running'", (row["sid"],)).rowcount:      # he may have stopped it
                self._queue_reply(db, row["sender"], row["role"], reply)
                self._record(db, row["sender"], row["role"], "lookup", row["question"], "completed", reply)

    # ---- tools he makes himself (winston_workshop.py)
    def _ask_claude(self, payload):
        if self.dialogue is None:
            raise winston_workshop.Problem("I can't work that out without the internet.")
        try:
            return lookup_web.call_claude(self.dialogue.key, payload, 120)
        except lookup_web.SearchFailed:
            raise winston_workshop.Problem("I couldn't reach Claude for that. Please try again in a minute.") from None

    def _look_at_pc(self, check):
        """For a tool that wants to know something about his PC. It waits for the answer."""
        if self._pc_away():
            raise winston_workshop.Problem("The PC looks off or asleep.")
        job = submit_call(str(self.state_dir), self.device, "pc_check", {"what": check})["job_id"]
        end = time.time() + 90
        while time.time() < end:
            now = job_status(str(self.state_dir), job)
            if now["state"] in FINISHED:
                found = ((now.get("result") or {}).get("checks") or {}).get(check)
                if found is None:
                    break
                return found
            time.sleep(1)
        raise winston_workshop.Problem("The PC didn't answer in time.")

    def _ask_him(self, **inputs):
        """The question goes to his PC and his phone page like any other, and only his fingerprint there answers it."""
        return submit_call(str(self.state_dir), self.device, "workshop_allow", inputs)["approval_id"]

    def _settled(self, approval):
        found = State(str(self.state_dir)).read("approvals", approval) or {}
        if found.get("state") in ("pending", "offered"):
            return "" if time.time() < found.get("expires_at", 0) else "no"
        if found.get("state") != "approved" or not found.get("job_id"):
            return "no"
        job = job_status(str(self.state_dir), found["job_id"])          # his PC checked the yes once more before it finished this
        if job["state"] not in FINISHED:
            return "" if time.time() < found.get("approved", 0) + 900 else "no"
        result = job.get("result") or {}
        return "yes" if job["state"] == "completed" and result.get("allowed") is True and result.get("version") == found["params"]["version"] else "no"

    strict = staticmethod(permissions.strict)

    def _start_job(self, tool, inputs):
        return submit_call(str(self.state_dir), self.device, tool, inputs)["approval_id"]

    def _outcome(self, approval):
        """How a job that needed his yes went. None while it is open."""
        found = State(str(self.state_dir)).read("approvals", approval) or {}
        if found.get("state") in ("pending", "offered") and time.time() < found.get("expires_at", 0):
            return None
        if found.get("state") != "approved" or not found.get("job_id"):
            return {"ok": False, "said": "", "declined": True}
        job = job_status(str(self.state_dir), found["job_id"])
        if job["state"] not in FINISHED:
            return None if time.time() < found.get("approved", 0) + 3600 else {"ok": False, "said": "The PC didn't finish it."}
        result = job.get("result") or {}
        said = " ".join(str(result.get(k) or "") for k in ("headline", "found", "answer", "left_for_you")).strip()
        return {"ok": job["state"] in ("completed", "partial"), "said": said or str(job.get("message") or "It gave no result."), "declined": job["state"] == "cancelled"}

    def _withdraw(self, approval):
        try:
            decide_approval(str(self.state_dir), approval, self.device, "withdrawn")
        except JobToolError:
            pass

    def _suspicious(self, row):
        """The fallback wanted to say something that could let somebody else in. Nathan hears that it happened."""
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._incident(db, f"unsafe-walkthrough/{row['id']}", row["sender"], "Winston stopped a walk-through that could have let someone else in")

    def _workshop_says(self, task, text):
        if winston_fallback.unsafe(text) and text != winston_fallback.REFUSED:      # whoever made the tool wrote it, so it is checked too
            text = winston_fallback.REFUSED
        with self.store.connect() as db:
            self._queue_reply(db, task["sender"], task["role"], text)

    def make_tools(self):
        """One thread makes tools, another works things out, so a tool that takes minutes doesn't hold up the rest."""
        for name, work in (("_making", self.workshop.step), ("_working", self.fallback.step)):
            if getattr(self, name) is None or not getattr(self, name).is_alive():
                setattr(self, name, threading.Thread(target=work, daemon=True))
                getattr(self, name).start()

    def pc_watch(self):
        """Tell him when his PC goes off with something still to do, and again when it is back and starting on it.
        The PC collects its work by itself the moment it connects; this only keeps the list and says so."""
        seen, news = device_last_seen(str(self.state_dir), self.device), {}
        quiet = time.time() - seen if seen else float("inf")
        with self.store.connect() as db:
            if quiet > PC_AWAY_SECONDS:
                rows = db.execute("""SELECT sender,role,job_id FROM saved_requests WHERE state='started' UNION
                                  SELECT sender,role,job_id FROM conversations WHERE stage='queued' AND job_id IS NOT NULL
                                  AND job_id NOT IN (SELECT job_id FROM saved_requests)""").fetchall()
            else:
                rows = db.execute("SELECT * FROM saved_requests WHERE state='waiting' ORDER BY asked,rowid").fetchall()
            for row in rows:
                job = self._job(row)
                if job is None or job["state"] in FINISHED or job["state"] in ("needs_input", "waiting_folder") or job.get("stop_requested"):
                    if quiet <= PC_AWAY_SECONDS:
                        db.execute("UPDATE saved_requests SET state='started' WHERE job_id=?", (row["job_id"],))
                    continue
                if quiet > PC_AWAY_SECONDS:
                    if job["deliveries"] and quiet <= GONE_MID_JOB_SECONDS:
                        continue                                  # collected, and perhaps only busy
                    self._save(db, row["sender"], row["role"], row["job_id"], "waiting")
                db.execute("UPDATE saved_requests SET state=? WHERE job_id=?",
                           ("waiting" if quiet > PC_AWAY_SECONDS else "started", row["job_id"]))
                news.setdefault((row["sender"], row["role"]), []).append(job)
            for (sender, role), jobs in news.items():
                what = "the " + self._about(jobs[0]) if len(jobs) == 1 else f"{len(jobs)} things you asked for ({self._list(jobs)})"
                self._queue_reply(db, sender, role, (
                    f"Your PC went off before it finished {what}. I’ve kept that, and I’ll carry on as soon as the PC is back."
                    if quiet > PC_AWAY_SECONDS else
                    f"Your PC is back on. I’m starting on {what if len(jobs) == 1 else 'the ' + what} now."), "job_completed")
        return len(news)

    def follow_yes(self):
        """What became of the questions on his PC. A yes becomes the job he asked for, and whoever asked hears its answer. A no,
        or no answer in time, is said in a sentence; neither is a fault, so nobody is alerted."""
        with self.store.connect() as db:
            for row in db.execute("SELECT * FROM awaiting_yes ORDER BY asked").fetchall():
                found = State(str(self.state_dir)).read("approvals", row["approval"]) or {}
                state = found.get("state")
                if state in ("pending", "offered") and time.time() < found.get("expires_at", 0) + 1:
                    continue
                db.execute("DELETE FROM awaiting_yes WHERE approval=?", (row["approval"],))
                if state == "approved" and found.get("job_id"):
                    self._track(db, row["sender"], row["role"], found["job_id"])
                    continue
                if state == "withdrawn":                     # he cancelled it himself, and was told so then
                    continue
                self._queue_reply(db, row["sender"], row["role"], (
                    f"All right, I won’t {row['label']}." if state == "declined" else
                    f"Your PC went off before you could say yes, so I didn’t {row['label']}." if self._pc_away() else
                    f"I didn’t get your yes on your PC in time, so I didn’t {row['label']}. Ask me again if you still want it."), "job_completed")

    def complete_jobs(self):
        completed = []
        with self.store.connect() as db:
            rows = [dict(row) for row in db.execute(
                "SELECT * FROM conversations WHERE job_id IS NOT NULL AND stage != 'completed'")]
            tracked = {row["job_id"] for row in rows}
            saved = [dict(row) for row in db.execute(
                "SELECT * FROM saved_requests WHERE state IN ('waiting','started') ORDER BY asked,rowid")]
            rows = [row for row in saved if row["job_id"] not in tracked] + rows
            saved = {row["job_id"] for row in saved}
            for conversation in rows:
                status = self._job(conversation)
                # After a wait, or with several at once, say which request this is about. An email says so itself.
                if status and conversation["job_id"] in saved and not (
                        status["kind"] in ("email_write", "preference_change") and status["state"] in ("completed", "partial")):
                    about = self._about(status)
                    conversation["lead"] = about[:1].upper() + about[1:] + ": "
                if status is None:         # its record is gone; stop waiting for it
                    completed.append((conversation, LOST, "lost"))
                    continue
                if status["state"] not in FINISHED:
                    continue
                result = status.get("result") or {}
                if status["state"] == "cancelled" and status.get("stop_requested"):
                    message = str(status.get("message") or "Stopped, as you asked.")[:600]
                elif status["state"] == "cancelled":
                    message = "You stopped that at your desk, so I didn't finish it."
                elif status["kind"] in ("doc_search", "filepath_search") and status["state"] in ("completed", "partial"):
                    message = self._search_result(status)
                elif status["kind"] in READING and status["state"] in ("completed", "partial"):
                    message, conversation["read"] = self._read_to_him(conversation, status)
                    conversation.pop("lead", None)
                elif status["kind"] == "screen_observe" and status["state"] in ("completed", "partial"):
                    seen = result if "summary" not in result else result["summary"] or {}      # the PC sends the summary itself as the result
                    message = str((seen.get("vision") or {}).get("answer") or seen.get("vision_error") or "I’ve looked, but I couldn’t make out an answer to that.")[:900]
                    conversation["read"] = "I looked at his screen once and told him what was showing."   # what was on his screen may be someone else's words: only his own ask acts on it
                elif status["kind"] == "screen_point" and status["state"] in ("completed", "partial"):
                    seen = result if "summary" not in result else result["summary"] or {}
                    message = str(seen.get("said") or "I couldn't confirm where that is on your screen.")[:900]
                    conversation["read"] = "I looked at his screen once and tried to show him where."
                elif status["kind"] == "screen_watch" and status["state"] in ("completed", "partial"):
                    seen = result if "summary" not in result else result["summary"] or {}
                    message = str((seen.get("vision") or {}).get("answer") or seen.get("vision_error")
                                  or "I watched, but I couldn't make out what happened.")[:900]
                    conversation["read"] = "I watched his screen and told him what happened."
                elif status["kind"] in ("pc_check", "print_file", "pdf_sign") and status["state"] in ("completed", "partial"):
                    message = str(result.get("headline") or "That’s done.")[:900]
                elif status["kind"] == "preference_change" and status["state"] in ("completed", "partial"):
                    message = str(result.get("headline") or "That's changed.")[:600]
                elif status["kind"] == "email_write" and status["state"] in ("completed", "partial"):
                    message = str(result.get("headline") or "Your draft is ready on your PC. It hasn’t been sent.")[:600]
                    if result.get("sent") and result.get("body"):          # so he has seen exactly what went out in his name
                        message += "\n\n" + str(result["body"]).strip()[:850]
                elif status["kind"] == "email_write":
                    completed.append((conversation, str(status.get("message") or "That didn’t work.")[:400], "email"))
                    continue
                elif status["state"] == "completed":
                    attachment = (result.get("attachment") or {}).get("name", "")
                    draft_state = (result.get("outlook_draft") or {}).get("state")
                    location = ("in Outlook Drafts" if draft_state == "verified_unsent"
                                else "as a local file; Outlook Drafts is not confirmed")
                    message = (
                        f"Ready: one unsent draft {location} for {result.get('recipient', 'the selected recipient')}"
                        + (f" with {attachment}." if attachment else ".")
                        + " Review the exact details in Winston before confirming send."
                    )
                elif status["state"] in ("rejected", "failed") and re.search(r"switched (?:this )?off", str(status.get("message") or "")):
                    completed.append((conversation, str(status["message"])[:300], "off"))    # his own choice, not a fault for Nate
                    continue
                else:
                    if "is not an approved folder on this PC" in str(status.get("message") or ""):
                        message = ("I couldn't search: the Pi and PC disagree about the approved folder. "
                                   "No other folder was searched.")
                    else:
                        message = f"The request ended {status['state']}. Review the reason in Winston."
                completed.append((conversation, message, status["state"]))
        retry = []
        for conversation, message, state in completed:
            with self.store.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                updated = db.execute(
                    "UPDATE conversations SET stage='completed',updated=? WHERE sender=? AND job_id=? AND stage!='completed'",
                    (time.time(), conversation["sender"], conversation["job_id"]),
                )
                kept = db.execute("UPDATE saved_requests SET state='done',finished=? WHERE job_id=? AND state IN ('waiting','started')",
                                  (time.time(), conversation["job_id"]))
                if conversation.get("read"):                 # from now on, for a while, only his own plain words set anything going
                    db.execute("INSERT INTO mail_reads(sender,role,at,note) VALUES(?,?,?,?)",
                               (conversation["sender"], conversation["role"], time.time(), conversation["read"]))
                    db.execute("DELETE FROM mail_reads WHERE at<?", (time.time() - 7 * 86400,))
                if updated.rowcount or kept.rowcount:
                    message = conversation.get("lead", "") + message
                    if state == "failed" and conversation["role"] == "operator" and self.dialogue is not None:
                        # He doesn't have to ask again: the fallback looks for another way, or walks him through it.
                        failed = self._job(conversation) or {}
                        if failed.get("kind") in ("doc_search", "filepath_search", "print_file", "pc_check", "azores_financials_draft"):
                            retry.append((conversation, self._about(failed), str(failed.get("message") or "It failed.")))
                            message = conversation.get("lead", "") + "That didn’t work, so I’m looking for another way."
                    if state in ("failed", "rejected"):
                        message += " " + self._incident(
                            db, "technical-job/" + conversation["job_id"], conversation["sender"],
                            "a PC job failed or was rejected",
                        )
                    self._queue_reply(db, conversation["sender"], conversation["role"], message, "job_completed")
                    self._record_job(db, conversation, message)
        for conversation, asked, wrong in retry:
            self.fallback.add(conversation["sender"], conversation["role"], minimize("He asked for the " + asked), minimize(wrong))
        return len(completed)

    def _read_to_him(self, conversation, status):
        """What to tell him about the email or appointments his PC found, and the note of it for later turns.
        The emails' own words are used once here, then taken out of the job's record. They are never printed."""
        result, spoken = status.get("result") or {}, conversation["sender"] == DESK
        said = str(result.get("headline") or "That’s done.")[:600]
        if status["kind"] == "calendar":
            events = [e for e in result.get("events") or [] if isinstance(e, dict)]
            if result.get("opened") or not events or "want" not in result:
                return said, ""
            return self._agenda(events, result, spoken), "[Winston read him his calendar: " + "; ".join(
                f"{str(e.get('day'))[:30]} {str(e.get('at'))[:5]} {str(e.get('subject'))[:60]}" for e in events[:6]) + "]"
        emails = [e for e in result.get("emails") or [] if isinstance(e, dict)]
        if not emails:
            return said, ""
        def line(e):
            who = re.sub(r"\s*<[^>]*>", "", str(e.get("from") or "")).strip()[:60] or "Someone"
            return f"{who}, {str(e.get('at') or '')[:20]}: “{str(e.get('subject') or '')[:80]}”"
        note = "[Winston read him " + ("these emails" if len(emails) > 1 else "this email") + ". From, when and subject: " + "; ".join(map(line, emails[:5])) + "]"
        plain = ("I found " + ("these" if len(emails) > 1 else "this") + ": " + "; ".join(map(line, emails[:5])) + ".")
        if not any(e.get("text") for e in emails):         # the PC sent it again after a break, without the words
            return plain + " Ask me again and I’ll read " + ("them" if len(emails) > 1 else "it") + " to you.", note
        try:
            with self.store.connect() as db:
                asked = db.execute("SELECT body FROM inbound WHERE sid=?", (str(status.get("request_id") or "")[9:],)).fetchone()
            message = self.dialogue.read_out(asked[0] if asked else "Read me my email", emails, spoken=spoken, thread=bool(result.get("thread")))
        except Exception as error:
            print("WhatsApp reading unavailable:", type(error).__name__, flush=True)
            message = plain + " I couldn’t reach my reading service to tell you what " + ("they say" if len(emails) > 1 else "it says") + ". Please ask me again in a minute."
        finally:
            try:
                forget_text(str(self.state_dir), status["job_id"])
            except Exception as error:
                print("WhatsApp reading not cleared:", type(error).__name__, flush=True)
        return message, note

    @staticmethod
    def _agenda(events, result, spoken):
        """His appointments, said by this program from the calendar's own fields. A link is shown in writing and only offered aloud."""
        def one(e, day=True, begin="In"):
            text = (f"{begin} {str(e['calendar'])[:80]}, " if e.get("calendar") else "") + (f"{e.get('day')}, " if day else "") + (f"{e.get('at')} to {e.get('until')}" if e.get("at") else "all day") + f": {str(e.get('subject'))[:100]}"
            if e.get("where"):
                text += f" at {str(e['where'])[:60]}"
            if e.get("link"):
                text += f" ({e.get('service') or 'online'} meeting" + ("" if spoken else f": {e['link']}") + ")"
            return text
        lead = str(result.get("lead") or "")[:200]                     # which calendar, and which day: "In your Section Alts calendar, today"
        if result.get("want") == "next":
            answer = (lead + ", your" if lead else "Your") + " next meeting is " + one(events[0], begin="in") + "."
        else:
            days = list(dict.fromkeys(e.get("day") for e in events))
            many = max(len(events), result["count"] if type(result.get("count")) is int else 0)
            number = f"{many} appointment{'' if many == 1 else 's'}"
            answer = (f"{lead}: {number}. " if lead else f"You have {number}" + (f" on {days[0]}" if len(days) == 1 else "") + ". ") + (
                " ".join(one(e, day=len(days) > 1) + "." for e in events[:8])) + (f" And {many - 8} more." if many > 8 else "")
        if result.get("but"):
            answer += " " + str(result["but"])[:300]
        if any(e.get("link") for e in events[:8]):
            answer += " Say “open the meeting link” and I’ll open it on your PC."
        return answer[:1400]

    def send_pending(self):
        if self.transport is None:
            return 0
        sent = 0
        with self.store.connect() as db:
            rows = db.execute(
                """SELECT * FROM outbox WHERE provider_sid IS NULL AND ((state='queued' AND attempts < 5)
                   OR (state='retry' AND attempts < 5 AND updated < ?)
                   OR (state='blocked_service_window' AND updated < ?))
                   ORDER BY updated,id LIMIT 10""", (time.time() - 30, time.time() - 60)
            ).fetchall()
        for raw in rows:
            row = dict(raw)
            if row["kind"] == "maintenance" and not maintenance.claim_delivery(self, row):
                continue
            if row["kind"] != "maintenance":
                with self.store.connect() as db:
                    if not db.execute("""UPDATE outbox SET state='submitting' WHERE id=? AND provider_sid IS NULL
                                      AND state IN ('queued','retry','blocked_service_window')""", (row["id"],)).rowcount:
                        continue
                    contact = db.execute("SELECT * FROM contacts WHERE role=? AND e164=?",
                                         (row["role"], row["recipient"])).fetchone()
                    state = None
                    if not contact:
                        state = "blocked_contact"
                    elif contact["opted_out"] and row["event"] != "opt_out_ack":
                        state = "blocked_opt_out"
                    elif row["event"] not in ("command_reply", "opt_out_ack") and row["event"] not in json.loads(contact["events"]):
                        state = "blocked_contact"
                    elif time.time() - contact["last_inbound"] >= 86400:
                        template = row["content_sid"] or os.environ.get("WINSTON_TEMPLATE_" + row["event"].upper(), "")
                        if re.fullmatch(r"HX[0-9a-fA-F]{32}", template):
                            row["content_sid"] = template
                        else:
                            state = "blocked_service_window"
                    else:
                        row["content_sid"] = None
                    if state:
                        db.execute("UPDATE outbox SET state=?,updated=? WHERE id=?", (state, time.time(), row["id"]))
                        continue
            try:
                sid = self.transport.send(row)
            except Exception as exc:
                state = delivery_failure(exc)
                never_left = state == "retry" and getattr(exc, "status", None) is None
                if never_left and time.time() - row["created"] > 86400:
                    state = "failed"
                if state == "failed" and row["kind"] == "maintenance" and row.get("content_sid"):
                    state = "blocked_service_window"     # the approved wording was refused (not approved yet): it goes as plain words once Nate has written
                with self.store.connect() as db:
                    # No connection at all doesn't use up a try, so an outage doesn't lose his reply.
                    db.execute("UPDATE outbox SET attempts=attempts+?,last_error=?,state=?,updated=? WHERE id=?",
                               (0 if never_left else 1, f"{type(exc).__name__} {getattr(exc, 'code', '')}".strip()[:80],
                                state, time.time(), row["id"]))
                if never_left:
                    break                  # the rest would fail the same way; try again in half a minute
            else:
                with self.store.connect() as db:
                    db.execute(
                        """UPDATE outbox SET provider_sid=?,
                           state=COALESCE((SELECT status FROM deliveries WHERE provider_sid=?),'sent'),
                           updated=? WHERE id=?""", (sid, sid, time.time(), row["id"]),
                    )
                    db.commit()
                sent += 1
        return sent

    def loop(self, stop):
        """Each stage stands alone: a fault in one must never stop the others, or end the loop."""
        while not stop.is_set():
            self.last_cycle = time.monotonic()
            stages = [self.process_one, self.look_up, self.make_tools, self.pc_watch, self.follow_yes, self.complete_jobs, self.incident_followups, self.send_pending]
            if time.monotonic() >= self._next_maintenance:
                self._next_maintenance = time.monotonic() + 60
                stages[6:6] = [lambda: maintenance.accept_reach(self, time.time()),
                               lambda: maintenance.accept_number(self, time.time()),
                               lambda: maintenance.accept_desk_notes(self, time.time()),
                               lambda: maintenance.report_tick(self, time.time())]
            for stage in stages:
                try:
                    stage()
                except Exception as error:
                    # Report the class only; the message itself may contain private text.
                    print("WhatsApp stage deferred:", getattr(stage, "__name__", ""), type(error).__name__, flush=True)
                    stop.wait(2)
            stop.wait(0.5)

    def healthy(self):
        return self.last_cycle is None or time.monotonic() - self.last_cycle < STALLED_SECONDS


# ---- his desk, on this Pi only
class DeskLine(socketserver.StreamRequestHandler):
    """What winston_talk.py asks over a socket that only this service's own user can open. It is not reachable from the internet."""

    def handle(self):
        self.connection.settimeout(10)
        try:
            line = self.rfile.readline(8193)
            if not line.endswith(b"\n"):
                raise ValueError("too long")
            answer = desk_request(self.server.gateway, json.loads(line))
        except (ValueError, TypeError, KeyError, AttributeError, OSError, sqlite3.Error) as error:
            answer = {"ok": False, "error": type(error).__name__}
        try:
            self.wfile.write((json.dumps(answer) + "\n").encode())
        except OSError:
            pass


def desk_request(gateway, asked):
    if asked["op"] == "say":
        text = str(asked["text"]).strip()
        if not text or len(text) > 1600:
            return {"ok": False, "error": "length"}
        plain = text.casefold().rstrip(".!")
        text = "cancel" if plain in ("stop", "opt out", "unsubscribe", "cancel that", "cancel it") else plain if plain in CANCELS else "status" if plain in ("start", "opt in", "subscribe") else text
        sid = "desk-" + uuid.uuid4().hex
        with gateway.store.connect() as db:
            if db.execute("SELECT count(*) FROM inbound WHERE sender=? AND state='queued'", (DESK,)).fetchone()[0] >= 5:
                return {"ok": False, "error": "busy"}
            gateway.mishears = [[str(a)[:60], str(b)[:60]] for a, b in asked.get("mishears") or []][:20]
            db.execute("INSERT INTO desk_lines(sid,him) VALUES(?,?)", (sid, int(asked.get("him") is True)))
            db.execute("INSERT INTO inbound(sid,sender,body,role,state,created) VALUES(?,?,?,'operator','queued',?)", (sid, DESK, text, time.time()))
        return {"ok": True, "sid": sid}
    if asked["op"] == "limit":                     # the desk has reached a limit of its own (speaking aloud): Nate is told once a day
        what = re.sub(r"[^a-z ]", "", str(asked.get("what") or "").lower()).strip()[:40]
        if not what:
            return {"ok": False, "error": "what"}
        with gateway.store.connect() as db:
            state = maintenance.record_limit(db, what, time.time())
        return {"ok": state in ("queued", "already recorded"), "state": state}
    if asked["op"] == "rehearse":
        # The tester's silent rehearsal: which tool he WOULD use for these practice words. Decided, never done: nothing is
        # queued, sent, said, shown on the PC or kept, and only the tool's name goes back.
        text = str(asked["text"]).strip()
        if not text or len(text) > 300:
            return {"ok": False, "error": "length"}
        if gateway.dialogue is None:
            return {"ok": False, "error": "no dialogue"}
        recent = [at for at in getattr(gateway, "_rehearsed", []) if time.time() - at < 600]
        if len(recent) >= 16:
            return {"ok": False, "error": "busy"}
        gateway._rehearsed = recent + [time.time()]
        try:
            name, _ = gateway.dialogue.plan("operator", [], text, spoken=asked.get("spoken") is True)
        except Exception as error:               # offline, no key, or an answer that could not be used
            return {"ok": False, "error": type(error).__name__}
        return {"ok": True, "tool": name}
    if asked["op"] == "news":
        after = int(asked["after"])
        with gateway.store.connect() as db:
            last = db.execute("SELECT COALESCE(max(id),0) FROM outbox WHERE recipient=?", (DESK,)).fetchone()[0]
            rows = [] if after < 0 else db.execute("SELECT body FROM outbox WHERE recipient=? AND id>? AND id<=? ORDER BY id", (DESK, after, last)).fetchall()
            waiting = db.execute("SELECT 1 FROM inbound WHERE sender=? AND state='queued'", (DESK,)).fetchone()
        return {"ok": True, "items": [r[0] for r in rows], "last": max(last, after), "thinking": bool(waiting)}
    raise ValueError("unknown request")


def open_desk(gateway, path):
    """None where there are no such sockets (Nathan's PC)."""
    if not hasattr(socketserver, "ThreadingUnixStreamServer"):
        return None
    path = Path(path)
    path.unlink(missing_ok=True)
    before = os.umask(0o177)
    try:
        server = socketserver.ThreadingUnixStreamServer(str(path), DeskLine)
    finally:
        os.umask(before)
    server.gateway, server.daemon_threads = gateway, True
    threading.Thread(target=server.serve_forever, name="winston-desk", daemon=True).start()
    return server


def create_server(gateway, host="127.0.0.1", port=8787):
    class Handler(BaseHTTPRequestHandler):
        timeout = 20               # a caller that stops halfway doesn't hold a thread for ever

        def log_message(self, *_):
            pass

        def params(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length < 0 or length > 65536:
                raise ValueError("Unexpected webhook body size")
            body = self.rfile.read(length).decode("utf-8", errors="replace")
            return {key: values[-1] for key, values in urllib.parse.parse_qs(
                body, keep_blank_values=True
            ).items()}

        def reply(self, status, body=b"OK"):
            self.send_response(status)
            self.send_header("Content-Type", "text/xml" if body.startswith(b"<?xml") else "text/plain")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/healthz":
                if gateway is None:
                    self.reply(503, b"WhatsApp setup pending")
                elif gateway.healthy():
                    self.reply(200, b"ok")
                else:
                    self.reply(503, b"message loop stalled")
            elif gateway is not None and re.match(r"/app(?:[/?]|$)", self.path):
                self.app("GET")
            else:
                self.reply(404)

        def app(self, method):
            try:
                gateway.phone.handle(self, method)
            except ConnectionError:
                self.close_connection = True
            except Exception as error:
                print("Phone page failed:", type(error).__name__, flush=True)
                self.close_connection = True
                self.reply(500)

        def do_POST(self):
            path = self.path
            if gateway is not None and path.startswith("/app/api/"):
                return self.app("POST")
            try:
                if path not in ("/twilio/whatsapp/inbound", "/twilio/whatsapp/status"):
                    self.reply(404)
                    return
                if gateway is None:
                    self.reply(503, b"WhatsApp setup pending")
                    return
                params = self.params()
                if path == "/twilio/whatsapp/inbound":
                    gateway.inbound(params, self.headers.get("X-Twilio-Signature", ""))
                    self.reply(200, b'<?xml version="1.0" encoding="UTF-8"?><Response></Response>')
                    return
                if path == "/twilio/whatsapp/status":
                    gateway.status_callback(params, self.headers.get("X-Twilio-Signature", ""))
                    self.reply(200)
                    return
            except ContactDenied:
                self.reply(403)
                return
            except ValueError:
                self.reply(400)
                return
            except Exception as error:     # tell Twilio it failed instead of dropping the connection
                print("Webhook failed:", type(error).__name__, flush=True)
                self.reply(500)
                return
            self.reply(404)

    return ThreadingHTTPServer((host, port), Handler)


def read_secret(path):
    path = Path(path)
    return path.read_text(encoding="utf-8").strip() if path.is_file() else ""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--state-dir", required=True)
    parser.add_argument("--private-dir", required=True)
    parser.add_argument("--contacts", required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--device", required=True)
    args = parser.parse_args()
    public_url = os.environ.get("PUBLIC_BASE_URL", "")
    sender = os.environ.get("WINSTON_WHATSAPP_FROM", "")
    auth = read_secret(os.environ.get("TWILIO_AUTH_TOKEN_FILE", ""))
    if not public_url or not sender or not auth:
        raise SystemExit("PUBLIC_BASE_URL, WINSTON_WHATSAPP_FROM and TWILIO_AUTH_TOKEN_FILE are required")
    transport = None
    if all(os.environ.get(key) for key in ("TWILIO_ACCOUNT_SID", "TWILIO_API_KEY_SID")) and os.environ.get("TWILIO_API_KEY_SECRET_FILE"):
        transport = TwilioTransport(
            os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_API_KEY_SID"],
            read_secret(os.environ["TWILIO_API_KEY_SECRET_FILE"]), sender,
            public_url + "/twilio/whatsapp/status",
        )
    key = read_secret(Path(os.environ.get("CREDENTIALS_DIRECTORY", "/run/credentials/winston-whatsapp.service")) / "ANTHROPIC_API_KEY")
    dialogue = None
    if key:
        from whatsapp_dialogue import Dialogue
        dialogue = Dialogue(key, os.environ.get("WINSTON_WHATSAPP_MODEL", "claude-sonnet-5-6"))
    gateway = WhatsappGateway(
        state_dir=args.state_dir, private_dir=args.private_dir, contact_file=args.contacts,
        public_base_url=public_url, auth_token=auth, sender=sender,
        transport=transport, device=args.device, dialogue=dialogue,
        # With Claude out of reach there is nothing to wait for but the Pi itself, so it may take its time.
        local=winston_brain.Local(seconds=12 if os.environ.get("WINSTON_LOCAL_FIRST") == "1" else 45),
        local_first=os.environ.get("WINSTON_LOCAL_FIRST") == "1",
    )
    stop = threading.Event()
    threading.Thread(target=gateway.loop, args=(stop,), daemon=True).start()
    try:
        open_desk(gateway, Path(args.private_dir) / "desk.sock")
    except OSError as error:                       # WhatsApp goes on without the desk
        print("The desk line didn't open:", type(error).__name__, flush=True)
    server = create_server(gateway, args.host, args.port)
    try:
        server.serve_forever()
    finally:
        stop.set()
        server.server_close()


if __name__ == "__main__":
    main()
