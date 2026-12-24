"""One exact, confirmed Outlook send from a previously verified local draft."""
from __future__ import annotations

import hashlib
from email import policy
from email import message_from_bytes
from pathlib import Path

from ..outlook import ConnectionProblem
from .azores import JobError


KIND = "outlook_confirmed_send"


def deliver(key, result, mailbox, approved, ctx) -> dict:
    """Hand one checked draft to Outlook. The same `key` never sends twice, whatever happens in between."""
    draft_file, saved = result["draft_file"], result.get("outlook_draft") or {}
    try:
        return ctx.w.m365.confirmed_send(
            job_id=key, mailbox=mailbox, eml_path=draft_file, input_sha256=hashlib.sha256(Path(draft_file).read_bytes()).hexdigest(),
            approved_preview=approved,
            existing_draft_id=saved.get("draft_id") if saved.get("state") == "verified_unsent"
            and str(saved.get("mailbox") or "").casefold() == str(mailbox).casefold() else None)
    except ConnectionProblem as exc:
        raise JobError(f"{exc} The email was not sent.") from None


def run(job_id, params, ctx):
    connector = getattr(ctx.w, "m365", None)
    if connector is None:
        raise JobError("This Windows worker has no authenticated Microsoft 365 component")
    source = ctx.w.store.get(str(params.get("from_job") or ""))
    if not source or source.get("status") != "completed":
        raise JobError("The source draft job is not completed. Review it before sending.")
    result = source.get("result") or {}
    draft_file = result.get("draft_file")
    if not draft_file or not Path(draft_file).is_file():
        raise JobError("The exact local draft is unavailable. Rebuild it before sending.")
    raw = Path(draft_file).read_bytes()
    preview = connector._message_preview(message_from_bytes(raw, policy=policy.default))
    approved = {
        "to": list(params.get("to") or []),
        "cc": list(params.get("cc") or []),
        "bcc": list(params.get("bcc") or []),
        "subject": str(params.get("subject") or ""),
        "body": str(params.get("body") or ""),
        "attachments": list(params.get("attachments") or []),
    }
    if preview != approved:
        raise JobError("The approved recipient, body or attachment preview no longer matches the local draft")
    if result.get("attachment", {}).get("sha256") != (
        preview["attachments"][0]["sha256"] if len(preview["attachments"]) == 1 else None
    ):
        raise JobError("The source job's attachment does not match the exact draft attachment")
    ctx.step("Sending the email")
    sent = deliver(job_id, result, params["mailbox"], approved, ctx)
    return {
        "job_id": job_id, "kind": KIND,
        "job_status": "partial" if sent["state"] == "unknown" else "completed",
        "headline": (
            "Send outcome unknown; do not resend" if sent["state"] == "unknown"
            else "Exact draft accepted by Microsoft"
        ),
        "summary": {
            "action": KIND, "mailbox": params["mailbox"], "state": sent["state"],
            "draft_id": sent.get("draft_id"), "source_job": params["from_job"],
            "recipient_count": len(approved["to"]),
            "attachment_names": [item["name"] for item in approved["attachments"]],
            "sent_item_observed": bool(sent.get("sent_item_observed")),
        },
        "send_result": sent,
    }
