"""PROPOSAL, not wired in. Target: core/winston_core/context.py

Context creation: one call that turns "what's happening with the Azores statements?" into a short
answer, its sources, and what Winston could not check.

A searcher is a function `(request, case) -> {"items": [...], "covered_through": date, "complete": bool}`.
Each item has the fields of CaseMemory.add_dated_evidence, without `source` and `case_id`.
"""
from __future__ import annotations

from winston_core.casefinder import _named_properties, find_case
from winston_core.words import contains_phrase, units

# Which platform to believe first, per kind of fact. Agreed with the user on 6 December 2026.
TRUST = {
    "records": ("WeConnectU", "Outlook", "SharePoint"),            # owners, tenants, properties, financials, invoices
    "people and dates": ("Outlook", "WeConnectU", "Teams"),        # contacts, calendar, who said what
    "final documents": ("SharePoint", "OneDrive", "approved PC folders"),
    "decisions": ("Teams", "Outlook", "SharePoint"),
}


def create_context(request_id: str, request: str, memory, records, searchers: dict, case_id: str | None = None) -> dict:
    """Find the case, look in each source, save dated evidence, and answer.

    If the answer is a question, call again with the same request_id and the chosen case_id.
    """
    job = records.start(request_id, "context_create", request)
    if case_id:
        case = next((c for c in memory.cases() if c["id"] == case_id), None)
        if not case:
            raise ValueError(f"Unknown case: {case_id}")
        why = ["the user chose this case"]
    else:
        found = find_case(request, memory, records)
        if found["outcome"] != "match":
            question, choices = _question(found, memory)
            records.finish(job["id"], "needs_input", question)
            return {"outcome": "needs_input", "job_id": job["id"], "say": question, "choices": choices}
        case, why = next(c for c in memory.cases() if c["id"] == found["case_id"]), found["why"]

    used, not_checked = [], []
    for source, search in searchers.items():
        try:
            result = search(request, case)
        except Exception as e:                      # one broken source must not lose the others
            memory.set_source_coverage(source, False, None, type(e).__name__)
            not_checked.append(source)
            continue
        for item in result["items"]:
            saved = memory.add_dated_evidence(**item, source=source, case_id=case["id"])
            if saved["relevance"] == "related":
                used.append(saved["evidence_id"])
        memory.set_source_coverage(source, True, result.get("covered_through"),
                                   "complete" if result["complete"] else "only part of it could be read")
        if not result["complete"]:
            not_checked.append(f"part of {source}")

    pack = memory.context_pack(case["id"], timeline_limit=20)
    say = _answer(pack, not_checked)
    outcome = "partial" if not_checked else "completed"
    records.finish(job["id"], outcome, say, case_id=case["id"], case_reason="; ".join(why), used=used)
    return {"outcome": outcome, "job_id": job["id"], "say": say, "case_id": case["id"], "why": why, "context": pack,
            "not_checked": not_checked}


def _question(found: dict, memory) -> tuple[str, list[dict]]:
    cases = {c["id"]: c for c in memory.cases()}
    choices = [{"case_id": c["case_id"], "label": _label(cases[c["case_id"]])} for c in found["candidates"][:3]]
    if not choices:
        return "I don't have anything on that yet. Which property is it about?", []
    if len(choices) == 1:
        return f"Do you mean {choices[0]['label']}?", choices
    return "Which one: " + ", or ".join(c["label"] for c in choices) + "?", choices


def _label(case: dict) -> str:
    place = case["property_id"] + (f" unit {case['unit']}" if case["unit"] else "")
    return f"{place}, {case['title'][0].lower() + case['title'][1:]}"


def _answer(pack: dict, not_checked: list[str]) -> str:
    """Three or four short sentences that also work when spoken. Details stay on the screen."""
    parts = []
    if pack["timeline"]:
        last = pack["timeline"][-1]
        parts.append(f"The latest I have is from {last['at'][:10]}, in {last['source']}: {last['event'].rstrip('.')}.")
    else:
        parts.append("I found nothing dated on this yet.")
    owed = pack["confirmed_obligations"]
    if owed:
        parts.append("Still to do: " + "; ".join(o["text"].rstrip(".") for o in owed[:2])
                     + (f"; and {len(owed) - 2} more" if len(owed) > 2 else "") + ".")
    if pack["candidate_obligations"]:
        parts.append(f"Is this still needed: {pack['candidate_obligations'][0]['text'].rstrip('.')}?")
    if not_checked:
        parts.append("I couldn't check " + " or ".join(not_checked) + ".")
    return " ".join(parts)


def settle(kind: str, claims: list[dict]) -> dict:
    """Choose between sources that disagree, and keep the disagreement visible.

    claims: [{"source": "WeConnectU", "value": "A Owner", "as_of": "2026-11-30"}]
    """
    order = {source: n for n, source in enumerate(TRUST[kind])}
    # Two stable sorts: newest first, then by trust. So trust decides, and date breaks a tie.
    ranked = sorted(sorted(claims, key=lambda c: c["as_of"], reverse=True), key=lambda c: order.get(c["source"], len(order)))
    best = ranked[0]
    different = [c for c in ranked[1:] if c["value"].casefold() != best["value"].casefold()]
    # An older trusted record may simply be behind. Say so; do not switch silently.
    newer = [c for c in different if c["as_of"] > best["as_of"]]
    return {"value": best["value"], "source": best["source"], "as_of": best["as_of"], "different": different,
            "ask": f"{best['source']} says {best['value']}, but {newer[0]['source']} says {newer[0]['value']} more recently. "
                   "Which is right?" if newer else None}


def suggest_case(message: dict, properties: set[str], memory) -> dict:
    """Suggest where a new email belongs. It creates nothing: the user confirms a new case.

    `properties` comes from the knowledge base at first, and from WeConnectU reports later.
    """
    text = f"{message['subject']}\n{message['text']}"
    named, numbers = _named_properties(text, properties), units(text)
    if len(named) != 1 or len(numbers) > 1:
        reason = "no known property is named" if not named else "more than one property or unit is named"
        return {"outcome": "ask", "property_id": None, "unit": None, "cases": [], "reason": reason}
    prop, unit = named.pop(), next(iter(numbers), None)
    cases = [c["id"] for c in memory.cases()
             if c["property_id"] == prop and (not unit or not c["unit"] or c["unit"].casefold() == unit)]
    where = "subject" if contains_phrase(message["subject"], prop) else "message"
    return {"outcome": "suggest", "property_id": prop, "unit": unit, "cases": cases, "reason": f"{prop} is named in the {where}"}
