"""PROPOSAL, not wired in. Target: core/winston_core/away.py

Away mode: what deserves a call, what deserves a WhatsApp, and what waits for the summary.
It contacts only him. It never answers anyone else.

The WhatsApp provider's signature check comes first, in the web handler, with the provider's own library.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

WINDOW = timedelta(hours=24)          # WhatsApp allows free-form messages only this long after his last one
CALL_GAP = timedelta(minutes=30)
YES = {"yes", "y", "yes please", "ok", "okay", "go ahead", "approve", "ja"}
NO = {"no", "n", "no thanks", "stop", "cancel", "leave it", "nee"}


def decide(item: dict, now: datetime, state: dict) -> dict:
    """`item` comes from priorities.rank. state = {"told": {id: level}, "last_call": datetime | None, "quiet": bool}"""
    reason = "; ".join(w["reason"] for w in item["why"]) or "nothing pressing"
    if state["told"].get(item["id"]) == item["level"]:
        return {"how": "wait", "reason": "already told him"}
    if any("safety" in w["reason"].casefold() for w in item["why"]):        # rings through quiet hours
        recent = state["last_call"] and now - state["last_call"] < CALL_GAP
        return {"how": "message" if recent else "call", "reason": reason}
    if item["level"] == "urgent" and not state["quiet"]:
        return {"how": "message", "reason": reason}
    return {"how": "wait", "reason": reason}


def message(item: dict, number: int, last_heard: datetime | None, now: datetime) -> dict:
    """Short, because it shows on a locked phone. Names and details wait until he replies."""
    if last_heard is None or now - last_heard >= WINDOW:
        # Only a template approved beforehand gets through. His reply opens the window again.
        return {"template": "winston_needs_you", "text": None}
    why = item["why"][0]["reason"] if item["why"] else "it needs you"
    return {"template": None, "text": f"Winston: something urgent came in ({why}). Reply {number} for details."}


def accept(event: dict, seen: set[str], allowed: set[str]) -> dict:
    """An incoming message. Providers deliver some twice, and only his number may give instructions."""
    if event["from"] not in allowed:
        return {"outcome": "ignored"}
    if event["id"] in seen:                     # keep `seen` on disk, so a restart does not repeat work
        return {"outcome": "repeat"}
    seen.add(event["id"])
    return {"outcome": "request", "request_id": f"whatsapp-{event['id']}", "text": event["text"]}


def reply(text: str, waiting: list[dict]) -> dict:
    """Match his reply to a question. waiting = [{"number": 1, "label": "the reply to the attorney"}]

    "Yes" with two questions open must not approve the wrong one.
    """
    words = re.findall(r"\w+", text.casefold())
    numbers = [w for w in words if w.isdigit()]
    rest = " ".join(w for w in words if not w.isdigit())
    answer = "yes" if rest in YES else "no" if rest in NO else None
    if len(numbers) == 1 and (answer or not rest):
        chosen = next((w for w in waiting if w["number"] == int(numbers[0])), None)
        if chosen:
            return {"outcome": answer or "details", "item": chosen}
    if answer and waiting:
        if len(waiting) == 1 and not numbers:
            return {"outcome": answer, "item": waiting[0]}
        return {"outcome": "ask", "say": f"Which one? Reply {answer.upper()} and the number: "
                + ", ".join(f"{w['number']} for {w['label']}" for w in waiting) + "."}
    return {"outcome": "new_request", "text": text}


def welcome_back(told: list[dict], waited: list[dict]) -> str:
    """One summary when he returns, not a replay of every message."""
    if not told and not waited:
        return "Welcome back. Nothing needed you."
    parts = []
    if told:
        parts.append("I messaged you about: " + "; ".join(i["text"] for i in told[:3]) + ".")
    if waited:
        parts.append(f"{len(waited)} could wait. The first is: {waited[0]['text']}.")
    return "Welcome back. " + " ".join(parts)
