"""Change one of his preferences from a sentence he said to Winston or sent on WhatsApp (preferences.py does the work)."""
from __future__ import annotations

from .. import preferences
from .azores import JobError

KIND = "preference_change"


def _answer(job_id, said, status="completed", changed=False):
    """`summary` is the only part the Pi gets, so what he hears back on WhatsApp has to be in it."""
    return {"job_id": job_id, "kind": KIND, "job_status": status, "headline": said, "changed": changed,
            "summary": {"action": KIND, "headline": said, "changed": changed}}


def run(job_id, params, ctx):
    text = params.get("request")
    if not isinstance(text, str) or not text.strip() or len(text) > 500:
        raise JobError("Tell me what you'd like different, in a sentence.")
    from .. import commands
    if commands.PATTERNS["setting"].fullmatch(text.strip().rstrip(".!?").casefold()):       # "open that setting", said aloud or on WhatsApp
        ctx.w.store.enqueue_desktop_request("setting:" + job_id, "open_setting", {"source": "asked"})
        return _answer(job_id, "Settings is open on your PC.")
    ctx.step("Finding the setting you mean")
    result = preferences.say(ctx.w, text)
    if not result["handled"]:
        return _answer(job_id, "I'm not sure which setting you mean. They're all in Settings, under How you like things.", "partial")
    said = result["said"]
    if result.get("choices"):
        said += " " + ", ".join(c["label"] for c in result["choices"]) + "?"
    return _answer(job_id, said, changed=bool(result.get("undo")))
