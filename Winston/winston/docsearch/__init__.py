"""Winston tool: local document search and retrieval over approved folders.

Callable API (used by the terminal entry point and, later, the Windows worker):

    search(description, root=None, within=None, limit=5) -> dict
    retrieve(ref) -> dict
    register_root(name, path) / roots()
"""
from __future__ import annotations

import os
import re
import time


from . import catalog, rank, winsearch
from .catalog import register_root, remove_root, roots  # noqa: F401  (public API)
from .extract import SUPPORTED

LARGE_ROOT = int(os.environ.get("WINSTON_SEARCH_LARGE_ROOT", "500"))
REF_RE = re.compile(r"^(?P<root>[^:/\\#]+):(?P<rel>[^#]+)#sha256=(?P<sha>[0-9a-f]{64})$")


def make_ref(root: str, rel: str, sha: str) -> str:
    return f"{root}:{rel}#sha256={sha}"


def search(description: str, root: str | None = None, within: str | None = None, limit: int = 5,
           max_reads: int | None = None) -> dict:
    """Search approved folders. Waiting on Windows Search is capped per call (winsearch.BUDGET)."""
    with winsearch.search_budget() as budget:
        report = _search(description, root, within, limit, max_reads)
    if "folders" in report:
        report["windows_search"] = budget.summary()
    return report


def _search(description: str, root: str | None, within: str | None, limit: int, max_reads: int | None) -> dict:
    """Search approved folders.

    Coverage rule: a definitive "no_match" requires every eligible document in
    scope to have been checked. Windows Search hits only decide which uncached
    documents are read first (in folders above LARGE_ROOT documents); they never
    exclude a document. `max_reads` optionally caps documents read in this call;
    anything left is reported as deferred and the result is partial.
    """
    t0 = time.time()
    q = rank.parse(description)
    names = [root] if root else sorted(roots())
    if not names:
        return {"query": description, "outcome": "no_folders", "message": "No approved folders registered yet."}
    report = {"query": description, "understood": q, "folders": [], "candidates": [], "excluded": [],
              "not_checked": [], "warnings": []}
    scored = []
    eligible_total, deferred_all, scan_errors = 0, [], []
    for name in names:
        try:
            rp = catalog.root_path(name).resolve()
        except KeyError as e:
            report["warnings"].append(str(e).strip("'\""))
            report["folders"].append({"name": name, "available": False})
            continue
        if not rp.is_dir():
            report["folders"].append({"name": name, "path": str(rp), "available": False})
            report["warnings"].append(f"Folder '{name}' is not available at {rp} — search is incomplete")
            continue
        disk = [p for p in catalog.walk(
            rp, within, onerror=lambda e: scan_errors.append(type(e).__name__)
        ) if p.suffix.lower() in SUPPORTED]
        cov = winsearch.coverage(rp, disk)
        hits = None
        if cov.get("indexed"):
            hits = winsearch.fulltext_hits(rp, q["names"] + [t for t in q["topics"] if len(t) > 3])
        # Windows hits order the work; they never limit it. An index listing a file
        # does not prove its contents were indexed (e.g. XLSX cells on this laptop).
        prioritise = hits is not None and len(disk) > LARGE_ROOT
        st = catalog.refresh(name, within, priority=hits if prioritise else None, max_reads=max_reads)
        scan_errors.extend(st["scan_errors"])
        eligible_total += len(st["eligible"])
        deferred_all += [(name, d) for d in st["deferred"]]
        report["folders"].append({"name": name, "path": str(rp), "available": True, "windows_search": cov["state"],
                                  "documents": len(disk), "read_now": st["read"], "from_cache": st["cached"],
                                  "deferred": len(st["deferred"]), "windows_hits": None if hits is None else len(hits),
                                  "read_order": "Windows Search hits first" if prioritise else "folder order",
                                  "first_read": st["read_order"][:5], "unsupported_files": st["unsupported"]})
        current = set(st["eligible"]) - set(st["deferred"])
        for f in catalog.load(name, within, include=current).values():
            if f["status"] != "ok":
                report["not_checked"].append({"folder": name, "path": f["rel"], "reason": f["status"],
                                              "detail": f["detail"]})
                continue
            r = rank.score(q, f)
            r.update(folder=name, file=f, ws_hit=bool(hits and str(rp / f["rel"]) in hits))
            scored.append(r)
        for u in st["unsupported"]:
            report["not_checked"].append({"folder": name, "path": u, "reason": "unsupported",
                                          "detail": "file type not supported yet"})

    ok = sorted((r for r in scored if not r["reject"] and r["score"] >= 30), key=lambda r: -r["score"])
    if ok and q["multi"]:
        ok = [r for r in ok if r["score"] >= ok[0]["score"] * 0.5]
    report["excluded"] = [{"path": r["rel"], "folder": r["folder"], "reason": r["reject"]}
                          for r in sorted(scored, key=lambda r: -r["relevance"]) if r["reject"] and r["relevance"] >= 30][:8]

    def view(r):
        f = r["file"]
        rp = catalog.root_path(r["folder"])
        return {"ref": make_ref(r["folder"], r["rel"], f["sha256"]), "folder": r["folder"], "path": r["rel"],
                "absolute_path": str(rp / r["rel"]), "score": r["score"],
                "why": "; ".join(r["evidence"][:4]) or "topic words in content",
                "evidence": r["evidence"], "caveats": r["notes"],
                "windows_search_also_matched": r["ws_hit"], "sha256": f["sha256"], "size": f["size"]}

    report["candidates"] = [view(r) for r in ok[:limit if not q["multi"] else max(limit, 8)]]
    unread = [n for n in report["not_checked"] if n["reason"] in ("image_only", "unreadable")]
    unavailable = [f["name"] for f in report["folders"] if not f.get("available")]
    checked = eligible_total - len(deferred_all) - len(unread)
    incomplete = bool(unread or unavailable or deferred_all or scan_errors)
    remains = []
    if deferred_all:
        remains.append(f"{len(deferred_all)} not read yet (deferred; search again to continue)")
    if unread:
        remains.append(f"{len(unread)} unreadable: " + ", ".join(f"{n['path']} ({n['reason']})" for n in unread[:3])
                       + (" …" if len(unread) > 3 else ""))
    if unavailable:
        remains.append("folder(s) unavailable: " + ", ".join(unavailable))
    if scan_errors:
        remains.append(f"{len(scan_errors)} directory or file access error(s)")
    report["coverage"] = {"complete": not incomplete, "eligible": eligible_total, "checked": checked,
                          "deferred": len(deferred_all), "deferred_examples": [d for _, d in deferred_all[:5]],
                          "unreadable": len(unread), "unavailable_folders": unavailable,
                          "summary": (f"COMPLETE — all {checked} documents in scope checked" if not incomplete else
                                      f"PARTIAL — {checked} of {eligible_total} documents checked; "
                                      + "; ".join(remains))}
    if not ok:
        report["outcome"] = "partial_no_match" if incomplete else "no_match"
        report["message"] = (f"No match among the {checked} documents checked, but the search is incomplete: "
                             + "; ".join(remains)
                             if incomplete else f"Checked all {checked} documents in scope; nothing matched.")
        near = [e for e in report["excluded"]][:3]
        if near:
            report["near_misses"] = near
    elif not q["multi"] and len(ok) > 1 and ok[1]["score"] >= ok[0]["score"] - 8:
        report["outcome"] = "ambiguous"
        a, b = ok[0], ok[1]
        report["message"] = "Two documents are equally plausible."
        report["distinguish"] = rank.distinguish(a, b, a["file"], b["file"])
    else:
        report["outcome"] = "match"
        report["message"] = f"{len(report['candidates'])} candidate(s)."
        if q["multi"] and len(q["years"]) > 1:
            cover = {y: [c["path"] for c in report["candidates"] if any(e.startswith(f"{y}:") for e in c["evidence"])]
                     for y in q["years"]}
            report["year_coverage"] = cover
            gaps = [y for y, v in cover.items() if not v]
            if gaps:
                report["warnings"].append(f"Nothing found for {', '.join(map(str, gaps))}")
    if incomplete and ok:
        report["warnings"].append("Coverage is partial — another matching document may be among those not checked: "
                                  + "; ".join(remains))
    report["elapsed_ms"] = int((time.time() - t0) * 1000)
    return report


def retrieve(ref: str) -> dict:
    """Resolve a search reference inside its approved folder and verify the version. Read-only."""
    m = REF_RE.match(ref.strip())
    if not m:
        return {"status": "invalid_reference", "ref": ref}
    name, rel, sha = m["root"], m["rel"], m["sha"]
    out = {"ref": ref, "folder": name, "path": rel}
    try:
        rp = catalog.root_path(name)
    except KeyError:
        return {**out, "status": "unknown_folder", "message": f"No approved folder named '{name}'"}
    if not rp.is_dir():
        return {**out, "status": "folder_unavailable", "message": f"Folder '{name}' not found at {rp}"}
    target = (rp / rel).resolve()
    root_res = rp.resolve()
    if root_res not in target.parents:
        return {**out, "status": "outside_folder", "message": "Reference points outside the approved folder"}
    if not target.is_file():
        return {**out, "status": "missing", "message": "File no longer exists at this location",
                "absolute_path": str(target)}
    now = catalog.sha256(target)
    st = target.stat()
    out.update(absolute_path=str(target), size=st.st_size, sha256=now)
    if now != sha:
        return {**out, "status": "changed_since_search", "selected_sha256": sha,
                "message": "File changed since it was selected — search again before using it"}
    return {**out, "status": "ok", "message": "File exists and matches the selected version"}
