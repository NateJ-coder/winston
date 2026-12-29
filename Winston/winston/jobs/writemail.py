"""Write an ordinary email from what he said, and send it when he said "send".

"Draft an email" leaves it unsent. "Send an email" sends it: his own word is the yes, so he isn't asked again. The Pi passes his
exact words along (`_consent`), and this job reads them itself before anything goes. It sends only when he plainly said send,
named the people himself, and said it recently. Anything less is a draft, and "send it" then sends that draft.

For a few seconds before it goes he can still stop it: Esc twice, a tap on Winston's head, or "stop".

An address he has given once is kept in addresses.json in Winston's data folder, so next time the name is enough.
"""
from __future__ import annotations

import email
import email.policy
import hashlib
import json
import os
import re
import shutil
import time
from email.message import EmailMessage
from pathlib import Path

from .. import mailwords, outlook, paths, preferences
from . import attach
from .azores import JobError, _save_outlook_draft, drafted, pick_sender
from .sendmail import deliver

KIND = "email_write"
CHANNELS = ("desk", "whatsapp", "app", "his voice")   # typed at his own PC, his own WhatsApp number, the phone page his fingerprint opened, or his recognised voice at the desk
FRESH = 12 * 3600                    # his PC may have been asleep; after this he is asked again rather than surprised
SECONDS_TO_STOP = 8
ADDRESS = re.compile(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+")
GREETING = re.compile(r"^(?:dear|hi|hello|hey|good (?:morning|afternoon|evening|day)|morning|afternoon)\b", re.I)
# A closing line and the name under it. Winston never writes one: the office's mail server adds "Kind Regards", his name and the
# rest of his signature to everything he sends (CodeTwo, which Nathan looks after), so one written here would be there twice.
SIGNED = re.compile(r"(?:\n|(?<=[.!?])[ \t])\s*(?:(?:kind|warm|best|with)\s+)*(?:regards|wishes|sincerely|yours \w+|cheers)[,.]?"
                    r"(?:[ \t]+[A-Z][\w'-]*){0,3}[.]?\s*(?:\n[^\n]{0,60})?\s*$", re.I)


SHORT = [{"nate", "nathan", "nathaniel"}, {"andy", "andrew"}, {"tony", "anthony", "antonio"}, {"mike", "michael"}, {"dave", "david"}, {"rob", "bob", "robert"},
         {"will", "bill", "william"}, {"jim", "james"}, {"steve", "steven", "stephen"}, {"chris", "christopher", "christine"}, {"craig", "craige"}, {"liz", "elizabeth"}, {"kate", "catherine", "katherine"}]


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
    if not known and name:                              # "Nate" for the Nathan he has an address for
        same = lambda one, other: one == other or any({one, other} <= group for group in SHORT)
        known = {k: v for k, v in book().items() if all(any(same(w, other) for other in _words(k)) for w in _words(name))}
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
    """His own words, with a greeting when he didn't say one, and no closing line or name: the mail server signs it."""
    text = "\n".join(" ".join(line.split()) for line in message.strip().splitlines())
    text = SIGNED.sub("", text).rstrip() or text
    text = text[:1].upper() + text[1:]
    if text[-1:].isalnum() and "\n" not in text:
        text += "."
    if not GREETING.match(text):
        text = (f"Dear {first},\n\n" if first else "Good day,\n\n") + text
    return text + "\n"


def title(subject: str, message: str) -> str:
    subject = " ".join(subject.split())
    if not subject:
        subject = re.split(r"(?<=[.!?])\s|\n", GREETING.sub("", message.strip()).strip(" ,"))[0].rstrip(".")
        subject = subject if len(subject) <= 60 else subject[:60].rsplit(" ", 1)[0]
    return subject[:1].upper() + subject[1:150]


def run(job_id, params, ctx):
    if params.get("from_job"):
        return _send_that_one(job_id, params, ctx)
    message, subject = params.get("message"), params.get("subject") or ""
    if not isinstance(message, str) or not message.strip() or len(message) > 5000:
        raise JobError("Tell me what the email should say.")
    if not isinstance(subject, str) or len(subject) > 200 or not isinstance(params.get("to"), str) or len(params["to"]) > 500:
        raise JobError("Tell me who the email is for, and what it's about.")
    out_root = Path(ctx.drafts_dir)
    folder = out_root / job_id
    done = folder / "verification.json"
    if done.is_file():                                  # asked for once, written once
        result = json.loads(done.read_text(encoding="utf-8"))
        if result.get("job_id") == job_id:
            return _finish(result | {"reused_existing_output": True}, params, ctx, done)

    ctx.step("Finding the address")
    try:
        to = people(params["to"])
    except Unknown as question:
        said = str(question)
        return {"job_id": job_id, "kind": KIND, "job_status": "partial", "headline": said,
                "summary": {"action": KIND, "headline": said, "written": False}}

    try:
        if params.get("_found") or attach.asked(attach.his_words(params)):
            ctx.step("Finding the file to attach")
        files = attach.gather(params, ctx.w.store)
    except attach.Unknown as question:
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
    for item in files:                                  # exactly the bytes that were read and fingerprinted
        mail.add_attachment(item["data"], maintype=item["maintype"], subtype=item["subtype"], filename=item["name"])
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
    attached = [{"name": str(part.get_filename() or "attachment"), "sha256": hashlib.sha256(part.get_payload(decode=True) or b"").hexdigest(),
                 "bytes": len(part.get_payload(decode=True) or b"")} for part in parsed.iter_attachments()]
    if attached != [{k: item[k] for k in ("name", "sha256", "bytes")} for item in files]:
        raise JobError("The file didn't come out of the draft the way it went in, so I stopped. Please ask me again.")
    result = {
        "job_id": job_id, "kind": KIND, "prepared_at": ctx.now_iso(), "sending_mailbox": sender["address"],
        "recipient": ", ".join(address for _, address in to), "to_names": [n or a for n, a in to],
        "subject": str(parsed["Subject"]), "body": body,
        "approval_preview": {"to": list(map(str, parsed.get_all("To"))), "cc": [], "bcc": [], "subject": str(parsed["Subject"]), "body": body, "attachments": attached},
        "draft_file": str(folder / draft.name), "sent": False,
    }
    if attached:
        result["attachments"] = attached
        if len(attached) == 1:
            result["attachment"] = attached[0]
    (partial / "verification.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    shutil.rmtree(folder, ignore_errors=True)
    partial.rename(folder)
    return _finish(result, params, ctx, done)


# ------------------------------------------------------------------ sending, on his word
def said_send(params) -> list:
    """His own words when they are a plain, recent "send", otherwise nothing."""
    yes = params.get("_consent")
    if not isinstance(yes, dict) or yes.get("channel") not in CHANNELS or not isinstance(yes.get("at"), (int, float)):
        return []
    words = yes.get("words")
    if not isinstance(words, list) or not words or not all(isinstance(w, str) for w in words) or not -300 < time.time() - yes["at"] < FRESH:
        return []
    return words if next(filter(None, map(mailwords.wish, words)), "") == "send" else []


def _cannot_send(result, ctx) -> str:
    if ctx.simulated:
        return "This is practice, so nothing goes out."
    if preferences.get(ctx.w.cfg, "help_send") == "off":
        from .. import settingshelp
        return settingshelp.blocked("help_send")
    if getattr(ctx.w, "m365", None) is None or result["sending_mailbox"].casefold() not in {outlook.MAILBOX, outlook.SECOND_MAILBOX}:
        from .. import settingshelp
        return settingshelp.blocked("outlook_send", lead="Your Outlook isn’t connected for sending yet.")
    return ""


def _finish(result, params, ctx, verification):
    result = drafted(_save_outlook_draft(result, ctx, verification))
    if result.get("attachments"):                       # he hears every file and its size first; "send it" is then his yes to exactly those
        who = " and ".join(result.get("to_names") or [result["recipient"]])
        return result | {"headline": f"Drafted, not sent: “{result['subject']}” to {who}, with {attach.named(result['attachments'])} attached. "
                                     "Say “send it” when you want it to go."}
    words = said_send(params)
    if not words or not mailwords.names_them(params["to"], words):
        return result
    return _send(job_id=result["job_id"], key=result["job_id"], result=result, ctx=ctx)


def _send_that_one(job_id, params, ctx):
    """"Send it": the draft he was just told about."""
    if not said_send(params):
        raise JobError("Say “send it” and it goes.")
    source = ctx.w.store.get(str(params["from_job"])) or {}
    result = source.get("result") or {}
    if source.get("status") != "completed" or not result.get("draft_file") or not Path(result["draft_file"]).is_file():
        raise JobError("I can’t find that draft any more. Please ask me to write it again.")
    if result.get("sent"):
        raise JobError("That one has already gone. Please look in Outlook before sending it again.")
    return _send(job_id=job_id, key=result["job_id"], result=result, ctx=ctx) | {"from_job": source["id"]}


def _send(*, job_id, key, result, ctx):
    who, result = " and ".join(result.get("to_names") or [(result.get("owner") or {}).get("name") or result["recipient"]]), result | {"job_id": job_id, "kind": KIND}
    what = f"“{result['subject']}” to {who}" + (f" with {attach.named(result['attachments'])} attached" if result.get("attachments") else "")
    if why := _cannot_send(result, ctx):
        return result | {"headline": f"I’ve written {what}, but I can’t send it. {why}"}
    try:
        ctx.step(f"Sending {what}. Press Esc twice to stop it")
        end = time.monotonic() + SECONDS_TO_STOP
        while time.monotonic() < end:
            ctx._checkpoint()
            time.sleep(0.1)
    except JobError as stopped:
        if stopped.status != "cancelled":
            raise
        return result | {"headline": f"Stopped in time. {what[:1].upper() + what[1:]} is still a draft."}
    out = deliver(key, result, result["sending_mailbox"], result["approval_preview"], ctx)
    if out["state"] == "unknown":
        return result | {"sent": True, "job_status": "partial", "send_result": out,
                         "headline": f"I can’t tell whether {what} went. Please look in Outlook before sending it again."}
    if out.get("reused"):
        raise JobError("That one has already gone. Please look in Outlook before sending it again.")
    return result | {"sent": True, "send_result": out, "headline": f"Sent: {what}."}
