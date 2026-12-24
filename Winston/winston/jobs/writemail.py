"""Write an ordinary email from what he said. This job never sends anything.

"Draft an email" leaves it unsent. "Send an email" writes the same draft and marks it ready to go; the Pi then asks him to
check that exact email on this PC, and only his yes there starts the job that sends (sendmail.py).

An address he has given once is kept in addresses.json in Winston's data folder, so next time the name is enough.
"""
from __future__ import annotations

import email
import email.policy
import json
import os
import re
import shutil
from email.message import EmailMessage
from pathlib import Path

from .. import paths, preferences
from .azores import JobError, _save_outlook_draft, pick_sender, ready_to_send

KIND = "email_write"
ADDRESS = re.compile(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+")
GREETING = re.compile(r"^(?:dear|hi|hello|hey|good (?:morning|afternoon|evening|day)|morning|afternoon)\b", re.I)
SIGNED = re.compile(r"(?:^|\n)\s*(?:kind |warm |best )?(?:regards|wishes|sincerely|yours \w+|thanks|thank you|cheers),?\s*(?:\n.*)?$", re.I)


class Unknown(Exception):
    """Something only he can tell us. The message is the question."""


# ------------------------------------------------------------------ who it's for
def _book_file() -> Path:
    return paths.data_dir() / "addresses.json"


def book() -> dict:
    try:
        saved = json.loads(_book_file().read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in saved.items()} if isinstance(saved, dict) else {}
    except (OSError, ValueError):
        return {}


def remember(name: str, address: str):
    saved = book()
    if name and saved.get(name) != address:
        saved = {k: v for k, v in saved.items() if k.casefold() != name.casefold()} | {name: address}
        part = _book_file().with_suffix(".new")
        part.write_text(json.dumps(saved, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(part, _book_file())


def _words(text: str) -> set:
    return set(re.findall(r"\w+", text.casefold()))


def _person(text: str) -> tuple[str, str]:
    """(name, address) for one recipient: an address he gave, or a name he has given an address for before."""
    found = ADDRESS.findall(text)
    if len(found) > 1:
        raise Unknown("Which address should I use? Please give me one for each person.")
    name = " ".join(re.sub(r"[<>()\[\]\",;:]", " ", ADDRESS.sub(" ", text)).split())
    name = re.sub(r"^(?:to|at|on)\b\s*|\s*\b(?:at|on)$", "", name, flags=re.I).strip()
    name = name[:1].upper() + name[1:]
    if found:
        address = found[0].strip(".'")
        remember(name, address)
        return name, address
    known = {k: v for k, v in book().items() if _words(name) and _words(name) <= _words(k)}
    if len(known) == 1:
        return next(iter(known.items()))
    if known:
        raise Unknown(f"I know more than one {name}: {', '.join(sorted(known))}. Which one do you mean?")
    raise Unknown(f"I don't have an email address for {name or 'them'} yet. Tell me it once, like “{name or 'Antonio'} at name@example.com”, and I'll remember it.")


def people(text) -> list[tuple[str, str]]:
    parts = [p for p in re.split(r"\s*(?:[,;&]|\band\b)\s*", str(text or "").strip(), flags=re.I) if p.strip()]
    if not parts:
        raise Unknown("Who is the email for?")
    if len(parts) > 10:
        raise JobError("That's a lot of people for one email. Please keep it to ten.")
    out = []
    for part in parts:
        person = _person(part)
        if person[1].casefold() not in {a.casefold() for _, a in out}:
            out.append(person)
    return out


# ------------------------------------------------------------------ what it says
def compose(message: str, first: str, name: str) -> str:
    """His own words, with a greeting and his name when he didn't say them himself."""
    text = "\n".join(" ".join(line.split()) for line in message.strip().splitlines())
    text = text[:1].upper() + text[1:]
    if text[-1:].isalnum() and "\n" not in text:
        text += "."
    if not GREETING.match(text):
        text = (f"Dear {first},\n\n" if first else "Good day,\n\n") + text
    if not SIGNED.search(text):
        text += "\n\nKind regards," + (f"\n{name}" if name else "")
    return text + "\n"


def title(subject: str, message: str) -> str:
    subject = " ".join(subject.split())
    if not subject:
        subject = re.split(r"(?<=[.!?])\s|\n", GREETING.sub("", message.strip()).strip(" ,"))[0].rstrip(".")
        subject = subject if len(subject) <= 60 else subject[:60].rsplit(" ", 1)[0]
    return subject[:1].upper() + subject[1:150]


def run(job_id, params, ctx):
    message, subject = params.get("message"), params.get("subject") or ""
    then = params.get("then", "draft")
    if not isinstance(message, str) or not message.strip() or len(message) > 5000:
        raise JobError("Tell me what the email should say.")
    if not isinstance(subject, str) or len(subject) > 200 or not isinstance(params.get("to"), str) or len(params["to"]) > 500:
        raise JobError("Tell me who the email is for, and what it's about.")
    if then not in ("draft", "send"):
        raise JobError("Say “draft an email” or “send an email”.")
    out_root = Path(ctx.drafts_dir)
    folder = out_root / job_id
    done = folder / "verification.json"
    if done.is_file():                                  # asked for once, written once
        result = json.loads(done.read_text(encoding="utf-8"))
        if result.get("job_id") == job_id:
            return _finish(result | {"reused_existing_output": True}, ctx, done, then)

    ctx.step("Finding the address")
    try:
        to = people(params["to"])
    except Unknown as question:
        said = str(question)
        return {"job_id": job_id, "kind": KIND, "job_status": "partial", "headline": said,
                "summary": {"action": KIND, "headline": said, "written": False}}

    ctx.step("Writing it")
    sender = pick_sender(ctx)
    his_name = preferences.get(ctx.w.cfg, "name")
    first = to[0][0].split()[0] if len(to) == 1 and to[0][0] else ""
    mail = EmailMessage()
    mail["From"] = email.utils.formataddr((his_name or sender["name"], sender["address"]))
    mail["To"] = ", ".join(email.utils.formataddr(person) for person in to)
    mail["Subject"] = title(subject, message)
    mail["X-Unsent"] = "1"                              # Outlook opens this as an unsent draft
    mail["X-Winston-Job"] = job_id
    mail.set_content(compose(message, first, his_name))
    partial = out_root / f".{job_id}.partial"
    shutil.rmtree(partial, ignore_errors=True)
    partial.mkdir(parents=True)
    name = "".join(c for c in str(mail["Subject"]) if c not in '<>:"/\\|?*' and c >= " ").strip(" .")[:80] or "Email"
    draft = partial / f"{name} - DRAFT.eml"
    draft.write_bytes(mail.as_bytes(policy=email.policy.SMTP))

    ctx.step("Checking it")
    parsed = email.message_from_bytes(draft.read_bytes(), policy=email.policy.default)
    if [a.addr_spec.casefold() for a in parsed["To"].addresses] != [a.casefold() for _, a in to]:
        raise JobError("The address didn't come out right, so I stopped. Please give it to me again.")
    body = parsed.get_body(preferencelist=("plain",)).get_content()
    result = {
        "job_id": job_id, "kind": KIND, "prepared_at": ctx.now_iso(), "sending_mailbox": sender["address"],
        "recipient": ", ".join(address for _, address in to), "to_names": [n or a for n, a in to],
        "subject": str(parsed["Subject"]), "body": body,
        "approval_preview": {"to": list(map(str, parsed.get_all("To"))), "cc": [], "bcc": [], "subject": str(parsed["Subject"]), "body": body, "attachments": []},
        "draft_file": str(folder / draft.name), "sent": False,
    }
    (partial / "verification.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    shutil.rmtree(folder, ignore_errors=True)
    partial.rename(folder)
    return _finish(result, ctx, done, then)


def _finish(result, ctx, verification, then):
    return ready_to_send(_save_outlook_draft(result, ctx, verification), ctx, then)
