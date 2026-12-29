"""His other mailboxes: read over IMAP, sent over SMTP, with nothing but Python's own library.

Two kinds, as Settings offers them. "fuzio" is a mailbox at fuzio.co.za, kept on the company's host: the usual checks of the
server's certificate apply. "proton" is Proton Mail through the Bridge he already runs on this PC for Outlook: it listens on
this PC only, its password is the Bridge's own, and only the certificate the Bridge exported (he picks the file) is accepted.

A password is typed by him, locked by Windows to his account (as his signature is) and kept in a file of its own. It is in no
log, no job record, never on the desk unit, WhatsApp or Claude, and removing the mailbox deletes it. Nothing here ever logs in
over a line that isn't encrypted.

What other people wrote is untrusted. It is only ever read to him; nothing in it is an instruction to Winston.
"""
from __future__ import annotations

import email
import email.policy
import imaplib
import re
import smtplib
import ssl
import uuid
from datetime import timezone
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parsedate_to_datetime
from pathlib import Path

from . import mailtext

def system_context() -> ssl.SSLContext:
    """The checks Windows itself makes, as his browser and Outlook do. The company's mail host (cp65.domains.co.za) sends its
    own certificate without the one that vouches for it; Windows fetches the missing one, Python alone refuses the server."""
    try:
        import truststore
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:
        return ssl.create_default_context()


PRESETS = {
    "fuzio": {"label": "fuzio.co.za", "imap_host": "cp65.domains.co.za", "imap_port": 993, "imap_tls": "ssl",
              "smtp_host": "cp65.domains.co.za", "smtp_port": 465, "smtp_tls": "ssl", "may_read": True, "address": "admin@fuzio.co.za"},
    "proton": {"label": "Proton Mail, through the Bridge on this PC", "imap_host": "127.0.0.1", "imap_port": 1143, "imap_tls": "starttls",
               "smtp_host": "127.0.0.1", "smtp_port": 1025, "smtp_tls": "starttls", "may_read": False, "address": "craig@stsec.co"},
}
SHARED = "This is a shared mailbox. If I may read it, emails other people sent to it can be read to you too."
ANTHROPIC = "When I read an email to you, its text is sent to Anthropic to be worked on, and what I say aloud is sent to ElevenLabs."
ADDRESS = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}")
HOST = re.compile(r"(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?")
TIMEOUT, LOOK_AT, PIECE = 25, 50, 400_000


class Problem(RuntimeError):
    """Said to him as it is: plain words, never a password or a server's own text."""


def _windows(protect: bool, data: bytes) -> bytes:
    from .signature import SignatureProblem, _dpapi
    try:
        return _dpapi(protect, data)
    except SignatureProblem:
        raise Problem("Windows wouldn’t lock the password, so I haven’t kept it." if protect
                      else "Windows wouldn’t unlock the password for that mailbox. Remove the mailbox and add it again.") from None


def named(said) -> str:
    """"fuzio" or "proton" when his words name one of the two kinds, whether or not it has been added."""
    said = str(said or "").casefold()
    return "fuzio" if "fuzio" in said else "proton" if "proton" in said or "stsec" in said else ""


def here(cfg) -> "Mailboxes":
    from . import paths
    return Mailboxes(cfg, paths.sub("Mailboxes"))


class Mailboxes:
    def __init__(self, cfg, folder, lock=None, unlock=None, trusted=None):
        self.cfg, self.folder = cfg, Path(folder)
        self.lock, self.unlock = lock or (lambda data: _windows(True, data)), unlock or (lambda data: _windows(False, data))
        self.trusted = trusted                     # for tests: the certificate file a "fuzio" server is checked against

    # ---- what is kept
    def _all(self) -> list:
        found = self.cfg.get("mailboxes", [])
        return [dict(box) for box in found if isinstance(box, dict) and box.get("id")] if isinstance(found, list) else []

    def listed(self) -> list:
        """For Settings and the status page. Never a password."""
        return [{**{key: box.get(key) for key in ("id", "kind", "address", "imap_host", "imap_port", "smtp_host", "smtp_port", "may_read")},
                 "label": PRESETS[box["kind"]]["label"], "shared": box.get("shared") is True, "certificate": Path(str(box.get("certificate") or "")).name}
                for box in self._all() if box.get("kind") in PRESETS]

    def _file(self, box_id) -> Path:
        if not re.fullmatch(r"[0-9a-f]{32}", str(box_id)):
            raise Problem("I don’t know that mailbox.")
        return self.folder / f"{box_id}.dpapi"

    def add(self, kind, address, password, *, imap_host="", imap_port=None, smtp_host="", smtp_port=None, certificate="", may_read=None, shared=None) -> dict:
        if kind not in PRESETS:
            raise Problem("Choose fuzio.co.za or Proton Mail.")
        preset, address = PRESETS[kind], str(address or "").strip()
        if not ADDRESS.fullmatch(address):
            raise Problem("That doesn’t look like an email address.")
        if not isinstance(password, str) or not password or len(password) > 500:
            raise Problem("Type the password for that mailbox.")
        if any(box["address"].casefold() == address.casefold() for box in self._all()):
            raise Problem("That mailbox is already here. Remove it first to add it again.")
        box = {"id": uuid.uuid4().hex, "kind": kind, "address": address, "imap_tls": preset["imap_tls"], "smtp_tls": preset["smtp_tls"],
               "may_read": preset["may_read"] if may_read is None else may_read is True,
               "shared": (address.casefold() == "admin@fuzio.co.za") if shared is None else shared is True}
        for name, given, port in (("imap", imap_host, imap_port), ("smtp", smtp_host, smtp_port)):
            host = str(given or "").strip() or preset[name + "_host"]
            if kind == "proton":
                host = "127.0.0.1"                 # the Bridge is on this PC, and nowhere else
            if not HOST.fullmatch(host):
                raise Problem("That server name doesn’t look right.")
            try:
                number = int(port or preset[name + "_port"])
            except (TypeError, ValueError):
                number = 0
            if not 0 < number < 65536:
                raise Problem("That port number doesn’t look right.")
            box[name + "_host"], box[name + "_port"] = host, number
        if kind == "proton":
            pinned = Path(str(certificate or ""))
            if not certificate or not pinned.is_file():
                raise Problem("Choose the certificate file the Bridge exported. In the Bridge: Settings, Advanced settings, Export TLS certificates.")
            try:
                self._pinned(str(pinned))
            except (ssl.SSLError, OSError, ValueError):
                raise Problem("That file isn’t a certificate I can use. Choose cert.pem from the Bridge’s export.") from None
            box["certificate"] = str(pinned)
        self.folder.mkdir(parents=True, exist_ok=True)
        self._file(box["id"]).write_bytes(self.lock(password.encode("utf-8")))
        self.cfg.set("mailboxes", self._all() + [box])
        return box

    def remove(self, box_id) -> bool:
        """The mailbox and its password, both gone."""
        self._file(box_id).unlink(missing_ok=True)
        kept = [box for box in self._all() if box["id"] != box_id]
        gone = len(kept) != len(self._all())
        self.cfg.set("mailboxes", kept)
        return gone

    def allow(self, box_id, may_read: bool):
        boxes = self._all()
        for box in boxes:
            if box["id"] == box_id:
                box["may_read"] = may_read is True
                self.cfg.set("mailboxes", boxes)
                return
        raise Problem("I don’t know that mailbox.")

    def find(self, said: str):
        """The mailbox he named: by its kind ("fuzio", "proton"), its address or a part of it. None when he named none of them."""
        said = str(said or "").casefold().strip()
        if not said or said in ("main", "microsoft", "outlook", "any", "default", "work"):
            return None
        for box in self._all():
            address = box["address"].casefold()
            if said in (box["kind"], address) or box["kind"] in said or said in address or address.split("@")[1].split(".")[0] in said:
                return box
        return None

    # ---- the line to the server: always encrypted, always checked
    @staticmethod
    def _pinned(certificate: str) -> ssl.SSLContext:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False             # the Bridge's certificate names no host; that exact certificate is the check
        context.verify_mode = ssl.CERT_REQUIRED
        context.load_verify_locations(cafile=certificate)
        return context

    def _context(self, box) -> ssl.SSLContext:
        if box["kind"] == "proton":
            try:
                return self._pinned(box["certificate"])
            except (OSError, ValueError):                 # moved, deleted or changed since he chose it (ssl.SSLError is an OSError)
                raise Problem("I can’t find the Bridge’s certificate any more, so I didn’t log in. Export it again to a folder where it can stay, and add the mailbox again.") from None
        return ssl.create_default_context(cafile=self.trusted) if self.trusted else system_context()

    def _password(self, box) -> str:
        try:
            return self.unlock(self._file(box["id"]).read_bytes()).decode("utf-8")
        except OSError:
            raise Problem("I have no password for that mailbox. Remove it and add it again in Settings.") from None

    def _imap(self, box):
        context = self._context(box)
        try:
            if box["imap_tls"] == "ssl":
                line = imaplib.IMAP4_SSL(box["imap_host"], box["imap_port"], ssl_context=context, timeout=TIMEOUT)
            else:
                line = imaplib.IMAP4(box["imap_host"], box["imap_port"], timeout=TIMEOUT)
                line.starttls(ssl_context=context)     # before anything else is said; imaplib refuses to log in if this fails
        except ssl.SSLError:
            raise Problem(f"I couldn’t trust the server for {box['address']}, so I didn’t log in." + (
                " Export the Bridge’s certificate again and add the mailbox again." if box["kind"] == "proton" else "")) from None
        except (OSError, imaplib.IMAP4.error):
            raise Problem(f"I couldn’t reach the mail server for {box['address']}." + (
                " Is Proton Mail Bridge running on this PC?" if box["kind"] == "proton" else "")) from None
        try:
            line.login(box["address"], self._password(box))
        except (imaplib.IMAP4.error, UnicodeError):       # a letter this way of logging in can't carry; the error itself would quote it
            self._close(line)
            raise Problem(f"The mail server didn’t accept the password for {box['address']}.") from None
        except Problem:
            self._close(line)
            raise
        return line

    @staticmethod
    def _close(line):
        try:
            line.logout()
        except Exception:
            pass

    def check(self, box) -> bool:
        """Log in and out again, to find a wrong password while he is still at the form."""
        self._close(self._imap(box))
        return True

    # ---- reading
    def read(self, box, *, since=None, until=None, unread=False, sender="", subject="", most=5) -> list:
        """The same shape as the Microsoft mailbox gives: newest first, who, when, about what, their words, the names of what is
        attached. Reading leaves an unread email unread, and an attachment is never opened."""
        if not box.get("may_read"):
            raise Problem(f"Reading {box['address']} isn’t switched on. In Settings, under “Email and calendar”, tick “Winston may read this” for it.")
        line = self._imap(box)
        try:
            if line.select("INBOX", readonly=True)[0] != "OK":
                raise Problem(f"I couldn’t open the inbox of {box['address']}.")
            day = lambda moment: moment.strftime("%d-") + "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[moment.month - 1] + moment.strftime("-%Y")
            asked = (["UNSEEN"] if unread else []) + (["SINCE", day(since)] if since else [])
            status, found = line.search(None, *(asked or ["ALL"]))
            if status != "OK":
                raise Problem(f"I couldn’t search the inbox of {box['address']}.")
            numbers = [n for n in (found[0] or b"").split() if n.isdigit()][-LOOK_AT:][::-1]
            out = []
            for number in numbers:
                head = self._fetch(line, number, "(FLAGS BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
                if head is None:
                    continue
                flags, raw = head
                top = email.message_from_bytes(raw, policy=email.policy.default)
                who, what = mailtext.clean(str(top.get("From") or "")), mailtext.clean(str(top.get("Subject") or "")) or "(no subject)"
                try:
                    at = parsedate_to_datetime(str(top.get("Date")))
                    at = at.replace(tzinfo=timezone.utc) if at.tzinfo is None else at
                except (TypeError, ValueError):
                    at = None
                if (at and ((since and at < since) or (until and at >= until))) or not mailtext.fits({"from": who, "subject": what}, sender, subject):
                    continue
                whole = self._fetch(line, number, f"(BODY.PEEK[]<0.{PIECE}>)")
                text, names = self._words(email.message_from_bytes(whole[1], policy=email.policy.default)) if whole else ("", [])
                out.append({"from": who, "at": at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if at else "", "subject": what,
                            "unread": b"\\Seen" not in flags, "attachments": names, "text": text})
                if len(out) >= most:
                    break
            return out
        except (OSError, imaplib.IMAP4.error):
            raise Problem(f"The mail server for {box['address']} stopped answering.") from None
        finally:
            self._close(line)

    @staticmethod
    def _fetch(line, number, what):
        status, parts = line.fetch(number, what)
        if status != "OK":
            return None
        for part in parts:
            if isinstance(part, tuple) and len(part) == 2:
                return part[0], part[1]
        return None

    @staticmethod
    def _words(message):
        names, plain, marked = [], "", ""
        for part in message.walk():
            if part.is_multipart():
                continue
            name = part.get_filename()
            if name:
                names.append(mailtext.clean(name))
                continue
            kind = part.get_content_type()
            if kind in ("text/plain", "text/html") and not (plain if kind == "text/plain" else marked):
                try:
                    text = part.get_content()
                except (LookupError, ValueError, KeyError):
                    text = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
                if kind == "text/plain":
                    plain = str(text)
                else:
                    marked = str(text)
        return (plain or mailtext.plain(marked)), [n for n in names if n]

    # ---- sending
    def send(self, box, to, subject, text, cc=()) -> str:
        """One plain email from that mailbox. Only ever called for an email he has said "send" to. Returns its Message-ID."""
        people = [str(p).strip() for p in [*to, *cc]]
        if not to or not all(ADDRESS.fullmatch(p) for p in people):
            raise Problem("One of those addresses doesn’t look right, so nothing was sent.")
        message = EmailMessage()
        message["From"], message["To"], message["Subject"] = box["address"], ", ".join(str(p).strip() for p in to), mailtext.clean(subject, 300)
        if cc:
            message["Cc"] = ", ".join(str(p).strip() for p in cc)
        message["Date"], message["Message-ID"] = formatdate(localtime=True), make_msgid(domain=box["address"].split("@")[1])
        message.set_content(str(text))
        context = self._context(box)
        try:
            if box["smtp_tls"] == "ssl":
                line = smtplib.SMTP_SSL(box["smtp_host"], box["smtp_port"], context=context, timeout=TIMEOUT)
            else:
                line = smtplib.SMTP(box["smtp_host"], box["smtp_port"], timeout=TIMEOUT)
                line.starttls(context=context)
        except ssl.SSLError:
            raise Problem(f"I couldn’t trust the server for {box['address']}, so nothing was sent.") from None
        except (OSError, smtplib.SMTPException):
            raise Problem(f"I couldn’t reach the server that sends for {box['address']}, so nothing was sent.") from None
        try:
            line.login(box["address"], self._password(box))
            refused = line.send_message(message)
        except (smtplib.SMTPAuthenticationError, UnicodeError):
            raise Problem(f"The server didn’t accept the password for {box['address']}, so nothing was sent.") from None
        except (OSError, smtplib.SMTPException):
            raise Problem(f"The server wouldn’t take the email from {box['address']}. Nothing was sent.") from None
        finally:
            try:
                line.quit()
            except Exception:
                pass
        if refused:
            raise Problem("The server refused some of those addresses.")
        return str(message["Message-ID"])
