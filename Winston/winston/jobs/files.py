"""Typed, read-only file-catalog jobs."""
from __future__ import annotations

import hashlib
from pathlib import Path

from .. import fileindex, filetools, finder, navindex, notebook, ocr, paths, screenbundle, screenoverlay, screenvision, showme
from .. import docsearch
from ..docsearch import winsearch
from .azores import JobError

SEARCH_KIND = "filepath_search"
STATUS_KIND = "file_index_status"
OPEN_KIND = "screen_open_file"
EDIT_KIND = "file_edit_copy"
NOTE_KIND = "screen_summary_note"
OCR_KIND = "file_ocr"
OBSERVE_KIND = "screen_observe"
WATCH_KIND = "screen_watch"
DESCRIBE_KIND = "screen_describe_latest"
POINT_KIND = "screen_point"


def _request_id(job_id, operation):
    return f"desktop:{operation}:{job_id}"


def _notes_dir() -> Path:
    folder = paths.default_documents_dir() / "Winston" / "Notes"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _resolve_ref(ref: str) -> tuple[str, dict]:
    if "#sha256=" in ref:
        return ref, docsearch.retrieve(ref)
    if ":" not in ref or "#" in ref:
        return ref, {"status": "invalid_reference", "message": "Invalid file reference"}
    root, rel = ref.split(":", 1)
    try:
        bound = fileindex.bind_reference(root, rel)
    except fileindex.CatalogError as exc:
        return ref, {"status": "invalid_reference", "message": str(exc)}
    return bound["ref"], docsearch.retrieve(bound["ref"])


def _nowhere(job_id, ctx, places):
    """Nothing matched: say where he looked and what he was not given, and remember the card for "open that setting"."""
    from .. import reach
    try:
        ctx.w.store.enqueue_desktop_request("files-card:" + job_id, "blocked_setting", {"card": "files"})
    except AttributeError:
        pass
    return reach.not_found([Path(place).name or str(place) for place in places])


def run_search(job_id, params, ctx):
    query = params.get("query")
    if not isinstance(query, str) or not query.strip() or len(query) > 500:
        raise JobError("Invalid 'query'")
    root = params.get("folder")
    local_roots = fileindex.roots()
    nav_roots = {row["name"] for row in navindex.list_roots()} if navindex.index_path().is_file() else set()
    if root is not None and (not isinstance(root, str) or root not in set(local_roots) | nav_roots):
        raise JobError(f"'{root}' is not an approved indexed folder")
    limit = params.get("limit", 20)
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
        raise JobError("Invalid 'limit' (expected 1-100)")
    ctx.step("Looking through your files")
    local_report = fileindex.search(query.strip(), root=root if root in local_roots else None, limit=limit)
    nav_report = None
    try:
        if navindex.index_path().is_file() and (root is None or root in nav_roots):
            nav_report = navindex.find(
                query.strip(), root=root, kind="file", limit=limit
            )
    except (OSError, navindex.NavIndexError, KeyError) as exc:
        nav_report = {
            "leads": [],
            "message": f"Company navigation index unavailable: {type(exc).__name__}",
            "coverage": {
                "summary": {
                    "roots": 0, "files": 0, "cloud_only": 0,
                    "content_indexed": False,
                }
            },
        }
    if nav_report is None and not navindex.index_path().is_file():
        nav_report = {
            "leads": [],
            "message": f"Company navigation index unavailable at {navindex.index_path()}",
            "coverage": {
                "summary": {
                    "roots": 0, "files": 0, "cloud_only": 0,
                    "content_indexed": False, "unavailable": True,
                }
            },
        }
    candidates = finder.listed(query.strip(), root=root if root in local_roots else None, limit=limit)      # called what he said first, and only files still there
    windows_search = None
    if root and root.startswith("local-disk-") and root in local_roots:
        base = Path(local_roots[root]).resolve()
        with winsearch.search_budget() as budget:
            hits = winsearch.fulltext_hits(base, fileindex._query_terms(query), limit=limit)
        existing = {c["ref"] for c in candidates}
        invalid_hits = 0
        for raw in sorted(hits or ()):
            if len(candidates) >= limit:
                break
            try:
                path = Path(raw).resolve()
            except OSError:
                invalid_hits += 1
                continue
            if path == base or base not in path.parents:
                continue
            rel = path.relative_to(base).as_posix()
            ref = f"{root}:{rel}"
            if any(item == ref or item.startswith(ref + "#sha256=") for item in existing):
                continue
            candidates.append({
                "root": root, "path": rel, "ref": ref, "status": "metadata",
                "score": 0, "source": "windows_search",
                "evidence": "Windows Search lead only; verify the file and version before use.",
                "evidence_units": [], "sensitivity": "unknown",
                "detail": "Windows Search may not cover all files.",
            })
        windows_search = budget.summary()
        windows_search["invalid_hits"] = invalid_hits
    for lead in (nav_report or {}).get("leads") or []:
        candidates.append({
            **lead,
            "path": lead["rel"],
            "ref": lead["ref"],
            "status": lead["availability"],
            "score": 0,
            "evidence": (
                f"Company index path match in {lead['parent'] or lead['root']}; "
                f"availability {lead['availability']}; content not read."
            ),
            "evidence_units": [],
            "detail": "Navigation lead only; verify content/version before use.",
            "sensitivity": "unknown",
            "source": "company_navigation",
        })
    candidates = notebook.chosen_first(query, candidates)
    best = finder.clear(candidates)
    report = {
        **local_report,
        "outcome": "match" if candidates else local_report["outcome"],
        "message": (
            f"{len(candidates)} candidate(s) found across the local content catalog "
            f"and company navigation index."
        ),
        "candidates": candidates,
        "best": best["ref"] if best else None,
        "navigation": nav_report,
        "windows_search": windows_search,
    }
    if nav_report is not None:
        report["coverage"] = {
            **local_report["coverage"],
            "company_navigation": (nav_report.get("coverage") or {}).get("summary"),
        }
    if windows_search and windows_search["invalid_hits"]:
        report["coverage"]["complete"] = False
    return {
        "job_id": job_id,
        "kind": SEARCH_KIND,
        "job_status": "partial" if not report["coverage"]["complete"] else "completed",
        "headline": report["message"] if report.get("candidates") else _nowhere(job_id, ctx, list(local_roots.values())),
        "summary": report,
        "report": report,
    }


def run_status(job_id, params, ctx):
    ctx.step("Checking the file list")
    db = fileindex._connect()
    try:
        last = db.execute("SELECT * FROM scans ORDER BY id DESC LIMIT 1").fetchone()
        files = db.execute(
            "SELECT COUNT(*) total, SUM(status='ok') extracted, SUM(status='metadata') metadata_only, "
            "SUM(status='unreadable') unreadable, SUM(status='image_only') image_only FROM files"
        ).fetchone()
        roots = [dict(row) for row in db.execute("SELECT * FROM roots ORDER BY name")]
        summary = {
            "roots": roots,
            "last_scan": dict(last) if last else None,
            "files": dict(files),
            "tool": "filepath_search",
        }
    finally:
        db.close()
    return {
        "job_id": job_id, "kind": STATUS_KIND, "job_status": "completed",
        "headline": f"{summary['files']['total']} indexed path(s) across {len(summary['roots'])} approved root(s)",
        "summary": summary,
    }


def run_open(job_id, params, ctx):
    ref = params.get("ref")
    if not isinstance(ref, str) or not ref.strip():
        raise JobError("Missing 'ref'")
    ctx.step("Checking the file")
    verified_ref, found = _resolve_ref(ref.strip())
    if found.get("status") != "ok":
        raise JobError(found.get("message") or f"Reference status: {found.get('status')}")
    record = fileindex.file_record(found["folder"], found["path"]) or {}
    screen = params.get("screen")
    if screen is not None and (
        not isinstance(screen, int) or isinstance(screen, bool) or not 1 <= screen <= 16
    ):
        raise JobError("Invalid 'screen'; use display number 1-16")
    if record.get("sensitivity") == "sensitive" and screen is None:
        raise JobError("This file may be sensitive. Say which display to use (for example, screen 1) to confirm.")
    ctx.step("Opening it on your screen")
    request_id = _request_id(job_id, "open-file")
    ctx.desktop_request(
        request_id, "open_file",
        {"path": found["absolute_path"], "ref": verified_ref, "sha256": found["sha256"], "screen": screen},
    )
    notebook.picked_after_search(found["folder"], found["path"])
    summary = {
        "action": "opened",
        "path": found["path"],
        "absolute_path": found["absolute_path"],
        "sha256": found["sha256"],
        "size": found["size"],
        "sensitivity": record.get("sensitivity", "unknown"),
        "screen": screen,
    }
    return {"job_id": job_id, "kind": OPEN_KIND, "job_status": "completed",
            "headline": f"Opened {found['path']}", "summary": summary}


def run_edit_copy(job_id, params, ctx):
    ref, name, changes = params.get("ref"), params.get("name"), params.get("changes")
    if not isinstance(ref, str) or not isinstance(name, str) or not isinstance(changes, list):
        raise JobError("Expected ref, name and changes")
    # Bind a catalog reference from filepath_search to its current version first, as Open and OCR do.
    # filetools only understands version-bound references.
    ctx.step("Checking the file")
    ref, found = _resolve_ref(ref.strip())
    if found.get("status") != "ok":
        raise JobError(found.get("message") or f"Reference status: {found.get('status')}")
    output = _notes_dir()
    ctx.step("Changing a copy")
    try:
        suffix = Path(name).suffix.casefold()
        if suffix == ".docx":
            made = filetools.edit_document(ref, output, name, changes, owner=job_id)
        elif suffix == ".xlsx":
            made = filetools.edit_workbook(ref, output, name, changes, owner=job_id)
        else:
            raise JobError("Copy editing currently supports DOCX and XLSX only")
    except KeyError as exc:
        raise JobError(f"A change is missing {exc}. A Word change needs find and replace; an Excel change "
                       "needs sheet, cell, expect and value") from None
    except TypeError:
        raise JobError("Each change must be named fields: find and replace for Word, or sheet, cell, expect "
                       "and value for Excel") from None
    except (filetools.FileToolError, ValueError) as exc:
        raise JobError(str(exc)) from None
    ctx.step("Opening the copy")
    ctx.desktop_request(
        _request_id(job_id, "open-edited-copy"), "open_file",
        {"path": made["path"], "sha256": made["sha256"]},
    )
    summary = {
        "action": "edited_copy",
        "path": made["path"],
        "name": Path(made["path"]).name,
        "sha256": made["sha256"],
        "size": made["size"],
        "source_ref": ref,
    }
    return {"job_id": job_id, "kind": EDIT_KIND, "job_status": "completed",
            "headline": ("Edited copy from before the restart reused: " if made.get("reused") else "Edited copy created: ")
            + Path(made["path"]).name, "summary": summary}


def run_summary_note(job_id, params, ctx):
    title = params.get("title")
    body = params.get("body")
    sources = params.get("sources") or []
    if not isinstance(title, str) or not title.strip() or len(title) > 120:
        raise JobError("Invalid 'title'")
    if not isinstance(body, str) or not body.strip() or len(body) > 50_000:
        raise JobError("Invalid 'body'")
    if not isinstance(sources, list) or any(not isinstance(ref, str) for ref in sources):
        raise JobError("Invalid 'sources'")
    ctx.step("Checking the sources")
    verified_sources = []
    for ref in sources:
        verified_ref, found = _resolve_ref(ref.strip())
        if found.get("status") != "ok":
            raise JobError(f"{ref}: {found.get('message') or found.get('status')}")
        verified_sources.append(verified_ref)
    safe = "".join(c for c in title if c not in '<>:"/\\|?*' and c >= " ").strip(" .")
    if not safe:
        raise JobError("Title cannot make a usable note name")
    path = _notes_dir() / f"{safe}.txt"
    text = body.strip() + "\n"
    if verified_sources:
        text += "\nSources:\n" + "\n".join(f"- {ref}" for ref in verified_sources) + "\n"
    text += "\nGenerated by Winston. Verify cited sources before relying on conclusions.\n"
    reused = False
    try:
        if path.exists() and path.read_text(encoding="utf-8") == text:
            reused = True                      # this job's own note, written before a restart
        else:
            ctx.step("Writing the note")
            with path.open("x", encoding="utf-8") as stream:
                stream.write(text)
    except (FileExistsError, UnicodeDecodeError):
        raise JobError(f"{path.name} already exists. Choose another title") from None
    except OSError as exc:
        raise JobError(f"Couldn't write {path.name}: {exc.strerror or exc}") from None
    sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    ctx.step("Opening the note")
    ctx.desktop_request(
        _request_id(job_id, "open-summary-note"), "open_file",
        {"path": str(path), "application": "notepad", "sha256": sha256},
    )
    summary = {
        "action": "summary_note",
        "path": str(path),
        "name": path.name,
        "size": path.stat().st_size,
        "sha256": sha256,
        "source_refs": verified_sources,
    }
    return {"job_id": job_id, "kind": NOTE_KIND, "job_status": "completed",
            "headline": ("Note from before the restart reopened: " if reused else "Summary opened in Notepad: ") + path.name,
            "summary": summary}


def run_ocr(job_id, params, ctx):
    ref = params.get("ref")
    if not isinstance(ref, str) or not ref.strip():
        raise JobError("Missing 'ref'")
    verified_ref, found = _resolve_ref(ref.strip())
    if found.get("status") != "ok":
        raise JobError(found.get("message") or found["status"])
    ctx.step("Reading the scan")
    vision = None
    vision_error = ""
    provider = ctx.w.cfg.get("vision_provider_url", "")
    if provider and Path(found["absolute_path"]).suffix.casefold() in {".png", ".jpg", ".jpeg"}:
        try:
            vision = screenvision.vision_analyse(
                Path(found["absolute_path"]), "Extract and describe the document faithfully.",
                provider,
            )
        except screenvision.ScreenAnalysisError as exc:
            vision_error = str(exc)
    try:
        result = ocr.analyse_document(Path(found["absolute_path"]))
    except ocr.OcrUnavailable as exc:
        raise JobError(str(exc)) from None
    summary = {
        "action": "ocr",
        "ref": verified_ref,
        "path": found["path"],
        "sha256": found["sha256"],
        "pages": result.get("pages", 1),
        "chars": result["chars"],
        "text": result["text"][:100_000],
        "engine": result["engine"],
        "vision": vision,
        "vision_error": vision_error,
    }
    return {"job_id": job_id, "kind": OCR_KIND, "job_status": "completed",
            "headline": f"OCR extracted {result['chars']} character(s) from {found['path']}",
            "summary": summary}


def run_observe(job_id, params, ctx):
    if not ctx.w.cfg.get("screen_analysis_enabled"):
        raise JobError("Screen analysis is disabled in Winston settings")
    question = params.get("question")
    display = params.get("display", 0)
    foreground = bool(params.get("foreground", False))
    if not isinstance(question, str) or not question.strip() or len(question) > 1_000:
        raise JobError("Invalid 'question'")
    if not isinstance(display, int) or isinstance(display, bool) or not 0 <= display <= 16:
        raise JobError("Invalid 'display'")
    ctx.step("Looking at your screen")
    try:
        capture = screenvision.inspect_screen(
            display=display,
            foreground=foreground,
            question=question.strip(),
            vision_provider_url=ctx.w.cfg.get("vision_provider_url", ""),
            cfg=ctx.w.cfg,
        )
    except screenvision.ScreenAnalysisError as exc:
        raise JobError(str(exc)) from None
    summary = {
        "action": "screen_observe",
        "question": question.strip(),
        "display": display or "all",
        "foreground": foreground,
        "window_title": capture.get("window_title", ""),
        "width": capture["width"],
        "height": capture["height"],
        "sha256": capture["sha256"],
        "ocr": capture["ocr"],
        "observed_text": capture["text"][:100_000],
        "vision": capture.get("vision"),
        "vision_error": capture.get("vision_error", ""),
    }
    if vision := capture.get("vision"):       # with an answer, he also sees whether the picture was sent
        screenoverlay.publish(vision["answer"], "ready", vision.get("source", screenvision.LOCAL))
    return {"job_id": job_id, "kind": OBSERVE_KIND, "job_status": "completed",
            "headline": "Screen captured and locally analysed; no image was retained.",
            "summary": summary}


def run_point(job_id, params, ctx):
    question = params.get("question")
    if not isinstance(question, str) or not question.strip() or len(question) > 500:
        raise JobError("Invalid 'question'")
    ctx.step("Looking for the right spot")
    try:
        found = showme.show(question, ctx.w.cfg)
    except showme.CantShow as exc:
        raise JobError(str(exc)) from None
    return {"job_id": job_id, "kind": POINT_KIND, "job_status": "completed", "headline": found["say"],
            "summary": {"action": POINT_KIND, "question": question.strip(), "said": found["say"], "shown": found["shown"], "source": found["source"]}}


def _describe_latest(question, ctx):
    bundle = screenbundle.latest()
    if not bundle:
        raise JobError("No recent screen bundle is available. Use the screen selector or screen_watch first.")
    vision = None
    error = ""
    try:
        vision = screenvision.look_at_bundle(bundle, question, ctx.w.cfg)
    except screenvision.ScreenAnalysisError as exc:
        error = str(exc)
    ocr_items = (bundle.get("preload") or {}).get("items") or []
    return {
        "kind": bundle["kind"],
        "question": question,
        "bundle_expires": bundle["expires"],
        "whole_screen": bundle.get("whole_screen"),
        "selection": bundle.get("selection"),
        "frames": bundle.get("frames", []),
        "ocr": ocr_items,
        "vision": vision,
        "vision_error": error,
    }


def _show_answer(summary):
    """Put the answer on the card. Without one, say why; the words Winston could read still go to whoever asked."""
    vision = summary.get("vision") or {}
    if vision.get("answer"):
        screenoverlay.publish(vision["answer"], "ready", vision.get("source", ""))
    else:
        screenoverlay.publish(summary["vision_error"] or screenvision.words_only(
            "\n".join(item.get("text", "") for item in summary["ocr"])), "ready", screenvision.LOCAL)


def run_watch(job_id, params, ctx):
    if not ctx.w.cfg.get("screen_analysis_enabled"):
        raise JobError("Screen analysis is disabled in Winston settings")
    duration = params.get("duration", 10)
    interval = params.get("interval", 1)
    question = params.get("question", "Describe the interaction that occurred.")
    if not isinstance(duration, (int, float)) or isinstance(duration, bool) or not 1 <= duration <= 30:
        raise JobError("Invalid 'duration'; use 1-30 seconds")
    if not isinstance(interval, (int, float)) or isinstance(interval, bool) or not 0.5 <= interval <= 5:
        raise JobError("Invalid 'interval'; use 0.5-5 seconds")
    if not isinstance(question, str) or not question.strip():
        raise JobError("Invalid 'question'")
    ctx.step("Watching your screen")
    ctx.desktop_request(
        _request_id(job_id, "watch-screen"), "watch_screen",
        {"duration": duration, "interval": interval},
        timeout=150,           # the watching, then reading the words in each picture
    )
    ctx.step("Working out what happened")
    summary = _describe_latest(question.strip(), ctx)
    _show_answer(summary)
    return {
        "job_id": job_id, "kind": WATCH_KIND, "job_status": "completed",
        "headline": f"Watched {len(summary['frames'])} distinct frame(s); analysis bundle is ready.",
        "summary": {"action": "watch_screen", **summary},
    }


def run_describe_latest(job_id, params, ctx):
    question = params.get("question", "Describe the selected area in the context of the whole screen.")
    if not isinstance(question, str) or not question.strip() or len(question) > 1_000:
        raise JobError("Invalid 'question'")
    ctx.step("Looking at what you showed me")
    summary = _describe_latest(question.strip(), ctx)
    _show_answer(summary)
    return {
        "job_id": job_id, "kind": DESCRIBE_KIND, "job_status": "completed",
        "headline": "The recent full-screen and selected-area evidence is ready for reasoning.",
        "summary": {"action": "describe_screen_bundle", **summary},
    }
