"""Getting a PDF ready for his signature. This job never signs.

It finds the PDF he named, checks that it may be signed at all, works out where, and opens a page on his PC that shows the
spot in a box. The signing itself happens only there: he presses "Sign here" at his PC and Windows asks for his fingerprint,
every time (server.py, the "sign-" actions). So a request from WhatsApp or the desk can only ever lead to that page.
"""
from __future__ import annotations

import hashlib
import secrets
import threading
import time
from pathlib import Path

from .. import docsearch, finder, pdfsign, reach
from .azores import JobError
from .documents import _text
from .printing import the_one

KIND = "pdf_sign"
KEPT = 15 * 60                    # how long the page stays ready before he has to ask again
WAITING, LOCK = {}, threading.Lock()


def _said(job_id, text, status="partial", **more):
    return {"job_id": job_id, "kind": KIND, "job_status": status, "headline": text, "summary": {"action": KIND, "headline": text, **more}}


def pending(mark, now=None):
    """What is waiting for his yes under this mark, or None. Old ones are dropped."""
    now = now or time.time()
    with LOCK:
        for old in [m for m, item in WAITING.items() if now - item["at"] > KEPT]:
            del WAITING[old]
        return WAITING.get(mark)


def forget(mark):
    with LOCK:
        WAITING.pop(mark, None)


def run(job_id, params, ctx):
    query, dated = _text(params, "document", required=True), params.get("date") is True
    app_signature = getattr(ctx.w, "signature", None)
    if app_signature is not None and not app_signature.saved():
        return _said(job_id, "You haven’t given me your signature yet. On your PC, open Winston’s Settings, then “Welcome”, and sign on the pen pad there. Then ask me again.")
    ctx.step("Finding the document")
    if not docsearch.roots():
        raise JobError("No approved folders are registered on this PC")
    report = finder.search(docsearch, query)
    candidates = report["candidates"]
    pick = the_one(candidates)
    if pick is None:
        names = ", or ".join(Path(c["path"]).name for c in candidates)
        return _said(job_id, f"I haven’t signed anything. Do you mean {names}?" if names else
                     (f"{why} Nothing is signed." if (why := reach.cannot_use(report, query)) else "I couldn’t find that document, so nothing is signed."), candidates=[c["path"] for c in candidates])
    found = docsearch.retrieve(pick["ref"])
    if found.get("status") != "ok":
        raise JobError(found.get("message") or "That file has changed or gone.")
    path = Path(found["absolute_path"])
    if path.suffix.lower() != ".pdf":
        return _said(job_id, f"{path.name} isn’t a PDF. I can only put your signature on a PDF, so nothing is signed.")
    if "(signed" in path.stem.casefold():
        return _said(job_id, f"{path.name} is already a signed copy, so I’ve left it alone.")
    data = path.read_bytes()
    if found.get("sha256") and hashlib.sha256(data).hexdigest() != found["sha256"]:
        raise JobError("That file has just been changed. Please ask me again.")
    ctx.step("Looking for where to sign")
    try:
        where = pdfsign.check(data)
    except pdfsign.Refused as why:
        return _said(job_id, str(why), refused=True)
    mark = secrets.token_hex(16)
    with LOCK:
        WAITING[mark] = {"path": str(path), "sha256": hashlib.sha256(data).hexdigest(), "page": where["page"], "pages": where["pages"],
                         "box": where["box"], "how": where["how"], "date": dated, "at": time.time(), "job": job_id}
    ctx.w.store.enqueue_desktop_request("sign:" + job_id, "sign_open", {"mark": mark})
    place = (f"I’ve drawn a box where your signature would go, on page {where['page'] + 1}" if where["box"]
             else "It doesn’t show where to sign, so click the place yourself")
    return _said(job_id, f"I’ve found {path.name} and opened it on your PC. {place}. Nothing is signed until you press “Sign here” there and give Windows your fingerprint. "
                         f"It is a picture of your signature, not a digital certificate.", file=path.name, page=where["page"] + 1, how=where["how"], waiting=True)
