"""His yes to something a tool from Winston's sandbox wants. The question and the fingerprint come before this; the worker has checked that the
yes is his and covers exactly these words. This only sends that back to the desk unit."""
from __future__ import annotations

from .azores import JobError

KIND = "workshop_allow"


def run(job_id, params, ctx):
    if not all(isinstance(params.get(k), str) and params[k].strip() for k in ("action", "tool", "does", "reason", "version")) or not params.get("reaches"):
        raise JobError("That question wasn't complete, so your yes doesn't count for it.")
    ctx.step("Passing on your OK")
    said = f"You said yes to “{params.get('tool', '')}”."
    return {"job_id": job_id, "kind": KIND, "job_status": "completed", "headline": said, "summary": {"action": KIND, "headline": said, "allowed": True, "version": params.get("version")}}
