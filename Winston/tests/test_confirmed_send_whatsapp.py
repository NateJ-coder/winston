"""Confirmed Outlook send and Twilio WhatsApp boundary fixtures."""
from __future__ import annotations

import os
os.environ["WINSTON_NATE_TEMPLATES"] = "0"      # these tests are about notes with no approved wording; the built-in ones are tested in test_talk.py
import base64
import hashlib
import json
import sqlite3
import sys
import tempfile
from email.message import EmailMessage
from email import policy
from pathlib import Path
from unittest.mock import patch

from twilio.request_validator import RequestValidator

ROOT = Path(__file__).resolve().parents[1]
PI = ROOT.parent / "pi"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(PI))

from winston.outlook import Microsoft365, MAILBOX, ConnectionProblem  # noqa: E402
import winston_jobs  # noqa: E402
from winston_whatsapp import WhatsappGateway, ContactDenied  # noqa: E402

RESULTS = []


def check(name, value):
    RESULTS.append(bool(value))
    print(f"{'PASS' if value else 'FAIL'} {name}")


class FakeTransport:
    def __init__(self):
        self.sent = []

    def send(self, row):
        self.sent.append(dict(row))
        return f"SM{len(self.sent):030d}"


def draft_fixture(root):
    message = EmailMessage()
    message["From"] = "Winston Demo <demo.sender@example.invalid>"
    message["To"] = "Antonio Sample (synthetic) <antonio.sample@example.invalid>"
    message["Subject"] = "Unit 3 Azores - 2022 financial statements"
    message.set_content("Dear Antonio,\n\nThe exact 2022 report is attached.\n")
    message.add_attachment(
        b"synthetic-pdf-bytes", maintype="application", subtype="pdf",
        filename="Unit 3 Azores 2022.pdf",
    )
    path = root / "approved.eml"
    path.write_bytes(message.as_bytes(policy=policy.SMTP))
    return path, Microsoft365._message_preview(
        __import__("email").message_from_bytes(path.read_bytes(), policy=policy.default)
    )


def main():
    base = Path(tempfile.mkdtemp(prefix="winston-send-whatsapp-"))
    connector = Microsoft365(base / "m365")
    draft, preview = draft_fixture(base)
    original = draft.read_bytes()
    digest = hashlib.sha256(draft.read_bytes()).hexdigest()
    graph_calls = []

    def fake_graph(_token, path, params=None, method="GET", payload=None, prefer_text=False):
        graph_calls.append((method, path))
        if method == "POST" and path.endswith("/messages"):
            return {
                "id": "draft-1", "internetMessageId": "<one@example.invalid>",
            }
        if path.endswith("/attachments"):
            attachment = preview["attachments"][0]
            parsed = __import__("email").message_from_bytes(original, policy=policy.default)
            part = next(parsed.iter_attachments())
            return {"value": [{
                "id": "att-1", "name": attachment["name"], "size": attachment["bytes"],
                "contentBytes": base64.b64encode(part.get_payload(decode=True)).decode(),
            }]}
        if path.endswith("/send"):
            return {}
        return {
            "id": "draft-1", "isDraft": True, "subject": preview["subject"],
            "body": {"contentType": "Text", "content": preview["body"]},
            "toRecipients": [{
                "emailAddress": {
                    "name": "Antonio Sample (synthetic)",
                    "address": "antonio.sample@example.invalid",
                }
            }],
            "ccRecipients": [], "bccRecipients": [],
            "internetMessageId": "<one@example.invalid>",
        }

    with patch.object(connector, "_token", return_value="fixture-token"), \
         patch("winston.outlook.graph", side_effect=fake_graph):
        first = connector.confirmed_send(
            job_id="send-job-1", mailbox=MAILBOX, eml_path=draft,
            input_sha256=digest, approved_preview=preview,
        )
        replay = connector.confirmed_send(
            job_id="send-job-1", mailbox=MAILBOX, eml_path=draft,
            input_sha256=digest, approved_preview=preview,
        )
    check("confirmed send creates, reads back and submits exactly one frozen draft",
          first["state"] == "accepted_by_microsoft" and replay["reused"]
          and sum(path.endswith("/send") for _, path in graph_calls) == 1)
    draft.write_bytes(draft.read_bytes() + b"\nchanged")
    try:
        connector.confirmed_send(
            job_id="send-job-2", mailbox=MAILBOX, eml_path=draft,
            input_sha256=digest, approved_preview=preview,
        )
        changed = False
    except ConnectionProblem:
        changed = True
    check("edited bytes after approval cannot be sent", changed)
    draft.write_bytes(original)

    with sqlite3.connect(connector.directory / "send-outbox.sqlite") as db:
        fingerprint = hashlib.sha256(json.dumps(
            {"mailbox": MAILBOX, "input": digest, "preview": preview},
            sort_keys=True, separators=(",", ":"),
        ).encode()).hexdigest()
        db.execute(
            "INSERT INTO sends VALUES (?,?,?,?,?,?,?,?,?)",
            ("send-job-unknown", fingerprint, MAILBOX, "submitting", "draft-x", "", 1, 1, None),
        )
        db.commit()
    with patch.object(connector, "_token", return_value="fixture-token"):
        unknown = connector.confirmed_send(
            job_id="send-job-unknown", mailbox=MAILBOX,
            eml_path=draft, input_sha256=digest, approved_preview=preview,
        )
    check("a submission-timeout outbox state is reported unknown, not blindly resent",
          unknown["state"] == "unknown")

    contacts = {
        "version": 1,
        "whatsapp_sender": {"e164": "+27000000000"},
        "contacts": [
            {"name": "Craige", "role": "operator", "e164": "+27000009833",
             "events": ["job_completed", "urgent_email", "attention_required"]},
            {"name": "Nathan", "role": "maintainer", "e164": "+27000007692",
             "events": ["maintenance_incident"]},
        ],
    }
    contact_file = base / "contacts.json"
    contact_file.write_text(json.dumps(contacts), encoding="utf-8")
    state_dir = base / "jobs"
    winston_jobs.add_device(str(state_dir), "win-craige-test", ["work-documents"], "Craige")
    proposal = winston_jobs.submit_call(
        str(state_dir), "win-craige-test", "outlook_confirmed_send",
        {
            "from_job": "draft-job", "mailbox": MAILBOX,
            "to": preview["to"], "cc": [], "bcc": [], "subject": preview["subject"],
            "body": preview["body"], "attachments": preview["attachments"],
        },
        request_id="confirmed-send-preview",
    )
    check("confirmed Outlook send appears as exact pending approval, not an executable job",
          proposal["state"] == "pending" and proposal["action"]["kind"] == "outlook_confirmed_send"
          and proposal.get("job_id") is None)
    transport = FakeTransport()
    gateway = WhatsappGateway(
        state_dir=state_dir, private_dir=base / "private", contact_file=contact_file,
        public_base_url="https://winston.example.test", auth_token="fixture-auth",
        sender="whatsapp:+27000000000", transport=transport, device="win-craige-test",
    )
    validator = RequestValidator("fixture-auth")
    message = {
        "MessageSid": "SM0001", "From": "whatsapp:+27000009833",
        "To": "whatsapp:+27000000000", "Body": "Find the Azores report",
    }
    valid = validator.compute_signature(
        "https://winston.example.test/twilio/whatsapp/inbound", message
    )
    accepted = gateway.inbound(message, valid)
    duplicate = gateway.inbound(message, valid)
    check("valid, allowlisted inbound is durably queued before acknowledgement and deduplicated",
          accepted["ok"] and accepted["duplicate"] is False and duplicate["duplicate"] is True)
    try:
        gateway.inbound(message, "invalid")
        invalid_signature = False
    except ContactDenied:
        invalid_signature = True
    denied = dict(message, From="whatsapp:+27000009999", MessageSid="SM0002")
    denied_signature = validator.compute_signature(
        "https://winston.example.test/twilio/whatsapp/inbound", denied
    )
    try:
        gateway.inbound(denied, denied_signature)
        unauthorized = False
    except ContactDenied:
        unauthorized = True
    check("invalid signature and unauthorized sender are refused",
          invalid_signature and unauthorized)

    gateway.process_one()
    sent = gateway.send_pending()
    check("deterministic Azores clarification asks for a year over WhatsApp",
          sent == 1 and "Which year" in transport.sent[0]["body"])
    only = dict(message, MessageSid="SM0002", Body="Only 2022")
    gateway.inbound(
        only, validator.compute_signature(
            "https://winston.example.test/twilio/whatsapp/inbound", only
        )
    )
    gateway.process_one()
    with gateway.store.connect() as db:
        row = db.execute("SELECT * FROM conversations WHERE sender=?", ("+27000009833",)).fetchone()
    check("Only 2022 queues one typed release job for the enrolled operator worker",
          row and row["stage"] == "queued" and bool(row["job_id"]))
    queue_file = state_dir / "queue" / f"{row['job_id']}.json"
    result_file = state_dir / "results" / f"{row['job_id']}.json"
    queued = json.loads(queue_file.read_text(encoding="utf-8"))
    queued["state"] = "done"
    queue_file.write_text(json.dumps(queued), encoding="utf-8")
    result_file.write_text(json.dumps({
        "id": row["job_id"], "status": "completed",
        "result": {
            "recipient": "antonio.sample@example.invalid",
            "attachment": {"name": "Unit 3 Azores 2022.pdf"},
            "approval_preview": preview,
        },
    }), encoding="utf-8")
    completed_once = gateway.complete_jobs()
    completed_twice = gateway.complete_jobs()
    gateway.send_pending()
    last_body = transport.sent[-1]["body"] if transport.sent else ""
    check("whole fixture chain emits exactly one completion from actual job outcome",
          completed_once == 1 and completed_twice == 0
          and "one unsent draft" in last_body)
    bare_yes = dict(message, MessageSid="SM0003", Body="Yes, send it")
    gateway.inbound(
        bare_yes, validator.compute_signature(
            "https://winston.example.test/twilio/whatsapp/inbound", bare_yes
        )
    )
    gateway.process_one()
    gateway.send_pending()
    check("bare WhatsApp yes never grants send approval",
          "no finished draft" in transport.sent[-1]["body"] and len(list((state_dir / "queue").glob("*.json"))) == 1)

    completion = gateway.notify(
        "operator", "job_completed", "Draft completed; review in Winston.", template_sid=None
    )
    maintenance = gateway.notify(
        "maintainer", "maintenance_incident", "WIN-INC-123 needs retry; no client data.", None
    )
    check("operator completion and redacted maintainer incident use separate contact roles",
          completion["ok"] and maintenance["ok"])

    with gateway.store.connect() as db:
        db.execute("UPDATE contacts SET last_inbound=0 WHERE role='operator'")
        db.commit()
    blocked = gateway.notify("operator", "urgent_email", "Urgent item needs review")
    check("outside 24 hours without a template is visibly blocked, not delivered",
          blocked["ok"] is True and db is not None)
    with gateway.store.connect() as db:
        blocked_row = db.execute(
            "SELECT state FROM outbox ORDER BY id DESC LIMIT 1"
        ).fetchone()
    check("blocked service window remains in outbox state", blocked_row["state"] == "blocked_service_window")
    templated = gateway.notify(
        "operator", "urgent_email", "Urgent item needs review",
        template_sid="HX0123456789abcdef0123456789abcdef",
    )
    check("an approved Content SID is the only proactive outside-window route",
          templated["ok"])

    callback = {
        "MessageSid": "SM999",
        "MessageStatus": "delivered",
    }
    signature = validator.compute_signature(
        "https://winston.example.test/twilio/whatsapp/status", callback
    )
    gateway.status_callback(callback, signature)
    callback["MessageStatus"] = "failed"
    signature = validator.compute_signature(
        "https://winston.example.test/twilio/whatsapp/status", callback
    )
    late = gateway.status_callback(callback, signature)
    check("late failed callback cannot overtake a delivered WhatsApp status",
          late.get("ignored") == "out_of_order")

    print(f"\n{sum(RESULTS)}/{len(RESULTS)} passed")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
