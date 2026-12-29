"""Files he asks to go with an email.

Only his own words can ask for one: the words he said or typed for this request, which the Pi passes along beside the request.
Nothing an email, a document, a web page or the model says can add a file. A file is found the way a search finds it, inside the
folders he has given Winston and nowhere else. When it isn't clear which file he means he is asked, and the email is not written.
The email stays a draft that names every file and its size; "send it" then sends exactly those bytes, whatever has happened to
the file on disk since.
"""
from __future__ import annotations

import hashlib
import mimetypes
import re
from pathlib import Path

from .. import docsearch, fileindex, finder, mailwords, reach

MOST, LIMIT, CLEARLY = 3, 3 * 1024 * 1024, 1.3      # Outlook's draft upload takes 3 MB a file; a second file nearly as likely means ask
CHANNELS = ("desk", "whatsapp", "app", "his voice")
MENTION = re.compile(r"\b(?:attach\w*|enclos\w*)\b", re.I)
THE = r"(?:the |my |our |a |an |that |this )?"
ENDS = r"(?= to (?:it|(?:the|an|that|this|my) e-?mail)\b| (?:and|then) (?:send|say|tell|draft|write|e-?mail)\b| (?:saying|telling|asking)\b|[,.;:!?\n]|$)"
SAID = (
    re.compile(r"\bwith " + THE + r"(?P<q>[^,.;:!?\n]{2,80}?) (?:attached|enclosed)\b", re.I),
    re.compile(r"\b(?:attach|attaching|enclose|enclosing) " + THE + r"(?P<q>[^,.;:!?\n]{3,80}?)" + ENDS, re.I),
    re.compile(r"(?:^|[,.;:!?\n] ?|\band )" + THE + r"(?P<q>[^,.;:!?\n]{3,80}?) (?:is |are )?(?:attached|enclosed)\b", re.I),
)
VAGUE = re.compile(r"^(?:it|this|that|them|those|these|one|something|(?:a |the |some |my )?(?:files?|documents?|attachments?|things?|pdfs?))$", re.I)


class Unknown(Exception):
    """Something only he can tell us. The message is what he is told; the email is not written."""


def his_words(params) -> list:
    """What he himself said for this request, or nothing."""
    yes = params.get("_consent")
    words = yes.get("words") if isinstance(yes, dict) and yes.get("channel") in CHANNELS else None
    return [w for w in words if isinstance(w, str)] if isinstance(words, list) else []


def asked(words) -> list:
    """The files he asked for, each in his own words. Nothing when he didn't mention attaching anything."""
    said = next((w for w in words if MENTION.search(w)), None)
    if said is None:
        only = next(filter(None, map(mailwords.file_only, words)), None)          # "email Nate the practice note"
        return [only[1]] if only else []
    text = " ".join(said.replace("’", "'").split())
    found = next((m.group("q") for m in (pattern.search(text) for pattern in SAID) if m), "")
    parts = [" ".join(p.split()).strip(" '\"") for p in re.split(r"\s+(?:and|plus)\s+(?=(?:the|my|our|a|an)\s)", found, flags=re.I)]
    parts = [re.sub(r"^(?:the|my|our|a|an)\s+", "", p, flags=re.I) for p in parts if p]
    if not parts or any(VAGUE.match(p) for p in parts):
        raise Unknown("Which file should I attach? Tell me its name, like “send Nate an email with the December levy statement attached”.")
    if len(parts) > MOST:
        raise Unknown(f"That's more files than I attach to one email. Please keep it to {MOST}, or add the rest yourself in Outlook.")
    return parts


def size(count: int) -> str:
    return f"{count} bytes" if count < 1024 else f"{round(count / 1024)} KB" if count < 1024 * 1024 else f"{count / 1024 / 1024:.1f} MB"


def named(files) -> str:
    """Every file and its size, as he is told it."""
    return ", ".join(f"{f['name']} ({size(f['bytes'])})" for f in files)


def find(query: str) -> dict:
    """The one file he means, read once: its name, its bytes and their fingerprint."""
    labels = [Path(place).name or str(place) for place in docsearch.roots().values()]
    report = finder.search(docsearch, query)
    candidates = report.get("candidates") or []
    if not candidates and (why := reach.cannot_use(report, query)):
        raise Unknown(f"{why} I haven’t written the email. You can attach it yourself in Outlook.")
    if not candidates:
        raise Unknown(reach.not_found(labels, lead=f"I didn’t find a file like “{query}” to attach, so I haven’t written the email."))
    first, second = candidates[0], candidates[1] if len(candidates) > 1 else None
    if second is not None and first["score"] < second["score"] * CLEARLY:
        names = ", or ".join(Path(c["path"]).name for c in candidates)
        raise Unknown(f"I haven’t written the email yet. Which one should I attach: {names}? Ask me again with its name.")
    return _read(first)


ORDER = {"first": 0, "second": 1, "third": 2}
FOUND_FOR = 3600                 # "that file" means the one he was told about in the last hour


def told(params, store) -> dict:
    """"Send that file to Nate": the file he was just told about. The Pi only says which search he means; the file comes from this
    PC's own record of what that search found, and which of them from his own words."""
    words, job = his_words(params)[0], store.get(str((params.get("_found") or {}).get("job") or "")) or {}
    result = job.get("result") or {}
    report = result.get("summary") or {}
    if job.get("kind") not in ("filepath_search", "doc_search") or job.get("status") not in ("completed", "partial") or not (report.get("candidates")):
        raise Unknown("I'm not sure which file you mean, so I haven't written the email. Tell me its name.")
    three = report["candidates"][:3]                    # the ones he was told by name
    names = [Path(c["path"]).name for c in three]
    said = set(re.findall(r"[^\W_]+", words.casefold()))
    place = next((at for word, at in ORDER.items() if word in said), None)
    if place is not None:
        if place >= len(three):
            raise Unknown(f"I only found {len(three)}, so I haven't written the email. Which one should I attach: {', or '.join(names)}?")
        return _read(three[place])
    if best := next((c for c in three if report.get("best") and c["ref"] == report["best"]), None):
        return _read(best)
    if len(three) == 1:
        return _read(three[0])
    raise Unknown(f"I haven't written the email yet. Which one should I attach: {', or '.join(names)}? Say the first, the second or the third.")


def _read(first) -> dict:
    ref = str(first["ref"])
    if "#sha256=" not in ref and ":" in ref and ref.split(":", 1)[0] in fileindex.roots():
        root, rel = ref.split(":", 1)
        try:
            ref = fileindex.bind_reference(root, rel)["ref"]
        except (OSError, ValueError, KeyError):
            raise Unknown("That file has just changed or gone, so I haven't written the email. Please ask me again.") from None
    found = docsearch.retrieve(ref)
    if found.get("status") != "ok":
        raise Unknown("That file has just changed or gone, so I haven’t written the email. Please ask me again.")
    path = Path(found["absolute_path"])
    if fileindex._sensitivity(str(first["path"])) == "sensitive":        # the search itself doesn't say, so its name and folders are judged here
        raise Unknown(f"{path.name} may be private, so I won’t attach it for you. I haven’t written the email. You can attach it yourself in Outlook.")
    data = path.read_bytes()
    if len(data) > LIMIT:
        raise Unknown(f"{path.name} is {size(len(data))}, and I can attach up to 3 MB a file. I haven’t written the email. You can attach it yourself in Outlook.")
    if not data:
        raise Unknown(f"{path.name} is empty, so I haven’t attached it or written the email.")
    digest = hashlib.sha256(data).hexdigest()
    if found.get("sha256") and digest != found["sha256"]:
        raise Unknown("That file has just been changed, so I haven’t written the email. Please ask me again.")
    kind = (mimetypes.guess_type(path.name)[0] or "application/octet-stream").split("/")
    if kind[0] in ("text", "message", "multipart"):         # sent byte for byte, never re-encoded
        kind = ["application", "octet-stream"]
    return {"name": path.name, "data": data, "sha256": digest, "bytes": len(data), "maintype": kind[0], "subtype": kind[1]}


def gather(params, store=None) -> list:
    yes = params.get("_consent")
    if isinstance(yes, dict) and yes.get("channel") not in CHANNELS:          # a voice that wasn't recognised as his
        words = [w for w in yes.get("words") or [] if isinstance(w, str)] if isinstance(yes.get("words"), list) else []
        if params.get("_found") or any(MENTION.search(w) or mailwords.file_only(w) for w in words):
            raise Unknown("I’m not certain that was your voice, so I haven’t attached a file or written the email. Ask me on your PC or on WhatsApp.")
    files = [told(params, store)] if params.get("_found") and his_words(params) and store is not None else [find(query) for query in asked(his_words(params))]
    if len({f["sha256"] for f in files}) != len(files) or len({f["name"].casefold() for f in files}) != len(files):
        raise Unknown("Those came out as the same file twice, so I haven’t written the email. Please name them more exactly.")
    return files
