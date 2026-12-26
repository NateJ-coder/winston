"""Which way a question on the Lookup page goes: Wikipedia for a plain "what is ...", the whole web for everything else.

Wikipedia is free, quoted word for word and needs no key (lookup_answers.py). Anything current, legal, local or about money
goes to the web (lookup_web.py), and so does a question Wikipedia has no answer to. The web needs the saved Claude key.
A question about his own files, mail, owners or tenants goes nowhere: it is for Find a file.
"""
from __future__ import annotations

import logging
import re
import threading
from collections import OrderedDict

from . import browserai, lookup_answers, lookup_web, paths

log = logging.getLogger("winston.lookup")

NEEDS_WEB = re.compile(r"""\b(?:today|tonight|now|currently?|latest|recent(?:ly)?|newest?|news|this[ ](?:year|month|week)|last[ ](?:year|month|week)|20[2-9]\d
    |prices?|costs?|how[ ]much|rates?|tariffs?|fees?|salary|exchange|laws?|legal(?:ly)?|acts?|regulations?|rules?|bylaws?|by-laws?|allowed|require[ds]?|entitled
    |deadlines?|due|opening[ ]hours|near(?:by|est)?|weather|load.?shedding|who(?:'s| is)|best|better|versus|vs|compared?|recommend|difference[ ]between
    |south[ ]africa[n]?|johannesburg|gauteng|cape[ ]town|pretoria|csos|sars|eskom|popia|body[ ]corporates?|sectional[ ]title)\b""", re.I | re.X)
BASIC = re.compile(r"(?:what|who|where|why|how|when|tell me about)\b", re.I)
HIS_OWN = re.compile(r"""\b(?:my|our)\s+(?:\w+\s+){0,2}(?:e-?mails?|inbox|files?|folders?|documents?|tenants?|owners?|statements?|invoices?|reports?|calendar|diary|tasks?|bank|accounts?)\b
    |\bunit\s+\d+|^(?:please\s+)?(?:find|open|send|draft|attach|print)\b""", re.I | re.X)
NO_KEY = "To search the whole web I need a Claude key. Nate can add it in Settings."


# ------------------------------------------------------------------ the YouTube key, kept like the Claude key
def _key_file():
    return paths.data_dir() / "youtube-key.dpapi"


def save_youtube_key(key: str):
    import win32crypt
    if not re.fullmatch(r"AIza[\w-]{35}", key.strip()):
        raise ValueError("That doesn't look like a Google API key.")
    _key_file().write_bytes(win32crypt.CryptProtectData(key.strip().encode(), "Winston YouTube", None, None, None, 1))


def youtube_key() -> str:
    try:
        import win32crypt
        return win32crypt.CryptUnprotectData(_key_file().read_bytes(), None, None, None, 1)[1].decode()
    except Exception:                       # not saved, or not readable by this user: videos are an extra, never a reason to fail
        return ""


def youtube_key_saved() -> bool:
    return _key_file().is_file()


def forget_youtube_key():
    _key_file().unlink(missing_ok=True)


# ------------------------------------------------------------------ answering
class Desk:
    """Remembers the last few answers, so "and what about flats?" is understood. Nothing is written to disk."""

    def __init__(self):
        self.answers, self.lock = OrderedDict(), threading.Lock()

    def ask(self, question, previous=None) -> dict:
        """{"result": ...} or {"message": ...}, in the shape the page draws."""
        question = re.sub(r"\s+", " ", question).strip() if isinstance(question, str) else ""
        if not question or len(question) > lookup_answers.MAX_QUESTION:
            return lookup_answers.ask(question)
        if HIS_OWN.search(question):
            return {"message": "That sounds like something of your own, so I haven't sent it out. Use Find a file on Today, or ask without the names."}
        previous = previous.get("id") if isinstance(previous, dict) else previous
        with self.lock:
            earlier = self.answers.get(previous)
        try:
            key = browserai.load_key()
        except browserai.BrowserProblem as problem:
            log.warning("Lookup has no key: %s", problem)
            key = ""
        from_web = str(previous or "").startswith("web:")
        plain = bool(BASIC.match(question)) and not NEEDS_WEB.search(question) and not from_web
        found, said, tried = None, "", False
        if plain or not key:
            tried, answer = True, lookup_answers.ask(question, None if from_web else previous)
            found, said = answer.get("result"), answer.get("message", "")
        if not found and key:
            try:
                before = (earlier["question"], " ".join(s["text"] for c in earlier["chapters"] for s in c["sentences"])) if earlier else None
                found = lookup_web.search(question, key, before=before)
                said = "I searched the web and found nothing that clearly answers that, so I'd rather not guess. Try asking it another way."
            except lookup_web.SearchFailed as problem:
                log.warning("The web search failed (%s)", getattr(problem, "code", "no reply"))
                said = str(problem)
                if not tried:
                    found = lookup_answers.ask(question, previous).get("result")
        if not found:
            return {"message": said if key else f"{said} {NO_KEY}"}
        self._show(found)
        with self.lock:
            self.answers[found["id"]] = found
            while len(self.answers) > 12:
                self.answers.popitem(last=False)
        return {"result": found}

    @staticmethod
    def _show(found):
        """Pictures and videos that go with the answer. Without them the answer still stands."""
        about = found["sources"]["wikipedia"]["title"] if found["id"].startswith("wikipedia:") else ""
        try:
            lookup_web.add_media(found, youtube_key(), about, about)
        except Exception:
            log.exception("Lookup could not add pictures")
            found.setdefault("media", [])
            found.pop("wants", None), found.pop("seen_videos", None)
