"""Typed worker jobs wrapping winston.docsearch (search and verified retrieval).

  doc_search   params: {"description": str, "folder"?: str, "within"?: str, "limit"?: int, "max_reads"?: int}
  doc_retrieve params: {"ref": "<folder>:<relative path>#sha256=<hex>"}

Both are read-only: they never modify, move or copy source documents. The full
search report (evidence, ambiguity, coverage) is kept in the local job store;
a compact "summary" is what the Pi receives.
"""
from __future__ import annotations

from .. import docsearch
from .azores import JobError

SEARCH_KIND = "doc_search"
RETRIEVE_KIND = "doc_retrieve"
MAX_DESCRIPTION = 500


def _text(params, key, required=False, limit=300):
    v = params.get(key)
    if v is None:
        if required:
            raise JobError(f"Missing '{key}'")
        return None
    if not isinstance(v, str) or not v.strip() or len(v) > limit:
        raise JobError(f"Invalid '{key}'")
    return v.strip()


def _int(params, key, lo, hi):
    v = params.get(key)
    if v is None:
        return None
    if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
        raise JobError(f"Invalid '{key}' (expected {lo}-{hi})")
    return v


def run_search(job_id: str, params: dict, ctx) -> dict:
    description = _text(params, "description", required=True, limit=MAX_DESCRIPTION)
    folder = _text(params, "folder")
    within = _text(params, "within")
    limit = _int(params, "limit", 1, 20) or 5
    max_reads = _int(params, "max_reads", 0, 1_000_000)

    ctx.step("Checking which folders I may use")
    approved = docsearch.roots()
    if folder and folder not in approved:
        raise JobError(f"'{folder}' is not an approved folder on this PC. "
                       "Reconcile the Pi and PC folder approvals in Settings; no other folder was searched.")
    if not approved:
        raise JobError("No approved folders are registered on this PC")

    ctx.step("Reading what's in the files")
    report = docsearch.search(description, folder, within, limit, max_reads=max_reads)

    ctx.step("Choosing the best matches")
    cov = report.get("coverage") or {}
    pending = cov.get("deferred", 0)
    summary = {
        "outcome": report["outcome"],
        "message": report["message"],
        "coverage": {"complete": cov.get("complete", False), "checked": cov.get("checked"),
                     "eligible": cov.get("eligible"), "pending": pending, "unreadable": cov.get("unreadable", 0),
                     "unavailable_folders": cov.get("unavailable_folders", []), "summary": cov.get("summary")},
        "candidates": [{"ref": c["ref"], "path": c["path"], "score": c["score"], "why": c["why"],
                        "caveats": c["caveats"]} for c in report["candidates"]],
        "distinguish": report.get("distinguish"),
        "ruled_out": report["excluded"][:5],
        "warnings": report["warnings"],
        # Provider availability is separate from coverage: coverage counts documents Winston checked itself.
        "windows_search": {k: (report.get("windows_search") or {}).get(k)
                           for k in ("waited_ms", "budget_s", "fallback", "state")},
        "search_ms": report.get("elapsed_ms"),
    }
    partial = not cov.get("complete", False)
    headline = (f"{report['outcome']}: {len(report['candidates'])} candidate(s); coverage "
                + (f"PARTIAL ({cov.get('checked')}/{cov.get('eligible')} checked, {pending} pending)"
                   if partial else f"complete ({cov.get('checked')} documents)"))
    return {"job_id": job_id, "kind": SEARCH_KIND, "job_status": "partial" if partial else "completed",
            "headline": headline, "summary": summary, "report": report}


def run_retrieve(job_id: str, params: dict, ctx) -> dict:
    ref = _text(params, "ref", required=True, limit=2000)
    ctx.step("Finding the file")
    ctx.step("Checking it hasn't changed")
    r = docsearch.retrieve(ref)
    summary = {k: r.get(k) for k in ("status", "message", "folder", "path", "sha256", "selected_sha256", "size")}
    summary["retrieval_status"] = summary.pop("status")
    # The job itself succeeded even if the file changed; the retrieval status says so.
    return {"job_id": job_id, "kind": RETRIEVE_KIND, "job_status": "completed",
            "headline": f"retrieval {r['status']}: {r.get('path', ref)}", "summary": summary, "retrieval": r}
