"""Draft or send? The one place that decides, for the PC and the Pi alike (the Pi has its own copy beside its programs).

"Draft an email" is written and stays unsent. "Send an email" is written and sent: when he says it, that is his yes, and he
isn't asked again. So this has to be sure he said it. Only the words he uses for the request count, never what the email
itself says. "Don't send it", "let me see it first", "tomorrow", an attachment, or a question is not a yes.
"""
from __future__ import annotations

import re

EXAMPLE = "Tell me who it’s for and what to say, like “Draft an email to Antonio saying the plumber comes on Friday”. Start with “Send” and it goes straight away."


CONTENT = re.compile(r"\b(?:saying|that says|which says|to say|telling|to tell|asking|to ask|letting|to let)\b|[:\n“\"]", re.I)
# "don't send it yet" counts wherever he says it. "Don't send the invoice" may be what the email says.
HOLD = re.compile(r"\b(?:do not|don'?t|without|before|not)\s+(?:you\s+)?send(?:ing)?\s+(?:it|this|that one|the (?:e-?mail|mail|draft)|anything|yet)\b(?:\s+yet\b)?"
                  r"|\bdon'?t send\s*[.!]?$|\bnot (?:to )?send\s*[.!]?$|\bwithout sending\b", re.I)
NOT_YET = re.compile(r"\b(?:let|show) me\b[^.!?]{0,30}\b(?:see|check|read|look|first)\b|\b(?:show|read) (?:it|that) (?:to )?me\b"
                     r"|\b(?:after|once|when|until|unless) i(?:'ve| have|'m| am)?\b[^.!?]{0,25}\b(?:check|checked|read|seen|look|looked|say|said|approve|approved|happy|ready)\b"
                     r"|\bcheck with me\b|\bshow me (?:it|that|the (?:draft|e-?mail))\b", re.I)
NEVER = re.compile(r"\b(?:don'?t|do not|never|not|no need to|without|before|instead of)\s+(?:\w+\s+){0,2}?send(?:ing)?\b", re.I)
ASKING = re.compile(r"^\W*(?:did|have|has|had|how|should|shall|what|why|who|where|when|which|is|was|were|do|does|if)\b", re.I)
LATER = re.compile(r"\b(?:tomorrow|tonight|later|next (?:week|month)|this (?:afternoon|evening)|(?:on|this|next) (?:mon|tues|wednes|thurs|fri|satur|sun)day"
                   r"|at \d{1,2}(?:[:h.]\d\d)?\s*(?:am|pm)?|in (?:an?|\d+|half an) (?:hours?|minutes?|days?))\b", re.I)
ATTACH = re.compile(r"\battach(?:ed|ing|ment|ments)?\b", re.I)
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


def _head(text: str) -> str:
    """The part that asks, without what the email says or is about."""
    found = CONTENT.search(text)
    head = text[:found.start()] if found else text
    about = ABOUT.search(head)
    return TO_HIM.sub(" ", head[:about.start()] if about else head)


FILE = r"(?:file|document|doc|pdf|spreadsheet|sheet|picture|photo|scan|report|statement|letter|invoice|quote|one)"
THAT_FILE = re.compile(rf"\b(?:send|e-?mail|forward|attach)\s+(?:(?!(?:that|this|the|it|saying|an?)\b)[\w.'@+-]+\s+){{0,4}}?"
                       rf"(?:(?:that|this)\s+(?:(?!(?:that|this)\b)\w+\s+)?{FILE}\b|the\s+(?:first|second|third)\b|the\s+(?:file|one)\b|(?:it|that|this)(?=\s*(?:to\b|please\b|now\b|[.,!?]|$)))", re.I)


def that_file(text: str) -> bool:
    """"Send that file to Nate", "email him the second one": a file he was just told about, not named again."""
    return bool(THAT_FILE.search(_head(_straight(text))))


def held(text: str) -> str:
    """Why an email he wants sent can't go straight away, when it's something Winston can't do yet."""
    text = _straight(text)
    if ATTACH.search(text):
        return "I’ll find the file and attach it, and leave the email as a draft. I’ll tell you which file it is before anything goes."
    return "I can’t send at a set time yet, so I’ve left it as a draft." if LATER.search(_head(text)) else ""


def wish(text: str) -> str:
    """"send" only when he plainly said so, "draft" when he said that or held it back, or nothing when he said neither."""
    text = _straight(text).strip()
    head = _head(text)
    if HOLD.search(text) or AS_DRAFT.search(head):
        return "draft"
    if SEND.search(head):
        if ASKING.match(text):
            return ""
        return "draft" if NOT_YET.search(text) or NEVER.search(head) or held(text) else "send"
    return "draft" if DRAFT.search(head) else ""


def names_them(to: str, words) -> bool:
    """He named everyone it goes to himself. A name or address that isn't in his own words was somebody else's idea."""
    said = _straight(" ".join(words)).casefold()
    asked = set(re.findall(r"[\w.+'@-]+", _straight(to).casefold())) - {"and", "at", "to"}
    return bool(asked) and all(re.search(rf"(?<![\w.+@-]){re.escape(word.strip('.'))}(?![\w@-])", said) for word in asked)


def send_last(text: str) -> bool:
    """"Send it", about the draft he has just had."""
    return bool(LAST.fullmatch(_straight(text).strip()))


def _without_asides(message: str) -> str:
    """"..., but let me see it first" at the end is for Winston, not for the person he writes to."""
    ends = list(re.finditer(r"[\s,;]+(?:but|and|then)\s+|[.!?]\s+|[\s,;]+(?=(?:once|after|until|unless|when)\s+i\b)", message, re.I))
    for end in reversed(ends):
        last = message[end.end():]
        if NOT_YET.search(last) and re.search(r"\b(?:it|that|(?:the|your) (?:e-?mail|mail|draft))\b", last, re.I) and message[:end.start()].strip():
            return message[:end.start() + (end[0][0] in ".!?")].strip()
        if end[0][0] in ".!?":
            break
    return message


# "Email Nate the practice note": a file by its name, and nothing else said. With a verb in it, it is a message instead.
FILE_ONLY = re.compile(r"^\W*(?:winston\W+)?(?:(?:please|can you|could you|will you|would you)\s+)*(?:e-?mail|send|forward)\s+(?:to\s+)?"
                       r"(?P<who>(?!(?:me|us|an?|the|it|this|that|them|my|our|off)\b)[\w.'@+-]+(?:\s+(?!(?:the|my|our)\b)[\w.'@+-]+){0,4}?)\s+"
                       r"(?:the|my|our)\s+(?P<file>[^,.;:!?\n]{3,80}?)(?:\s+please)?\s*[.!?]*\s*$", re.I)
# "Send the Candy test file to Nate": the same, the other way round. "The", "my" or a word like "file" has to be there: "send thanks to Nate" is no file.
FILE_TO = re.compile(r"^\W*(?:winston\W+)?(?:(?:please|can you|could you|will you|would you)\s+)*(?:e-?mail|send|forward)\s+"
                     rf"(?P<file>(?:(?:the|my|our)\s+(?!(?:first|second|third|one|file|draft|e-?mail|mail)\s+to\b)[^,.;:!?\n]{{3,80}}?|(?!(?:that|this|the|it|an?)\b)[^,.;:!?\n]{{2,80}}?\s{FILE}))\s+to\s+"
                     r"(?P<who>(?!(?:me|us|the|it|this|that|them|my|our)\b)[\w.'@+-]+(?:\s+[\w.'@+-]+){0,3}?)(?:\s+please)?\s*[.!?]*\s*$", re.I)
SAYS = re.compile(r"\b(?:is|are|was|were|will|has|have|had|can|must|should|that|saying|telling|asking|about|came|comes?|needs?|isn'?t|won'?t|an?|with|e-?mail|message|attach\w*|enclos\w*)\b", re.I)
WITH_FILE = re.compile(r"[\s,]+with\s+[^,]{2,80}?\s+(?:attached|enclosed)\b|[\s,]+(?:and\s+)?(?:attach|enclos)(?:e|ing)?\b.*$", re.I)


def file_only(text: str):
    """(who, which file) when that is all he said, or None."""
    text = _straight(text)
    if that_file(text) or send_last(text):
        return None
    for found in (FILE_ONLY.match(text), FILE_TO.match(text)):
        if found and not SAYS.search(found["who"] + " " + found["file"]) and not DRAFT.search(found["file"]):
            return found["who"], re.sub(r"^(?:the|my|our)\s+", "", found["file"], flags=re.I)
    return None


def request(text: str) -> dict | None:
    """An email he asks for in one line: {"then", "to", "subject", "message"}. Missing parts are empty. None when it isn't one."""
    text = _straight(text)
    found = ASKED.match(text)
    if not found:
        return None
    if only := file_only(text):
        return {"then": "draft", "to": only[0], "subject": only[1], "message": f"Please find the {only[1]} attached."}
    rest = found["rest"]
    if found["who"]:
        rest = " to " + found["who"] + rest
    elif not found["verb"]:                              # "email Antonio that ..."
        rest = " to " + rest
    begins = START.search(rest)
    head, message = (rest[:begins.start()], rest[begins.end():]) if begins else (rest, "")
    file, head = bool(WITH_FILE.search(head)), WITH_FILE.sub("", head)          # which file is read from his words later; it is no part of the name
    message = HOLD.sub("", message).strip(" \"“”") if HOLD.search(message) else message.strip(" \"“”")
    message = re.sub(r"[\s,.]+(?:but|and)\s*$", "", message)
    message = _without_asides(message)
    if asks := re.match(r"(?:asking|telling|letting)\s+(?:(?:him|her|them)\s+)?(?:know\s+)?(?:that\s+)?", message, re.I):
        kind = message[:3].casefold()
        message = ("I'd like to ask " if kind == "ask" else "") + message[asks.end():]
    about = ABOUT.split(head, maxsplit=1)
    to = re.sub(r"^\s*(?:to|for)\s+", "", about[0], flags=re.I).strip(" ,.")
    if file and not message.strip():
        message = "Please see the attached file."
    return {"then": wish(text) or "draft", "to": to, "subject": about[1].strip(" ,.") if len(about) > 1 else "", "message": message.strip()}
