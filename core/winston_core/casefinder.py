"""Work out which case a request belongs to, and say why.

A match needs the place (property name or a confirmed nickname, and no conflicting unit) and the
subject, or a phrase the user has confirmed for that case. Past jobs, close spellings and a subject
on its own only produce suggestions to ask about.
"""
from __future__ import annotations

from difflib import SequenceMatcher

from .casememory import CaseMemory
from .jobrecords import JobRecords
from .words import contains_phrase, normal, topic_words, units

CLOSE_SPELLING = 0.84


def find_case(request: str, memory: CaseMemory, records: JobRecords) -> dict:
    """Return outcome `match`, `ambiguous`, `ask` or `none`, with reasons for every candidate."""
    cases = memory.cases()
    asked_units = units(request)
    learned_cases = {item["target"]: item["phrase"] for item in records.lessons_in(request, "case")}
    nicknames = {item["target"]: item["phrase"] for item in records.lessons_in(request, "property")}
    named = _named_properties(request, {c["property_id"] for c in cases})
    earlier = {}
    for job in records.similar(request):
        if job["case_id"] and not job["corrections"]:
            earlier.setdefault(job["case_id"], job["id"])

    sure, maybe, ruled_out = [], [], []
    for case in cases:
        prop, why, score = case["property_id"], [], 0
        unit = (case["unit"] or "").casefold()
        learned = case["id"] in learned_cases
        place = prop in named or prop in nicknames
        if asked_units and unit and unit not in asked_units:
            if place or learned:
                ruled_out.append({"case_id": case["id"], "reason": f"the request is about unit "
                                  f"{', '.join(sorted(asked_units))}, this case is unit {case['unit']}"})
            continue
        if (named or nicknames) and not place:
            if learned:
                ruled_out.append({"case_id": case["id"], "reason": "the request names a different property"})
            continue
        if learned:
            score += 10
            why.append(f"the user confirmed that '{learned_cases[case['id']]}' means this case")
        if place:
            score += 4
            why.append(f"names {prop}" if prop in named else f"'{nicknames[prop]}' is a confirmed name for {prop}")
        if asked_units and unit:
            score += 2
            why.append(f"unit {case['unit']} matches")
        subject = topic_words(request) & (topic_words(memory.case_subject(case["id"])) - topic_words(prop))
        if subject:
            score += min(len(subject), 4)
            why.append("shares the subject: " + ", ".join(sorted(subject)))
        close = None if place or named or nicknames else _close_spelling(request, prop)
        if close:
            why.append(f"'{close}' looks like {prop}")
        if case["id"] in earlier:
            why.append(f"a similar earlier job ({earlier[case['id']]}) used this case")
        entry = {"case_id": case["id"], "title": case["title"], "score": score, "why": why}
        if learned or (place and subject):
            sure.append(entry)
        elif why:
            maybe.append(entry)

    def ranked(items):
        return sorted(items, key=lambda e: (-e["score"], e["case_id"]))

    sure, maybe = ranked(sure), ranked(maybe)
    if sure and (len(sure) == 1 or sure[0]["score"] > sure[1]["score"]) and not _several_places(named, asked_units):
        return {"outcome": "match", "case_id": sure[0]["case_id"], "why": sure[0]["why"],
                "candidates": sure + maybe, "ruled_out": ruled_out}
    outcome = "ambiguous" if sure else "ask" if maybe else "none"
    return {"outcome": outcome, "case_id": None, "why": [], "candidates": sure + maybe, "ruled_out": ruled_out}


def _several_places(named: set, asked_units: set) -> bool:
    """A request about two properties or two units should not be squeezed into one case."""
    return len(named) > 1 or len(asked_units) > 1


def _named_properties(request: str, properties: set[str]) -> set[str]:
    """Whole names only, and the longest when one name contains another."""
    hits = {p for p in properties if contains_phrase(request, p)}
    text = f" {normal(request)} "
    keep = set()
    for prop in sorted(hits, key=lambda p: -len(normal(p))):
        if f" {normal(prop)} " in text:
            keep.add(prop)
            text = text.replace(f" {normal(prop)} ", " | ")
    return keep


def _close_spelling(request: str, prop: str) -> str | None:
    words, size = normal(request).split(), len(normal(prop).split())
    best = max(((SequenceMatcher(None, " ".join(words[i:i + size]), normal(prop)).ratio(), " ".join(words[i:i + size]))
                for i in range(len(words) - size + 1)), default=(0, None))
    return best[1] if best[0] >= CLOSE_SPELLING else None
