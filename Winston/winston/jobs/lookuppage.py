"""Opens the Lookup page on his PC with a question he asked aloud at the desk, so he sees the answer, the picture and the sources
while Winston says it. It only opens a window of Winston's own; the question is all that travels."""
from __future__ import annotations

from .azores import JobError

KIND = "lookup_show"


def run(job_id, params, ctx):
    question = params.get("question")
    if not isinstance(question, str) or not question.strip() or len(question) > 300:
        raise JobError("Invalid 'question'")
    ctx.step("Opening Lookup")
    ctx.w.store.enqueue_desktop_request("lookup:" + job_id, "lookup_open", {"question": question.strip(), "source": "desk"})
    return {"job_id": job_id, "kind": KIND, "job_status": "completed", "headline": "Lookup is open on your screen."}
