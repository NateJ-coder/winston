"""Winston on Craige's phone: one page he opens with his fingerprint, served beside WhatsApp from the same program.

What he types there goes through the same conversation as WhatsApp, under its own name (APP), so both do the same things and
neither sees the other's messages. While he is in, being in is his yes: he doesn't touch the sensor again for each question.
Twenty quiet minutes lock it, and so does eight hours in all.

A phone is added once, from Winston on his PC: the PC shows a code to scan, good for ten minutes and one phone. After that only
that phone's own key opens this. The page is on the internet, like the WhatsApp address, so everything but the empty front page
needs that key. Nothing here logs what he says.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import secrets
import sys
import threading
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent


def beside(name):
    """A file that lives with the PC's code in a checkout, and next to this one on the Pi."""
    if name in sys.modules:
        return sys.modules[name]
    here = HERE / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, here if here.is_file() else HERE.parent / "Winston" / "winston" / f"{name}.py")
    module = sys.modules[name] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


passkey, asks = beside("passkey"), beside("asks")

APP = "app"                          # his name as a sender, where WhatsApp has a phone number
IDLE = 20 * 60
FRESH = 120                 # his own tools, a walk-through and a new website want a fingerprint this recent
INVITE_SECONDS = 600
ASKED_SECONDS = 180
COOKIE = "__Host-winston"
FILES = {"": ("phone.html", "text/html; charset=utf-8"), "phone.js": ("phone.js", "text/javascript; charset=utf-8"),
         "phone.css": ("phone.css", "text/css; charset=utf-8"), "manifest.webmanifest": ("phone.webmanifest", "application/manifest+json"),
         "icon-192.png": ("phone-192.png", "image/png"), "icon-512.png": ("phone-512.png", "image/png")}
HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
           "Strict-Transport-Security": "max-age=31536000",
           "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
                                      "manifest-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'"}


class No(Exception):
    """Refused, with the words he sees and the status the page understands."""

    def __init__(self, said, status=400):
        super().__init__(said)
        self.said, self.status = said, status


def write(path: Path, data):
    part = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.new")
    part.write_text(json.dumps(data), encoding="utf-8")
    os.chmod(part, 0o660)
    os.replace(part, path)


def read(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------------ what the PC asks for, through its own restricted line
def folder(state_dir) -> Path:
    return Path(state_dir) / "phone"


def address(state_dir) -> str:
    """Where his phone finds this page. The page writes it down when it starts."""
    return str((read(folder(state_dir) / "address.json") or {}).get("url") or "")


def phones(state_dir, device) -> list:
    saved = read(folder(state_dir) / f"{device}.json")
    return saved["phones"] if isinstance(saved, dict) and isinstance(saved.get("phones"), list) else []


def invite(state_dir, device) -> str:
    """A new one-time code. Only its hash is kept here, so nobody can read it back."""
    folder(state_dir).mkdir(mode=0o770, parents=True, exist_ok=True)
    code = secrets.token_urlsafe(24)
    write(folder(state_dir) / f"{device}.invite", {"code": hashlib.sha256(code.encode()).hexdigest(), "until": time.time() + INVITE_SECONDS, "tries": 0})
    return code


def remove(state_dir, device, key_id="") -> list:
    if not key_id:
        return phones(state_dir, device)                  # nothing named, nothing removed
    left = [p for p in phones(state_dir, device) if p["id"] != key_id]
    (folder(state_dir) / f"{device}.invite").unlink(missing_ok=True)
    if phones(state_dir, device):
        write(folder(state_dir) / f"{device}.json", {"phones": left})
    return left


# ------------------------------------------------------------------ the page
class Phone:
    def __init__(self, gateway, url, clock=time.time):
        self.gateway, self.url, self.clock = gateway, url.rstrip("/"), clock
        self.device, self.state_dir = gateway.device, gateway.state_dir
        self._asked, self._sessions, self._lock = {}, {}, threading.Lock()
        if folder(self.state_dir).is_dir() and address(self.state_dir) != self.url:
            try:
                write(folder(self.state_dir) / "address.json", {"url": self.url})
            except OSError:
                print("The phone page can't write to its folder", flush=True)      # WhatsApp goes on without it

    # ---- challenges and sessions, in memory only
    def _ask(self, purpose, **more):
        now = self.clock()
        text = passkey.challenge(purpose, self.device, now)
        with self._lock:
            self._asked = {k: v for k, v in self._asked.items() if v["until"] > now}
            if len(self._asked) >= 200:            # someone is knocking; he can try again in a moment
                raise No("I'm busy for a moment. Please try again.", 429)
            self._asked[text] = {"purpose": purpose, "until": now + ASKED_SECONDS, **more}
        return text

    def _answered(self, client_data, purpose):
        """Each challenge can be answered once."""
        try:
            text = str(json.loads(passkey.unb64(client_data)).get("challenge"))
        except (ValueError, AttributeError):
            raise No("That didn't work. Please try again.", 401) from None
        with self._lock:
            found = self._asked.pop(text, None)
        if not found or found["purpose"] != purpose or found["until"] < self.clock():
            raise No("That took too long. Please try again.", 401)
        return text, found

    def session(self, cookie, using=True):
        now, name = self.clock(), hashlib.sha256(str(cookie or "").encode()).hexdigest()
        with self._lock:
            self._sessions = {k: s for k, s in self._sessions.items() if now - s["used"] < IDLE and now - s["signed"] < passkey.SESSION_SECONDS}
            found = self._sessions.get(name)
            if found is None:
                raise No("Please use your fingerprint.", 401)
            if using:
                found["used"] = now
        if found["proof"]["id"] not in {p["id"] for p in phones(self.state_dir, self.device)}:
            self.lock(cookie)
            raise No("This phone has been removed.", 401)
        return found

    def lock(self, cookie):
        with self._lock:
            self._sessions.pop(hashlib.sha256(str(cookie or "").encode()).hexdigest(), None)

    # ---- adding this phone
    def _invited(self, code):
        path = folder(self.state_dir) / f"{self.device}.invite"
        saved = read(path)
        if not saved or saved["until"] < self.clock() or saved["tries"] >= 10:
            raise No("That code has run out. Open Settings in Winston on your PC and press “Add my phone” again.", 403)
        if not secrets.compare_digest(saved["code"], hashlib.sha256(str(code).encode()).hexdigest()):
            write(path, saved | {"tries": saved["tries"] + 1})
            raise No("That code isn't right. Scan the one on your PC again.", 403)
        return path

    def add_start(self, body):
        self._invited(body.get("code"))
        return {"challenge": self._ask("add", code=body.get("code")), "host": passkey.host(self.url), "user": passkey.b64(hashlib.sha256(self.device.encode()).digest()[:16])}

    def add_finish(self, body):
        wanted, asked = self._answered(body.get("client_data"), "add")
        path = self._invited(asked["code"])
        try:
            key = passkey.added(body, wanted, self.url)
        except passkey.Refused:
            raise No("Your phone didn't check your fingerprint. Please switch on a fingerprint or screen lock, then try again.", 401) from None
        write(folder(self.state_dir) / f"{self.device}.json", {"phones": [*phones(self.state_dir, self.device), key | {"added": self.clock()}][-3:]})
        path.unlink(missing_ok=True)
        return {"ok": True}

    # ---- opening it
    def open_start(self, _body):
        known = phones(self.state_dir, self.device)
        return {"challenge": self._ask("open"), "host": passkey.host(self.url), "keys": [p["id"] for p in known]} if known else {"keys": []}

    def open_finish(self, body):
        wanted, _ = self._answered(body.get("client_data"), "open")
        try:
            proof = passkey.kept(body)
            key = next((p for p in phones(self.state_dir, self.device) if p["id"] == proof["id"]), None)
            if key is None:
                raise passkey.Refused("unknown phone")
            signed = passkey.signed(proof, key["public_key"], self.url, self.device, self.clock(), wanted, within=ASKED_SECONDS + 5)
        except passkey.Refused:
            raise No("I couldn't check your fingerprint. Please try again.", 401) from None
        cookie = secrets.token_urlsafe(32)
        with self._lock:
            self._sessions[hashlib.sha256(cookie.encode()).hexdigest()] = {"signed": signed, "used": self.clock(), "proof": proof}
        return cookie

    # ---- once he is in
    def look(self, session):
        now = self.clock()
        with self.gateway.store.connect() as db:
            rows = db.execute("""SELECT * FROM (
                SELECT 'you' who, sid id, body, created FROM inbound WHERE sender=? UNION ALL
                SELECT 'winston', 'w' || id, body, created FROM outbox WHERE recipient=?) ORDER BY created DESC LIMIT 60""", (APP, APP)).fetchall()
            waiting = db.execute("SELECT 1 FROM inbound WHERE sender=? AND state IN ('queued','processing')", (APP,)).fetchone()
        return {"name": self.gateway._preferences().get("name", ""), "messages": [dict(r) for r in reversed(rows)], "thinking": bool(waiting),
                "needs": self.needs(), "away": self.gateway._pc_away(),
                "locks_in": int(min(IDLE - (now - session["used"]), passkey.SESSION_SECONDS - (now - session["signed"])))}

    def needs(self):
        """What waits for his yes, in the same words as on his PC."""
        out, now = [], self.clock()
        for path in (Path(self.state_dir) / "approvals").glob("*.json"):
            item = read(path)
            if (item and item.get("device") == self.device and item.get("state") in ("pending", "offered") and item.get("expires_at", 0) > now):
                view = asks.approval_view({"id": item["id"], "tool": item["tool"], "status": "pending", "created": item["created"],
                                           "action": {"kind": item["kind"], "inputs": item["params"]}, "request_id": item["request_id"]}, now)
                out.append({k: view[k] for k in ("id", "title", "about", "rows", "yes", "no", "at")})
        return sorted(out, key=lambda n: n["at"])

    def say(self, body):
        text, key = str(body.get("text") or "").strip(), str(body.get("id") or "")
        if not text or len(text) > 1600:
            raise No("Please keep it to one message at a time.")
        try:
            sid = "app-" + str(uuid.UUID(key))
        except ValueError:
            raise No("That didn't work. Please try again.") from None
        # WhatsApp's own words for leaving have no meaning here. "Stop" means stop what you're doing.
        plain = text.casefold().rstrip(".!")
        text = "cancel" if plain in ("stop", "opt out", "unsubscribe") else "status" if plain in ("start", "opt in", "subscribe") else text
        with self.gateway.store.connect() as db:
            if db.execute("SELECT count(*) FROM inbound WHERE sender=? AND state='queued'", (APP,)).fetchone()[0] >= 5:
                raise No("I'm still busy with your last few messages.", 429)
            db.execute("INSERT OR IGNORE INTO inbound(sid,sender,body,role,state,created) VALUES(?,?,?,'operator','queued',?)", (sid, APP, text, self.clock()))
        return {"ok": True}

    def answer(self, body, session):
        import winston_jobs

        item, yes = str(body.get("id") or ""), body.get("yes")
        if yes not in (True, False) or item not in {n["id"] for n in self.needs()}:
            raise No("That one isn't waiting any more.", 409)
        asked = read(Path(self.state_dir) / "approvals" / f"{item}.json") or {}
        if yes and self.gateway.strict(asked.get("tool", ""), asked.get("params") or {}) and self.clock() - session["signed"] > FRESH:
            raise No("Please use your fingerprint once more for this one.", 401)      # an open page in someone else's hands isn't him
        try:
            if yes:
                winston_jobs.apply_trusted_approval(str(self.state_dir), item, self.device, phone=session["proof"])
            else:
                winston_jobs.decide_approval(str(self.state_dir), item, self.device, "declined")
        except winston_jobs.JobToolError:
            raise No("That one isn't waiting any more.", 409) from None
        return {"ok": True}

    # ---- the web side
    def handle(self, web, method):
        """One request to /app. `web` is the gateway's own request handler."""
        path = web.path.split("?")[0].removeprefix("/app").lstrip("/")
        try:
            if method == "GET":
                if web.path.split("?")[0] == "/app":
                    return self._send(web, 308, b"", "text/plain", {"Location": "/app/"})
                if path not in FILES:
                    return self._send(web, 404, b"", "text/plain")
                name, kind = FILES[path]
                here = HERE / "phone" / name if (HERE / "phone").is_dir() else HERE / name
                return self._send(web, 200, here.read_bytes(), kind)
            return self._api(web, path.removeprefix("api/") if path.startswith("api/") else "")
        except No as no:
            return self._json(web, no.status, {"error": no.said})

    def _api(self, web, what):
        length = int(web.headers.get("Content-Length") or 0)
        sent = web.rfile.read(length) if 0 <= length <= 32768 else b""       # read first, or a refusal can cut the connection before it is seen
        # Only this page may ask: another site can't set these, so it can't act through his open session.
        if web.headers.get("Origin") != passkey.origin(self.url) or (web.headers.get("Content-Type") or "").split(";")[0] != "application/json":
            raise No("Not from here.", 403)
        if not 0 <= length <= 32768:
            raise No("That's too long.", 413)
        try:
            body = json.loads(sent or b"{}")
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise No("That didn't work. Please try again.")
        if what in ("add-start", "add-finish", "open-start"):
            return self._json(web, 200, {"add-start": self.add_start, "add-finish": self.add_finish, "open-start": self.open_start}[what](body))
        if what == "open-finish":
            return self._json(web, 200, {"ok": True}, {"Set-Cookie": f"{COOKIE}={self.open_finish(body)}; Path=/; Secure; HttpOnly; SameSite=Strict"})
        cookie = next((c.strip().removeprefix(COOKIE + "=") for c in (web.headers.get("Cookie") or "").split(";") if c.strip().startswith(COOKIE + "=")), "")
        if what == "lock":
            self.lock(cookie)
            return self._json(web, 200, {"ok": True}, {"Set-Cookie": f"{COOKIE}=; Path=/; Max-Age=0; Secure; HttpOnly; SameSite=Strict"})
        session = self.session(cookie, using=what in ("say", "answer"))      # looking by itself doesn't keep it open
        if what == "look":
            return self._json(web, 200, self.look(session))
        if what == "say":
            return self._json(web, 200, self.say(body))
        if what == "answer":
            return self._json(web, 200, self.answer(body, session))
        raise No("Not here.", 404)

    def _json(self, web, status, data, more=None):
        return self._send(web, status, json.dumps(data, ensure_ascii=False).encode(), "application/json", more)

    @staticmethod
    def _send(web, status, body, kind, more=None):
        web.send_response(status)
        for key, value in {**HEADERS, "Content-Type": kind, "Content-Length": str(len(body)), **(more or {})}.items():
            web.send_header(key, value)
        web.end_headers()
        web.wfile.write(body)
