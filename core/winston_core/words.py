"""Small text helpers shared by job records and the case finder."""
from __future__ import annotations

import re

UNIT = re.compile(r"\b(?:unit|flat|apartment|section)\s*(?:no\.?\s*)?(\d+[a-z]?)\b", re.I)
_PLAIN = set("""
a about again all an and any are as at be been by can could did do does for from get give had has have he her him his
how i in into is it its last me my need needs new no not of on or our out please send she so some than that the their
them then there these they this to up us was we were what when where which who will with would you your
email emails find follow handle help latest make message prepare reply sort today tomorrow
unit flat apartment section owner tenant property case matter request
""".split())


def normal(text: str) -> str:
    """Lower case words and numbers separated by single spaces."""
    return " ".join(re.findall(r"[^\W_]+", text.casefold()))


def contains_phrase(text: str, phrase: str) -> bool:
    """Whole words only: 'unit 1' is not in 'unit 13'."""
    phrase = normal(phrase)
    return bool(phrase) and f" {phrase} " in f" {normal(text)} "


def units(text: str) -> set[str]:
    return {u.casefold() for u in UNIT.findall(text)}


def topic_words(text: str) -> set[str]:
    """Subject words, with plain plurals reduced. Numbers and filler words are left out."""
    out = set()
    for word in normal(text).split():
        if len(word) < 3 or word in _PLAIN or any(c.isdigit() for c in word):
            continue
        out.add(word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word)
    return out
