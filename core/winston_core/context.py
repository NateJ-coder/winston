"""Create a source-linked context summary for one case.

Searchers are passed in. Each must return:

    {"items": [...], "covered_through": "YYYY-MM-DD" | None, "complete": bool}

Items use the arguments of CaseMemory.add_dated_evidence, except for ``source`` and
``case_id``. The memory system decides whether each imported item belongs to the case.
"""
from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path
from typing import Callable

from .casefinder import _named_properties, find_case
from .casememory import LOCAL_TZ, SOURCES
from .mail import as_evidence
from .words import contains_phrase, units

# Which platform to believe first, per kind of fact. Agreed with the user on 6 December 2026.
TRUST = {
    "records": ("WeConnectU", "Outlook", "SharePoint"),
    "people and dates": ("Outlook", "WeConnectU", "Teams"),
    "final documents": ("SharePoint", "OneDrive", "approved PC folders"),
    "decisions": ("Teams", "Outlook", "SharePoint"),
}

_EVIDENCE_REQUIRED = {
    "evidence_id",
    "source_id",
    "occurred_at",
    "kind",
    "title",
    "summary",
    "evidence_location",
}
_EVIDENCE_OPTIONAL = {"property_id", "unit", "sha256", "metadata"}


class SearchResultError(ValueError):
    """A source returned data outside the evidence-searcher contract."""


def create_context(
    request_id: str,
    request: str,
    memory,
    records,
    searchers: dict,
    case_id: str | None = None,
) -> dict:
    """Find the case, import evidence, and return a concise, auditable answer."""
    job = records.start(request_id, "context_create", request)
    replay = _replay(job)
    if replay is not None and (case_id is None or job["outcome"] not in (None, "needs_input")):
        return replay

    cases = memory.cases()
    if case_id:
        case = next((item for item in cases if item["id"] == case_id), None)
        if not case:
            raise ValueError(f"Unknown case: {case_id}")
        why = ["the user chose this case"]
    else:
        found = find_case(request, memory, records)
        if found["outcome"] != "match":
            question, choices = _question(found, cases)
            response = {
                "outcome": "needs_input",
                "job_id": job["id"],
                "say": question,
                "choices": choices,
            }
            records.finish(
                job["id"],
                "needs_input",
                question,
                outputs=[{"choices": choices}],
            )
            return response
        case = next(item for item in cases if item["id"] == found["case_id"])
        why = found["why"]

    _check_searchers(searchers)
    used, not_checked, imported_uncertain, imported_excluded = [], [], [], []
    for source, search in searchers.items():
        try:
            if not callable(search):
                raise SearchResultError(f"Searcher for {source} is not callable")
            result = _validated_search_result(search(request, case), source)
        except Exception as error:
            detail = f"{type(error).__name__}: invalid search result" if isinstance(error, SearchResultError) else type(error).__name__
            memory.set_source_coverage(source, False, None, detail)
            not_checked.append(source)
            continue

        for item in result["items"]:
            saved = memory.add_dated_evidence(**item, source=source, case_id=case["id"])
            if saved["relevance"] == "related":
                used.append(saved["evidence_id"])
            elif saved["relevance"] == "uncertain":
                imported_uncertain.append(saved["evidence_id"])
            else:
                imported_excluded.append(saved["evidence_id"])
        detail = "complete" if result["complete"] else "only part of it could be read"
        memory.set_source_coverage(source, True, result["covered_through"], detail)
        if not result["complete"]:
            not_checked.append(f"part of {source}")

    pack = memory.context_pack(case["id"], timeline_limit=20)
    unknown_coverage = [
        item["source"]
        for item in pack["coverage"]
        if not item["available"] and item["source"] not in not_checked
    ]
    outcome = "partial" if not_checked or unknown_coverage else "completed"
    say = _answer(pack, not_checked, unknown_coverage)
    response = {
        "outcome": outcome,
        "job_id": job["id"],
        "say": say,
        "case_id": case["id"],
        "why": why,
        "context": pack,
        "not_checked": not_checked,
        "unknown_coverage": unknown_coverage,
        "uncertain_imports": imported_uncertain,
        "excluded_imports": imported_excluded,
    }
    records.finish(
        job["id"],
        outcome,
        say,
        case_id=case["id"],
        case_reason="; ".join(why),
        used=used,
        rejected=[
            {"source": source, "reason": detail}
            for source, detail in (
                *((item, "not checked") for item in not_checked),
                *((item, "coverage unknown") for item in unknown_coverage),
            )
        ],
        outputs=[{key: value for key, value in response.items() if key not in ("outcome", "job_id", "say", "case_id")}],
    )
    return response


def saved_mail_result(result: dict, *, properties: set[str] | tuple[str, ...] = ()) -> dict:
    """Adapt MailFolder.read_all() output to the evidence-searcher contract."""
    if not isinstance(result, dict) or not isinstance(result.get("messages"), list):
        raise SearchResultError("saved-mail result needs a messages list")
    problems = result.get("problems")
    if not isinstance(problems, list):
        raise SearchResultError("saved-mail result needs a problems list")
    evidence = []
    for message in result["messages"]:
        item = as_evidence(message)
        item.pop("source")
        property_id, unit = _identify_place(
            " ".join((message.get("subject", ""), message.get("text", ""))), properties
        )
        item.update(property_id=property_id, unit=unit)
        evidence.append(item)
    covered_through = result.get("covered_through")
    return {"items": evidence, "covered_through": covered_through, "complete": not problems}


def saved_mail_searcher(read, *, properties: set[str] | tuple[str, ...] = ()) -> Callable:
    """Wrap MailFolder.read_all (or another zero-argument saved-mail reader)."""
    reader = read.read_all if hasattr(read, "read_all") else read

    def search(_request, _case):
        return saved_mail_result(reader(), properties=properties)

    return search


def docsearch_result(result: dict, *, properties: set[str] | tuple[str, ...] = ()) -> dict:
    """Adapt a winston.docsearch report to the evidence-searcher contract."""
    if not isinstance(result, dict):
        raise SearchResultError("docsearch result must be a table")
    candidates = result.get("candidates")
    coverage = result.get("coverage")
    if not isinstance(candidates, list) or not isinstance(coverage, dict):
        raise SearchResultError("docsearch result needs candidates and coverage")
    if not isinstance(coverage.get("complete"), bool):
        raise SearchResultError("docsearch coverage.complete must be yes/no")

    evidence, dates = [], []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            raise SearchResultError("each docsearch candidate must be a table")
        ref, path = candidate.get("ref"), candidate.get("path")
        sha256 = candidate.get("sha256")
        if not all(isinstance(value, str) and value for value in (ref, path, sha256)):
            raise SearchResultError("docsearch candidates need ref, path and sha256")
        occurred_at = _document_date(candidate)
        date = occurred_at[:10]
        dates.append(date)
        property_id, unit = _identify_place(
            " ".join(str(candidate.get(key, "")) for key in ("path", "why")), properties
        )
        evidence.append(
            {
                "evidence_id": "doc-" + hashlib.sha256(ref.encode("utf-8")).hexdigest()[:20],
                "source_id": ref,
                "occurred_at": occurred_at,
                "kind": "document",
                "title": Path(path).name,
                "summary": str(candidate.get("why") or f"Document candidate: {path}"),
                "property_id": property_id,
                "unit": unit,
                "evidence_location": str(candidate.get("absolute_path") or ref),
                "sha256": sha256,
                "metadata": {
                    "ref": ref,
                    "score": candidate.get("score"),
                    "caveats": candidate.get("caveats", []),
                },
            }
        )
    return {
        "items": evidence,
        "covered_through": max(dates) if dates else coverage.get("covered_through"),
        "complete": coverage["complete"],
    }


def docsearch_searcher(search, *, properties: set[str] | tuple[str, ...] = ()) -> Callable:
    """Wrap the native ``docsearch.search(description, ...)`` callable."""

    def run(request, _case):
        return docsearch_result(search(request), properties=properties)

    return run


def _check_searchers(searchers: dict) -> None:
    if not isinstance(searchers, dict):
        raise SearchResultError("searchers must be a table of source names to search functions")
    for source, search in searchers.items():
        if source not in SOURCES:
            raise SearchResultError(f"Unknown evidence source: {source}")


def _validated_search_result(result: dict, source: str) -> dict:
    if not isinstance(result, dict):
        raise SearchResultError(f"{source} returned {type(result).__name__}, not a table")
    if set(result) != {"items", "covered_through", "complete"}:
        missing = sorted({"items", "covered_through", "complete"} - set(result))
        extra = sorted(set(result) - {"items", "covered_through", "complete"})
        raise SearchResultError(f"{source} result fields are wrong (missing={missing}, extra={extra})")
    items, through, complete = result["items"], result["covered_through"], result["complete"]
    if not isinstance(items, list):
        raise SearchResultError(f"{source} items must be a list")
    if not isinstance(complete, bool):
        raise SearchResultError(f"{source} complete must be yes/no")
    if through is not None:
        _valid_date(through, f"{source} covered_through")
    validated = []
    for number, item in enumerate(items):
        if not isinstance(item, dict):
            raise SearchResultError(f"{source} item {number} must be a table")
        missing = _EVIDENCE_REQUIRED - set(item)
        extra = set(item) - _EVIDENCE_REQUIRED - _EVIDENCE_OPTIONAL
        if missing or extra:
            raise SearchResultError(
                f"{source} item {number} fields are wrong (missing={sorted(missing)}, extra={sorted(extra)})"
            )
        for key in _EVIDENCE_REQUIRED - {"occurred_at"}:
            if not isinstance(item[key], str):
                raise SearchResultError(f"{source} item {number} {key} must be text")
        _valid_date(item["occurred_at"], f"{source} item {number} occurred_at")
        if not all(item[key] for key in ("evidence_id", "source_id", "kind")):
            raise SearchResultError(f"{source} item {number} has an empty required identity")
        for key in ("property_id", "unit", "sha256"):
            if key in item and item[key] is not None and not isinstance(item[key], str):
                raise SearchResultError(f"{source} item {number} {key} must be text or null")
        if "metadata" in item and item["metadata"] is not None and not isinstance(item["metadata"], dict):
            raise SearchResultError(f"{source} item {number} metadata must be a table or null")
        validated.append(dict(item))
    return {"items": validated, "covered_through": through, "complete": complete}


def _valid_date(value, label: str) -> None:
    if not isinstance(value, str) or not value:
        raise SearchResultError(f"{label} must be a date string")
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise SearchResultError(f"{label} is not an ISO date") from None


def _identify_place(text: str, properties) -> tuple[str | None, str | None]:
    named = _named_properties(text, set(properties))
    numbers = units(text)
    return (next(iter(named)) if len(named) == 1 else None, next(iter(numbers)) if len(numbers) == 1 else None)


def _document_date(candidate: dict) -> str:
    if candidate.get("occurred_at"):
        return str(candidate["occurred_at"])
    if candidate.get("modified_at"):
        return str(candidate["modified_at"])
    if isinstance(candidate.get("mtime_ns"), int):
        return datetime.fromtimestamp(candidate["mtime_ns"] / 1_000_000_000, LOCAL_TZ).isoformat()
    path = candidate.get("absolute_path")
    if isinstance(path, str) and Path(path).is_file():
        return datetime.fromtimestamp(Path(path).stat().st_mtime, LOCAL_TZ).isoformat()
    raise SearchResultError("docsearch candidate has no usable occurred_at or file modified time")


def _replay(job: dict) -> dict | None:
    if job.get("outcome") is None or not job.get("outputs"):
        return None
    saved = job["outputs"][0]
    if not isinstance(saved, dict):
        return None
    outcome = job["outcome"]
    response = {
        "outcome": outcome,
        "job_id": job["id"],
        "say": job["summary"],
    }
    if outcome == "needs_input":
        response["choices"] = saved.get("choices", [])
    else:
        response["case_id"] = job.get("case_id")
        response.update(saved)
    return response


def _question(found: dict, cases: list[dict]) -> tuple[str, list[dict]]:
    by_id = {case["id"]: case for case in cases}
    choices = [
        {"case_id": candidate["case_id"], "label": _label(by_id[candidate["case_id"]])}
        for candidate in found["candidates"][:3]
        if candidate["case_id"] in by_id
    ]
    if not choices:
        return "I don't have anything on that yet. Which property is it about?", []
    if len(choices) == 1:
        return f"Do you mean {choices[0]['label']}?", choices
    return "Which one: " + ", or ".join(choice["label"] for choice in choices) + "?", choices


def _label(case: dict) -> str:
    place = case["property_id"] + (f" unit {case['unit']}" if case["unit"] else "")
    return f"{place}, {case['title'][0].lower() + case['title'][1:]}"


def _answer(pack: dict, not_checked: list[str], unknown_coverage: list[str]) -> str:
    """A short spoken answer; detailed evidence stays in the context pack."""
    parts = []
    if pack["timeline"]:
        last = pack["timeline"][-1]
        parts.append(f"The latest I have is from {last['at'][:10]}, in {last['source']}: {last['event'].rstrip('.')}.")
    else:
        parts.append("I found nothing dated on this yet.")
    owed = pack["confirmed_obligations"]
    if owed:
        parts.append(
            "Still to do: "
            + "; ".join(item["text"].rstrip(".") for item in owed[:2])
            + (f"; and {len(owed) - 2} more" if len(owed) > 2 else "")
            + "."
        )
    if pack["candidate_obligations"]:
        parts.append(f"Is this still needed: {pack['candidate_obligations'][0]['text'].rstrip('.')}?")

    caveats = []
    if not_checked:
        caveats.append("I couldn't check " + " or ".join(not_checked))
    if unknown_coverage:
        caveats.append("coverage is unknown for " + ", ".join(unknown_coverage))
    review = []
    if pack["uncertain_evidence"]:
        review.append(f"{len(pack['uncertain_evidence'])} uncertain item")
    if pack["timeline_exclusions"]:
        review.append(f"{len(pack['timeline_exclusions'])} item from another case")
    if pack["pending_matches"]:
        review.append(f"{len(pack['pending_matches'])} possible action link")
    if review:
        caveats.append("kept " + " and ".join(review) + " for review")
    if caveats:
        sentence = "; ".join(caveats)
        parts.append(sentence[0].upper() + sentence[1:] + ".")
    return " ".join(parts)


def settle(kind: str, claims: list[dict]) -> dict:
    """Choose between sources that disagree, and keep the disagreement visible."""
    order = {source: number for number, source in enumerate(TRUST[kind])}
    ranked = sorted(
        sorted(claims, key=lambda claim: claim["as_of"], reverse=True),
        key=lambda claim: order.get(claim["source"], len(order)),
    )
    best = ranked[0]
    different = [
        claim
        for claim in ranked[1:]
        if claim["value"].casefold() != best["value"].casefold()
    ]
    newer = [claim for claim in different if claim["as_of"] > best["as_of"]]
    return {
        "value": best["value"],
        "source": best["source"],
        "as_of": best["as_of"],
        "different": different,
        "ask": (
            f"{best['source']} says {best['value']}, but {newer[0]['source']} says "
            f"{newer[0]['value']} more recently. Which is right?"
            if newer
            else None
        ),
    }


def suggest_case(message: dict, properties: set[str], memory) -> dict:
    """Suggest where a new email belongs; never create a case."""
    text = f"{message['subject']}\n{message['text']}"
    named, numbers = _named_properties(text, properties), units(text)
    if len(named) != 1 or len(numbers) > 1:
        reason = "no known property is named" if not named else "more than one property or unit is named"
        return {"outcome": "ask", "property_id": None, "unit": None, "cases": [], "reason": reason}
    prop, unit = named.pop(), next(iter(numbers), None)
    cases = [
        case["id"]
        for case in memory.cases()
        if case["property_id"] == prop
        and (not unit or not case["unit"] or case["unit"].casefold() == unit)
    ]
    where = "subject" if contains_phrase(message["subject"], prop) else "message"
    return {
        "outcome": "suggest",
        "property_id": prop,
        "unit": unit,
        "cases": cases,
        "reason": f"{prop} is named in the {where}",
    }
