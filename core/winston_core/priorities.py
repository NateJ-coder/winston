"""Rank tasks and case obligations with plain rules, and always show the reasons.

Nothing here is learned silently. The user can add important people and words, and pin an item.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from .casememory import LOCAL_TZ, CaseMemory, _local
from .tasks import Tasks
from .words import contains_phrase, normal

URGENT, HIGH, NORMAL = 60, 35, 15
# Fire paperwork is not a fire. These words are set aside before the danger words are looked for.
NOT_DANGER = ("fire extinguisher", "fire extinguishers", "fire equipment", "fire certificate", "fire drill", "fire door",
              "fire doors", "fire hydrant", "fire hydrants", "fire hose", "fire insurance", "fire inspection", "fire safety", "fire plan")


@dataclass
class Rules:
    """Points per rule. `people` matches who asked (name or address); `words` matches the task text."""
    people: dict[str, int] = field(default_factory=dict)
    words: dict[str, int] = field(default_factory=dict)
    danger: tuple = ("burst pipe", "burst geyser", "gas leak", "fire", "flood", "flooding", "no water", "no electricity",
                     "no power", "break in", "injured", "emergency")
    legal: tuple = ("attorney", "attorneys", "lawyer", "lawyers", "summons", "court", "letter of demand", "ombud", "csos",
                    "legal action", "breach")
    money: tuple = ("invoice", "invoices", "payment", "pay", "refund", "arrears", "overdue account", "levy", "levies",
                    "disconnection", "quote", "penalty")


def score(item: dict, today: date, rules: Rules) -> dict:
    """Points, level and the reasons for one item."""
    points, why = 0, []

    def add(n, reason):
        nonlocal points
        points += n
        why.append({"points": n, "reason": reason})

    if item.get("due_at"):
        days = (date.fromisoformat(item["due_at"]) - today).days
        if days < 0:
            add(45 + min(-days, 10), f"overdue by {-days} day{'s' if days != -1 else ''}")
        elif days == 0:
            add(45, "due today")
        elif days <= 2:
            add(30, "due tomorrow" if days == 1 else "due in 2 days")
        elif days <= 7:
            add(15, f"due in {days} days")
    for words, n, label in ((rules.danger, 100, "safety or essential service"), (rules.legal, 35, "legal risk"),
                            (rules.money, 15, "money involved")):
        text = normal(item["text"])
        if words is rules.danger:
            for calm in NOT_DANGER:
                text = f" {text} ".replace(f" {calm} ", " ").strip()
        hit = next((w for w in words if contains_phrase(text, w)), None)
        if hit:
            add(n, f"{label} ('{hit}')")
    asked_by = item.get("asked_by") or ""
    person = max((p for p in rules.people if contains_phrase(asked_by, p)), key=lambda p: rules.people[p], default=None)
    if person:
        add(rules.people[person], f"asked by {person}")
    for word, n in rules.words.items():
        if contains_phrase(item["text"], word):
            add(n, f"your rule for '{word}'")
    waited = (today - _local(item["asked_at"]).date()).days
    if waited >= 3:
        add(min(waited, 15), f"waiting {waited} days")
    if item["status"] == "waiting":
        add(-20, f"waiting on {item.get('waiting_on') or 'someone else'}")
    level = "urgent" if points >= URGENT else "high" if points >= HIGH else "normal" if points >= NORMAL else "low"
    if item.get("pinned"):
        why.insert(0, {"points": 0, "reason": "you put this first"})
    return item | {"points": points, "level": level, "why": why}


def rank(items: list[dict], today: date, rules: Rules | None = None) -> list[dict]:
    scored = [score(item, today, rules or Rules()) for item in items]
    return sorted(scored, key=lambda i: (not i.get("pinned"), -i["points"], i["due_at"] or "9999", i["asked_at"], i["id"]))


def brief(memory: CaseMemory, tasks: Tasks, now: datetime, rules: Rules | None = None, limit: int = 5) -> dict:
    """The day's list. Unconfirmed items are kept apart so a guess never looks like a duty."""
    today = now.astimezone(LOCAL_TZ).date()
    items = [t | {"kind": "task"} for t in tasks.current()] + memory.open_actions()
    unsure = [i for i in items if i["status"] in ("candidate", "to_confirm")]
    active = rank([i for i in items if i not in unsure], today, rules)
    coverage = memory.coverage()
    return {
        "date": today.isoformat(),
        "first": active[:limit],
        "more": active[limit:],
        "to_confirm": rank(unsure, today, rules),
        "closures_to_check": [c for case in memory.cases() for c in memory.closure_review(case["id"])],
        "sources_behind": [f"{c['source']}: covered to {c['covered_through']}" for c in coverage
                           if c["covered_through"] and c["covered_through"] < today.isoformat()],
        "sources_missing": [c["source"] for c in coverage if not c["covered_through"]],
    }


def as_text(result: dict) -> str:
    """Plain wording for the screen, a message or speech."""
    lines = [f"Today, {result['date']}"]
    for n, item in enumerate(result["first"], 1):
        lines.append(f"{n}. [{item['level']}] {item['text']}")
        lines.append("   Why: " + ("; ".join(w["reason"] for w in item["why"]) or "nothing pressing"))
    if not result["first"]:
        lines.append("Nothing confirmed is waiting for you.")
    if result["more"]:
        lines.append(f"And {len(result['more'])} more.")
    if result["to_confirm"]:
        lines.append("Please confirm whether these are still needed:")
        lines += [f"- {item['text']}" for item in result["to_confirm"]]
    if result["closures_to_check"]:
        lines.append("Marked done, but worth checking:")
        lines += [f"- {c['text']} {c['reason']}" for c in result["closures_to_check"]]
    if result["sources_behind"] or result["sources_missing"]:
        lines.append("Not fully up to date. " + "; ".join(
            result["sources_behind"] + [f"{s}: not connected" for s in result["sources_missing"]]))
    return "\n".join(lines)
