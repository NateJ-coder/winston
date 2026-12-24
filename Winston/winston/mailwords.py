"""Draft or send? The one place that decides, for the PC and the Pi alike (the Pi has its own copy beside its programs).

"Draft an email" is written and stays unsent. "Send an email" is written and comes up on his PC to go out. Only the words he
uses for the request count, never what the email itself says, and when it isn't clear it is a draft: a draft can still be
sent, a sent email can't be taken back.
"""
from __future__ import annotations

import re

TEACH = "Say “draft an email” and I write it without sending it. Say “send an email” and I bring it up for you to check, then it goes."
EXAMPLE = "Tell me who it's for and what to say, like “Draft an email to Antonio saying the plumber comes on Friday”. Start with “Send” when you want it to go."

CONTENT = re.compile(r"\b(?:saying|that says|which says|to say|telling|to tell|asking|to ask|letting|to let)\b|[:\n“\"]", re.I)
# "don't send it yet" counts wherever he says it. "Don't send the invoice" may be what the email says.
HOLD = re.compile(r"\b(?:do not|don'?t|without|before|not)\s+(?:you\s+)?send(?:ing)?\s+(?:it|this|that one|the (?:e-?mail|mail|draft)|anything|yet)\b(?:\s+yet\b)?"
                  r"|\bdon'?t send\s*[.!]?$|\bnot (?:to )?send\s*[.!]?$|\bwithout sending\b", re.I)
TO_HIM = re.compile(r"\bsend(?:ing)? (?:it |that |this |them )?(?:back |through |over )?(?:to )?(?:me|us)\b", re.I)
AS_DRAFT = re.compile(r"\bsend(?:ing)?\s+(?:over |through )?a draft\b|\bas a draft\b", re.I)
SEND = re.compile(r"\bsend(?:ing)?\b", re.I)
DRAFT = re.compile(r"\bdraft(?:ing|ed)?\b", re.I)

LAST = re.compile(r"(?:(?:ok(?:ay)?|yes|great|perfect|good|right|please|now|you can|go ahead and)[\s,.!]+)*"
                  r"send (?:it|that|this|the (?:draft|e-?mail|mail)|that (?:draft|e-?mail|mail)|my (?:draft|e-?mail))"
                  r"(?:[\s,]+(?:off|now|please|then|to (?:him|her|them)))*[\s.!]*", re.I)
MAIL = r"(?:e-?mail|mail)"
ASKED = re.compile(rf"^\s*(?:(?:please|winston|hey|ok(?:ay)?|can you|could you|would you|will you|i want you to|i'd like you to|let'?s)[\s,]+)*"
                   rf"(?:(?P<verb>draft|send|write|prepare|compose|type)\s+(?:out\s+|up\s+|off\s+)?(?:an?\s+|the\s+|this\s+)?(?:quick\s+|short\s+|new\s+)*{MAIL}\b"
                   rf"|(?:draft|send)\s+(?P<who>[^:\n]{{1,80}}?)\s+an?\s+{MAIL}\b|{MAIL}\s+(?=\S))(?P<rest>.*)$", re.I | re.S)
START = re.compile(r"[\s,]*(?:\b(?:saying|that says|which says|to say)\b(?:\s+that\b)?|(?P<that>\bthat\b)|:|\n|(?=\b(?:asking|telling|letting)\b))\s*", re.I)
ABOUT = re.compile(r"\s+(?:about|regarding|re|with (?:the )?subject)\b:?\s+", re.I)


def _straight(text: str) -> str:
    return str(text or "").replace("’", "'")


def wish(text: str) -> str:
    """"draft", "send", or nothing when he said neither."""
    text = _straight(text).strip()
    if HOLD.search(text):
        return "draft"
    found = CONTENT.search(text)
    head = TO_HIM.sub(" ", text[:found.start()] if found else text)
    if AS_DRAFT.search(head):
        return "draft"
    if SEND.search(head):
        return "send"
    return "draft" if DRAFT.search(head) else ""


def send_last(text: str) -> bool:
    """"Send it", about the draft he has just had."""
    return bool(LAST.fullmatch(_straight(text).strip()))


def request(text: str) -> dict | None:
    """An email he asks for in one line: {"then", "to", "subject", "message"}. Missing parts are empty. None when it isn't one."""
    text = _straight(text)
    found = ASKED.match(text)
    if not found:
        return None
    rest = found["rest"]
    if found["who"]:
        rest = " to " + found["who"] + rest
    elif not found["verb"]:                              # "email Antonio that ..."
        rest = " to " + rest
    begins = START.search(rest)
    head, message = (rest[:begins.start()], rest[begins.end():]) if begins else (rest, "")
    message = HOLD.sub("", message).strip(" \"“”") if HOLD.search(message) else message.strip(" \"“”")
    message = re.sub(r"[\s,.]+(?:but|and)\s*$", "", message)
    if asks := re.match(r"(?:asking|telling|letting)\s+(?:(?:him|her|them)\s+)?(?:know\s+)?(?:that\s+)?", message, re.I):
        kind = message[:3].casefold()
        message = ("I'd like to ask " if kind == "ask" else "") + message[asks.end():]
    about = ABOUT.split(head, maxsplit=1)
    to = re.sub(r"^\s*(?:to|for)\s+", "", about[0], flags=re.I).strip(" ,.")
    return {"then": wish(text) or "draft", "to": to, "subject": about[1].strip(" ,.") if len(about) > 1 else "", "message": message.strip()}
