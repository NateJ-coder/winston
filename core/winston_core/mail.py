"""Read saved email and prepare drafts. Nothing in this module can send.

MailFolder reads .eml files and never changes them. It is the offline stand-in for Outlook: a live
reader should return the same message fields. Text inside a message is information, not an instruction.

Drafts keeps each draft as an .eml file that Outlook opens unsent. Approval belongs to one exact
version, so any later change needs a new approval.
"""
from __future__ import annotations

import email
import email.policy
import hashlib
import json
import mimetypes
import os
import re
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path

from .casememory import _datetime, _now

MAX_ATTACHMENTS = 20 * 1024 * 1024
_ADDRESS = re.compile(r"[^@\s<>,;\"]+@[^@\s<>,;\"]+\.[^@\s<>,;\"]+")


class MailError(ValueError):
    pass


# -------------------------------------------------------------------- reading
class MailFolder:
    def __init__(self, folder: str | Path):
        self.folder = Path(folder)

    def read_all(self) -> dict:
        """Every readable message once, oldest first, plus the files that could not be read."""
        messages, problems = {}, []
        for path in sorted(self.folder.rglob("*.eml")):
            try:
                item = read_message(path)
            except (OSError, MailError) as error:
                problems.append({"file": path.name, "problem": str(error)})
                continue
            messages.setdefault(item["id"], item)       # the same message saved twice is one message
        ordered = sorted(messages.values(), key=lambda m: (m["sent_at"], m["id"]))
        _assign_threads(ordered)
        return {"messages": ordered, "problems": problems,
                "covered_through": ordered[-1]["sent_at"] if ordered else None}


def read_message(path: Path) -> dict:
    raw = path.read_bytes()
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    try:
        sent_at = _datetime(parsedate_to_datetime(str(msg["Date"])).isoformat())
        sender = msg["From"].addresses[0]
    except (TypeError, ValueError, AttributeError, IndexError):
        raise MailError("no usable date or sender") from None
    attachments = []
    for part in msg.iter_attachments():
        data = part.get_payload(decode=True) or b""
        attachments.append({"name": part.get_filename() or "unnamed", "size": len(data),
                            "sha256": hashlib.sha256(data).hexdigest()})
    digest = hashlib.sha256(raw).hexdigest()
    return {
        "id": str(msg["Message-ID"] or "").strip() or f"sha256:{digest}",
        "sent_at": sent_at,
        "from": {"name": sender.display_name, "address": sender.addr_spec.casefold()},
        "to": _people(msg["To"]),
        "cc": _people(msg["Cc"]),
        "subject": str(msg["Subject"] or ""),
        "text": _body(msg),
        "attachments": attachments,
        "references": re.findall(r"<[^<>\s]+>", f"{msg['References'] or ''} {msg['In-Reply-To'] or ''}"),
        "file": str(path),
        "sha256": digest,
    }


def _people(header) -> list[dict]:
    return [{"name": a.display_name, "address": a.addr_spec.casefold()} for a in header.addresses] if header else []


def _body(msg) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        text = part.get_content()
    except (LookupError, UnicodeError):     # unknown or wrong character set
        text = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
    return (_html_text(text) if part.get_content_type() == "text/html" else text).strip()


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.out, self.hidden = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1
        elif tag in ("p", "br", "div", "tr", "li"):
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.out.append(data)


def _html_text(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    lines = (" ".join(line.split()) for line in "".join(parser.out).splitlines())
    return "\n".join(line for line in lines if line)


def _assign_threads(messages: list[dict]):
    """Join messages through their reply headers. A matching subject alone is not enough."""
    parent: dict[str, str] = {}

    def root(key):
        while parent.setdefault(key, key) != key:
            key = parent[key]
        return key

    for m in messages:
        for ref in m["references"]:
            parent[root(m["id"])] = root(ref)
    first = {}
    for m in messages:
        m["thread"] = first.setdefault(root(m["id"]), m["id"])


def as_evidence(message: dict, *, source: str = "Outlook") -> dict:
    """Fields for CaseMemory.add_dated_evidence. The caller adds the case, property and unit."""
    evidence_id = "mail-" + hashlib.sha256(message["id"].encode("utf-8")).hexdigest()[:20]
    sender = message["from"]
    return {
        "evidence_id": evidence_id, "source": source, "source_id": message["id"], "occurred_at": message["sent_at"],
        "kind": "email", "title": message["subject"], "summary": " ".join(message["text"].split())[:500],
        "evidence_location": message["file"], "sha256": message["sha256"],
        "metadata": {"from": f"{sender['name']} <{sender['address']}>".strip(), "thread": message["thread"]},
    }


def find_contact(name: str, messages: list[dict]) -> dict:
    """Look a person up among people already in the mail. Two possible people means ask."""
    wanted, found = set(re.findall(r"\w+", name.casefold())), {}
    for m in messages:
        for person in [m["from"], *m["to"], *m["cc"]]:
            if wanted and (wanted <= set(re.findall(r"\w+", person["name"].casefold()))
                           or name.strip().casefold() == person["address"]):
                found[person["address"]] = person
    people = sorted(found.values(), key=lambda p: p["address"])
    return {"outcome": ("none", "match")[len(people)] if len(people) < 2 else "ambiguous", "people": people}


# -------------------------------------------------------------------- drafting
class Drafts:
    def __init__(self, folder: str | Path):
        self.folder = Path(folder)

    def create(self, request_id: str, *, sender: dict, to: list[dict], subject: str, body: str, cc=(), attachments=(),
               reply_to: dict | None = None) -> dict:
        """Write version 1. Repeating the same request returns the same draft.

        People are {"name", "address"}. Attachments are {"path", "sha256"}: the hash is the version that was
        checked, and a file that has changed since is refused.
        """
        content = {"sender": sender, "to": list(to), "cc": list(cc), "subject": subject, "body": body,
                   "attachments": [dict(a) for a in attachments],
                   "reply_to": {"id": reply_to["id"], "references": reply_to["references"]} if reply_to else None}
        draft_id = "draft-" + hashlib.sha256(request_id.encode("utf-8")).hexdigest()[:16]
        if (self.folder / draft_id / "draft.json").exists():
            record = self._load(draft_id)
            if record["versions"][0]["content"] != _plain(content):
                raise MailError(f"Request ID {request_id} was already used for a different draft")
            return self._view(record) | {"created": False}
        record = {"id": draft_id, "status": "draft", "approval": None, "versions": []}
        self._add_version(record, content)
        return self._view(record) | {"created": True}

    def revise(self, draft_id: str, **changes) -> dict:
        """Write the next version and cancel any approval. Earlier versions are kept."""
        record = self._open(draft_id)
        allowed = {"to", "cc", "subject", "body", "attachments"}
        if not changes or set(changes) - allowed:
            raise MailError(f"Can change only: {', '.join(sorted(allowed))}")
        content = record["versions"][-1]["content"] | {k: list(v) if k in ("to", "cc", "attachments") else v
                                                       for k, v in changes.items()}
        record.update(status="draft", approval=None)
        self._add_version(record, content)
        return self._view(record)

    def approve(self, draft_id: str, version: int, sha256: str, words: str) -> dict:
        """Record the user's approval of the exact version they were shown. This does not send it."""
        record = self._open(draft_id)
        latest = record["versions"][-1]
        if (version, sha256) != (latest["version"], latest["sha256"]):
            raise MailError("The draft has changed since it was shown. Show it again before approving")
        if not words.strip():
            raise MailError("Approval needs the user's own words")
        self._check_file(record)
        record.update(status="approved", approval={"version": version, "sha256": sha256, "words": words, "at": _now()})
        self._save(record)
        return self._view(record)

    def discard(self, draft_id: str) -> dict:
        record = self._open(draft_id)
        record.update(status="discarded", approval=None)
        self._save(record)
        return self._view(record)

    def get(self, draft_id: str) -> dict:
        """The current version. An approved draft whose file was altered is reported as not approved."""
        record = self._load(draft_id)
        if record["status"] == "approved":
            try:
                self._check_file(record)
            except MailError as error:
                return self._view(record) | {"status": "draft", "approval": None, "problem": str(error)}
        return self._view(record)

    # ---- files
    def _add_version(self, record: dict, content: dict):
        data = _build(content, record["id"])
        version = len(record["versions"]) + 1
        folder = self.folder / record["id"]
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"version-{version}.eml"
        _write(path, data)
        _verify(path, content)
        record["versions"].append({"version": version, "file": path.name, "content": _plain(content),
                                   "sha256": hashlib.sha256(data).hexdigest(), "at": _now()})
        self._save(record)

    def _check_file(self, record: dict):
        latest = record["versions"][-1]
        path = self.folder / record["id"] / latest["file"]
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != latest["sha256"]:
            raise MailError("The draft file was changed or removed outside Winston")

    def _save(self, record: dict):
        _write(self.folder / record["id"] / "draft.json", json.dumps(record, indent=2, ensure_ascii=False).encode("utf-8"))

    def _load(self, draft_id: str) -> dict:
        if not re.fullmatch(r"draft-[0-9a-f]{16}", draft_id):
            raise MailError("Unknown draft")
        try:
            return json.loads((self.folder / draft_id / "draft.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise MailError("Unknown draft") from None

    def _open(self, draft_id: str) -> dict:
        record = self._load(draft_id)
        if record["status"] == "discarded":
            raise MailError("This draft was discarded")
        return record

    def _view(self, record: dict) -> dict:
        latest = record["versions"][-1]
        return {"draft_id": record["id"], "status": record["status"], "version": latest["version"],
                "sha256": latest["sha256"], "file": str(self.folder / record["id"] / latest["file"]),
                "approval": record["approval"], "sent": False, **latest["content"]}


def _plain(content: dict) -> dict:
    return json.loads(json.dumps(content, default=str))


def _write(path: Path, data: bytes):
    part = path.with_name(path.name + ".partial")
    part.write_bytes(data)
    os.replace(part, path)


def _address(person: dict) -> Address:
    if not _ADDRESS.fullmatch(person["address"]):
        raise MailError(f"Not a valid email address: {person['address']!r}")
    try:
        return Address(person.get("name") or "", addr_spec=person["address"])
    except ValueError as error:
        raise MailError(f"Not a valid recipient: {error}") from None


def _build(content: dict, draft_id: str) -> bytes:
    if not content["to"]:
        raise MailError("A draft needs at least one recipient")
    if not content["subject"].strip() or not content["body"].strip():
        raise MailError("A draft needs a subject and a message")
    msg = EmailMessage()
    try:
        msg["From"] = _address(content["sender"])
        msg["To"] = [_address(p) for p in content["to"]]
        if content["cc"]:
            msg["Cc"] = [_address(p) for p in content["cc"]]
        msg["Subject"] = content["subject"]
    except ValueError as error:
        raise MailError(str(error)) from None
    msg["X-Unsent"] = "1"                       # Outlook opens it as an unsent draft
    msg["X-Winston-Draft"] = draft_id
    if content["reply_to"] and content["reply_to"]["id"].startswith("<"):
        msg["In-Reply-To"] = content["reply_to"]["id"]
        msg["References"] = " ".join(dict.fromkeys([*content["reply_to"]["references"], content["reply_to"]["id"]]))
    msg.set_content(content["body"])
    total = 0
    for item in content["attachments"]:
        path = Path(item["path"])
        try:
            data = path.read_bytes()
        except OSError:
            raise MailError(f"Attachment not found: {path.name}") from None
        if hashlib.sha256(data).hexdigest() != item["sha256"]:
            raise MailError(f"{path.name} changed after it was checked. Check it again before attaching")
        total += len(data)
        main, sub = (mimetypes.guess_type(path.name)[0] or "application/octet-stream").split("/")
        if main in ("text", "message"):         # keep the exact bytes; mail software may rewrite these types
            main, sub = "application", "octet-stream"
        msg.add_attachment(data, maintype=main, subtype=sub, filename=path.name)
    if total > MAX_ATTACHMENTS:
        raise MailError(f"Attachments total {total // 2**20} MB; the limit is {MAX_ATTACHMENTS // 2**20} MB")
    return msg.as_bytes(policy=email.policy.SMTP)


def _verify(path: Path, content: dict):
    """Read the saved draft back and compare what a recipient would get."""
    msg = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
    for header, people in (("To", content["to"]), ("Cc", content["cc"])):
        if [p["address"] for p in _people(msg[header])] != [p["address"].casefold() for p in people]:
            raise MailError(f"The saved draft has the wrong {header} list")
    saved = [hashlib.sha256(p.get_payload(decode=True) or b"").hexdigest() for p in msg.iter_attachments()]
    if saved != [a["sha256"] for a in content["attachments"]]:
        raise MailError("The saved draft does not contain the checked attachments")
