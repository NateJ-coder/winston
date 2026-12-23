"""Typed Microsoft 365 jobs executed by the authenticated Windows worker."""
from __future__ import annotations

from ..outlook import ConnectionProblem
from .azores import JobError

KIND = "microsoft365_check_one"


def run(job_id, params, ctx):
    mailbox = params.get("mailbox")
    if mailbox not in ("craig@sectionalts.co", "craig@stsec.co"):
        raise JobError("Choose one explicitly approved Microsoft 365 mailbox")
    connector = getattr(ctx.w, "m365", None)
    if connector is None:
        raise JobError("This Windows worker has no authenticated Microsoft 365 component")
    ctx.step("Checking your inbox")
    try:
        result = connector.check_one(mailbox)
    except ConnectionProblem as exc:       # not signed in, or no internet: said as it is
        raise JobError(str(exc)) from None
    summary = {
        "action": "microsoft365_check_one",
        "mailbox": mailbox,
        "indexed": result["indexed"],
        "result": result["result"],
        "execution_component": "windows_worker",
    }
    return {
        "job_id": job_id, "kind": KIND, "job_status": "completed",
        "headline": f"{result['result']} in selected mailbox",
        "summary": summary,
    }
