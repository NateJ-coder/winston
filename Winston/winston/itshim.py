"""Knowing it's him: his fingerprint at this PC, his phone, and his voice on the desk unit.

This is the PC's side, for Settings and Welcome. The fingerprint is hello.py, the phone's signature is checked by passkey.py, and
the voice is learned on the Pi (pi/winston_voiceid.py). Email isn't here: his own word "send" is enough for that.
"""
from __future__ import annotations

import time

from . import asks, passkey, permissions
from .transport import TransportError

NAMES = ("phone-status", "phone-add", "phone-remove", "voiceid-status", "voiceid-begin", "voiceid-listen", "voiceid-finish", "voiceid-check", "voiceid-forget")
NOT_YET = "My desk unit needs its update before I can do that. Please tell Nate."


def ask_pi(worker, request, timeout=15) -> dict:
    transport = worker.transport
    if transport is None or transport.simulated or worker.state.get("code") != "connected":
        raise RuntimeError("My desk unit isn't connected just now.")
    try:
        return transport.request(request, timeout=timeout)
    except TransportError as exc:
        old = "unsupported operation" in str(exc) or "isn't installed" in str(exc)
        raise RuntimeError(NOT_YET if old else str(exc)) from None


def before_yes(app, approval_id: str) -> str:
    """His fingerprint before a yes at this PC counts. Nothing when it's him, otherwise what to tell him."""
    row = next((r for r in app.worker.store.approval_requests(100) if r["id"] == approval_id and r["status"] == "pending"), None)
    if not row:
        return ""
    title = "Winston asks: " + asks.approval_view(row, time.time())["title"]
    if not permissions.strict(row["tool"], (row.get("action") or {}).get("inputs") or {}):
        return app.hello.confirm(title)
    # The finger itself, now: an earlier yes doesn't cover this, and neither does a PC that can't check.
    if not app.hello.ready():
        return "This needs your fingerprint, and Windows can't check it here. Set up Windows Hello, or answer on Winston's page on your phone."
    return app.hello.confirm(title, always=True)


# ------------------------------------------------------------------ his phone
def trusted(cfg) -> dict:
    """The phones this PC itself saw being added, and the address they were added at."""
    return {"url": str(cfg.get("phone_url") or ""), "keys": [k for k in cfg.get("phone_keys") or [] if isinstance(k, dict)]}


def phone_yes(permission, device, phones, now) -> str:
    """Why a yes that came from a phone doesn't count, or nothing when it does. The Pi's word alone is never enough."""
    try:
        proof = passkey.kept(permission.get("phone"))
        key = next((k for k in (phones or {}).get("keys", []) if k.get("id") == proof["id"]), None)
        if key is None or not phones.get("url"):
            raise passkey.Refused("unknown phone")
        passkey.signed(proof, key["public_key"], phones["url"], device, now)
    except passkey.Refused:
        return "The yes from the phone couldn't be checked on this PC"
    return ""


def _phones(app, reply) -> dict:
    """Compare what the Pi lists with what this PC saw being added. Only a phone added just after he asked here is trusted."""
    cfg, listed = app.cfg, {p["id"]: p for p in reply.get("phones") or [] if isinstance(p, dict) and p.get("id")}
    keys = [k for k in trusted(cfg)["keys"] if k["id"] in listed]
    waiting = cfg.get("phone_invite") or {}
    if waiting.get("until", 0) > time.time():
        new = [p for i, p in listed.items() if i not in waiting.get("known", [])]
        if len(new) == 1:
            keys.append({"id": new[0]["id"], "public_key": str(new[0].get("public_key") or ""), "added": time.time()})
            cfg.set("phone_invite", {})
            app.worker.event("His phone was added")
    if keys != (cfg.get("phone_keys") or []):
        cfg.set("phone_keys", keys)
    return {"phones": [{"id": k["id"], "added": k["added"]} for k in keys], "waiting": bool((cfg.get("phone_invite") or {}).get("until", 0) > time.time()),
            "others": len(listed) - len(keys)}


def action(app, name: str, body: dict) -> dict:
    worker, cfg = app.worker, app.cfg
    if name == "phone-status":
        return _phones(app, ask_pi(worker, {"op": "phone_status"}))
    if name == "phone-add":
        if said := app.hello.confirm("Add a phone to Winston", always=True):
            return {"error": said}
        known = [p["id"] for p in ask_pi(worker, {"op": "phone_status"}).get("phones") or []]
        reply = ask_pi(worker, {"op": "phone_invite"})
        url = str(reply.get("url") or "").rstrip("/")
        if not url.startswith(("https://", "http://localhost:")) or not passkey.host(url):
            return {"error": "My desk unit has no address your phone can reach yet. Please tell Nate."}
        cfg.set("phone_url", url)
        cfg.set("phone_invite", {"until": time.time() + reply["seconds"] + 30, "known": known})
        link = f"{url}/app/#add={reply['code']}"
        import segno
        return {"link": link, "minutes": reply["seconds"] // 60, "picture": segno.make(link, error="m").svg_inline(scale=5, border=3, dark="#2e2420", light="#fffdf9")}
    if name == "phone-remove":
        key = str(body.get("id") or "")
        if not key:
            return {"error": "Which phone? None was named."}
        cfg.set("phone_keys", [k for k in trusted(cfg)["keys"] if k["id"] != key])      # this PC stops trusting it at once, even with the Pi away
        cfg.set("phone_invite", {})
        return _phones(app, ask_pi(worker, {"op": "phone_remove", "key": key}))
    do = name.removeprefix("voiceid-")
    if do == "begin" and body.get("consent") is not True:
        return {"error": "I only learn your voice when you ask me to."}
    asked = {"op": "voiceid", "do": do, "consent": do in ("begin", "listen", "finish")}
    if do == "listen":
        asked["line"] = str(body.get("line") or "")[:200]           # what is on his screen to read, to compare with what the Pi heard
    reply = ask_pi(worker, asked, timeout=45)
    if do in ("begin", "finish", "forget", "status"):
        worker.refresh_voiceid()
    if do == "finish" and reply.get("status") == "learned":
        worker.event("His voice was learned on the desk unit")
    return {k: v for k, v in reply.items() if k not in ("rid", "ok")}
