"""Winston on his phone, end to end: a real browser with a pretend finger, the real page, the Pi's real programs and the PC's real worker.

REAL:   Chrome and its passkeys (the finger is Chrome's own test device), pi/winston_phone.py inside the WhatsApp program, the job gate as its own
        process, the PC's worker and its own check of the phone's signature.
PLAYED: the internet (this PC's own address), the screen, and Claude (a short script). Nothing is sent and nothing outside a temporary folder changes.
"""
from __future__ import annotations

import os
os.environ["WINSTON_NATE_TEMPLATES"] = "0"      # these tests are about notes with no approved wording; the built-in ones are tested in test_talk.py
import json
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_every_tool as t  # noqa: E402  (its practice PC, its line to the gate and its stand-ins)
import requests  # noqa: E402
import winston_phone  # noqa: E402
import winston_whatsapp as wa  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402
import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston import asks, hello, itshim, passkey  # noqa: E402
from winston.server import App  # noqa: E402

wj, check = t.wj, t.check
SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else None


class Claude:
    """What the conversation service would choose. Only the wording is played; Winston's own code does the work."""
    manner = ""

    def plan(self, role, history, message):
        said = message.casefold()
        if "email" in said:
            return "write_email", {"to": "Antonio at antonio@example.invalid", "subject": "The plumber", "message": "The plumber comes on Friday."}
        return "reply", {"text": "I'm here. What would you like me to find?"}


def gateway():
    contacts = t.TMP / "contacts.json"
    contacts.write_text(json.dumps({"contacts": [{"name": r, "role": r, "e164": n, "events": []} for r, n in (("operator", "+12025550101"), ("maintainer", "+12025550102"))]}))
    winston_phone.folder(t.STATE).mkdir(parents=True, exist_ok=True)
    gate = wa.WhatsappGateway(state_dir=t.STATE, private_dir=t.TMP / "private", contact_file=contacts, public_base_url="https://winston.invalid",
                              auth_token="x", sender="whatsapp:+12025550103", device=t.DEVICE, dialogue=Claude())
    web = wa.create_server(gate, port=0)
    url = f"http://localhost:{web.server_port}"
    gate.phone = winston_phone.Phone(gate, url)          # his real address is https; Chrome allows passkeys on localhost too
    threading.Thread(target=web.serve_forever, daemon=True).start()
    stop = threading.Event()
    threading.Thread(target=gate.loop, args=(stop,), daemon=True).start()
    return gate, web, url, stop


def shot(page, name):
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.wait_for_timeout(250)
        page.screenshot(path=str(SHOTS / f"{name}.png"))


def main():
    wj.add_device(t.STATE, t.DEVICE, ["work-documents"], "practice PC")
    cfg = t.Config()
    for key, value in {"device_id": t.DEVICE, "mode": "pi", "welcome_settings": {"name": "Craige"}, "drafts_dir": str(t.TMP / "drafts")}.items():
        cfg.set(key, value)
    cfg.update_pi(host="local-pipe", port=22, user="practice", enrolled=True)
    t.wmod.SshTransport = t.Pipe
    worker = t.wmod.Worker(cfg)
    app, fingers = App(cfg, worker), []
    app.hello = hello.Hello(ask=lambda words: fingers.append(words) or "yes", ready=lambda: True)
    gate, web, url, stop = gateway()

    def api(what, body=None, cookie="", origin=url, kind="application/json"):
        return requests.post(f"{url}/app/api/{what}", data=json.dumps(body or {}), headers={"Origin": origin, "Content-Type": kind, "Cookie": cookie}, timeout=5)

    def question(symptom):
        out = wj.submit_call(t.STATE, t.DEVICE, "troubleshoot", {"symptom": symptom})
        t.until(lambda: any(r["id"] == out["approval_id"] for r in worker.store.approval_requests()), 40, "the question on the PC")
        return out["approval_id"]

    def job_of(approval):
        return t.until(lambda: next((j for j in worker.store.list(30) if (j["params"].get("_permission") or {}).get("approval_id") == approval), None), 40, "the job")

    with patch.object(t.ImageGrab, "grab", t.picture), sync_playwright() as play:
        worker.start()
        t.until(lambda: worker.state.get("code") == "connected", 30, "the gate")
        browser = play.chromium.launch(channel="chrome", headless=True)
        try:
            check("nothing opens before a phone is added", api("open-start").json() == {"keys": []} and api("look").status_code == 401)
            check("the public files say nothing about him", not [f for f in winston_phone.FILES if b"Craige" in requests.get(f"{url}/app/{f}", timeout=5).content])
            check("only this page itself may ask", api("open-start", origin="https://elsewhere.example").status_code == 403 and api("open-start", kind="text/plain").status_code == 403)

            added = app.action("phone-add", {})
            check("adding a phone asks for his fingerprint at the PC and draws a code", fingers == ["Add a phone to Winston"] and added["picture"].startswith("<svg") and "#add=" in added["link"], added)
            wrong = [api("add-start", {"code": "guess"}).status_code for _ in range(10)]
            check("guessing the code fails, and after ten tries the right one is dead too", set(wrong) == {403} and api("add-start", {"code": added["link"].split("#add=")[1]}).status_code == 403)
            added = app.action("phone-add", {})

            context = browser.new_context(viewport={"width": 412, "height": 870}, device_scale_factor=2, is_mobile=True, has_touch=True)
            page, problems = context.new_page(), []
            page.on("pageerror", lambda e: problems.append(str(e)))
            page.on("console", lambda m: problems.append(m.text) if m.type == "error" and "401" not in m.text else None)
            cdp = context.new_cdp_session(page)
            cdp.send("WebAuthn.enable")
            finger = cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {"protocol": "ctap2", "transport": "internal", "hasResidentKey": True, "hasUserVerification": True,
                                                                               "isUserVerified": True, "automaticPresenceSimulation": True}})["authenticatorId"]
            page.goto(added["link"])
            check("the code leaves the address at once", "#" not in page.url, page.url)
            shot(page, "1-add")
            page.click("#doorButton")
            page.locator("#doorTitle", has_text="is added").wait_for(timeout=8000)
            shot(page, "2-added")
            status = app.action("phone-status", {})
            check("the PC saw it being added and trusts that one", len(status["phones"]) == 1 and not status["waiting"] and len(cfg.get("phone_keys")) == 1, status)
            check("a code works once", api("add-start", {"code": added["link"].split("#add=")[1]}).status_code == 403)

            cdp.send("WebAuthn.setUserVerified", {"authenticatorId": finger, "isUserVerified": False})
            page.click("#doorButton")
            page.locator("#doorTrouble", has_text="fingerprint").wait_for(timeout=8000)
            check("the wrong finger doesn't open it", page.is_visible("#door") and page.is_hidden("#room"))
            cdp.send("WebAuthn.setUserVerified", {"authenticatorId": finger, "isUserVerified": True})
            page.click("#doorButton")
            page.wait_for_selector("#room", state="visible", timeout=8000)
            check("his finger does", "Good to see you" in page.inner_text("#messages"))
            shot(page, "3-open")
            cookie = next(c for c in context.cookies(url) if c["name"] == winston_phone.COOKIE)
            check("the way in can't be read by a script or sent from another site", cookie["httpOnly"] and cookie["secure"] and cookie["sameSite"] == "Strict")
            mine = f"{winston_phone.COOKIE}={cookie['value']}"

            page.fill("#text", "Hello Winston")
            page.click("#form button")
            page.locator("#messages", has_text="What would you like me to find").wait_for(timeout=10000)
            with gate.store.connect() as db:
                check("nothing said here goes to WhatsApp", not db.execute("SELECT 1 FROM outbox WHERE state IN ('queued','retry','blocked_service_window','submitting')").fetchall())
            page.fill("#text", "Draft an email to Antonio at antonio@example.invalid saying the plumber comes on Friday")
            page.press("#text", "Enter")
            page.locator("#messages", has_text="Drafted, not sent").wait_for(timeout=40000)
            page.fill("#text", "Send an email to Antonio at antonio@example.invalid saying the plumber comes on Friday")
            page.press("#text", "Enter")
            mail = t.until(lambda: next((j for j in worker.store.list(5) if j["kind"] == "email_write" and (j["params"].get("_consent") or {}).get("words", [""])[0].startswith("Send")), None), 30, "the email")
            check("\"send\" here is his yes, as it is on WhatsApp", mail["params"]["_consent"]["channel"] == "app" and t.writemail.said_send(mail["params"]), mail["params"])
            shot(page, "4-talk")

            # ---- a question he answers from his phone
            ask = question("The internet is slow")
            page.wait_for_selector(".need", timeout=10000)
            shot(page, "5-question")
            page.click(".need .main")
            job = job_of(ask)
            t.until(lambda: worker.store.get(job["id"])["status"] != "queued", 20, "the start")
            check("a yes on his phone starts it on his PC", worker.store.get(job["id"])["status"] != "rejected", worker.store.get(job["id"]))
            settled = lambda: next(r for r in worker.store.approval_requests() if r["id"] == ask)
            t.until(lambda: settled()["status"] != "pending", 20, "the question to settle")
            row = settled()
            check("and settles the question on the PC", row["status"] == "released" and not [n for n in gate.phone.needs() if n["id"] == ask], row["status"])
            ask = question("The printer is stuck")
            page.wait_for_selector(".need", timeout=10000)
            page.click(".need button:not(.main)")
            t.until(lambda: wj.approval_status(t.STATE, ask, t.DEVICE)["state"] == "declined", 10, "the no")
            page.wait_for_selector(".need", state="detached", timeout=10000)
            check("a no is a no", api("answer", {"id": ask, "yes": True}, mine).status_code == 409)

            # ---- the PC doesn't take the Pi's word for it
            proof = next(iter(gate.phone._sessions.values()))["proof"]
            for name, bent in {"without a signature": {}, "with a changed signature": proof | {"signature": passkey.b64(passkey.unb64(proof["signature"])[:-2] + b"\x01\x02")},
                               "from a phone it never saw": proof | {"id": passkey.b64(b"another phone, 16+")}}.items():
                ask = question(f"Made up {name}")
                wj.apply_trusted_approval(t.STATE, ask, t.DEVICE, phone=bent or {"id": "x"})
                job = job_of(ask)
                t.until(lambda: worker.store.get(job["id"])["status"] in wj.TERMINAL, 20, "the refusal")
                check(f"the PC refuses a yes {name}", worker.store.get(job["id"])["status"] == "rejected", worker.store.get(job["id"]))
            permission, now = {"phone": proof}, time.time()
            check("an old sign-in stops counting", itshim.phone_yes(permission, t.DEVICE, itshim.trusted(cfg), now) == "" and itshim.phone_yes(permission, t.DEVICE, itshim.trusted(cfg), now + passkey.SESSION_SECONDS + 60))
            check("and it's no good for another PC or another address", itshim.phone_yes(permission, "win-other", itshim.trusted(cfg), now)
                  and itshim.phone_yes(permission, t.DEVICE, itshim.trusted(cfg) | {"url": "https://elsewhere.example"}, now))

            # ---- twenty quiet minutes
            clock = [time.time()]
            gate.phone.clock = lambda: clock[0]
            clock[0] += 15 * 60
            check("after 15 quiet minutes it's still open", api("look", cookie=mine).status_code == 200)
            api("say", {"text": "status", "id": "0b7c4c1e-6a53-4a55-9a3e-0f4f7a0d3a11"}, mine)
            clock[0] += 15 * 60
            check("using it starts the 20 minutes again", api("look", cookie=mine).status_code == 200)
            clock[0] += 6 * 60
            page.wait_for_selector("#door", state="visible", timeout=20000)
            check("after 20 quiet minutes it locks, even with the page open", "20 quiet minutes" in page.inner_text("#doorText") and page.inner_text("#messages") == "", page.inner_text("#door"))
            shot(page, "6-locked")
            clock[0] = time.time()
            page.click("#doorButton")
            page.wait_for_selector("#room", state="visible", timeout=8000)
            page.click("#lock")
            page.wait_for_selector("#door", state="visible", timeout=8000)
            check("Lock locks it", api("look", cookie=f"{winston_phone.COOKIE}={next((c['value'] for c in context.cookies(url) if c['name'] == winston_phone.COOKIE), 'gone')}").status_code == 401)

            page.click("#doorButton")
            page.wait_for_selector("#room", state="visible", timeout=8000)
            app.action("phone-remove", {"id": cfg.get("phone_keys")[0]["id"]})
            page.wait_for_selector("#door", state="visible", timeout=8000)
            check("a removed phone is out at once, on the Pi and on the PC", not cfg.get("phone_keys") and not winston_phone.phones(t.STATE, t.DEVICE))
            check("the page had no faults of its own", not problems, problems)

            # ---- his fingerprint at the PC
            app.hello.forget()
            fingers.clear()
            app.hello.ask = lambda words: fingers.append(words) or "no"
            ask = question("The screen flickers")
            said = app.action("approval-confirm", {"approval_id": ask})
            check("at the PC, no fingerprint means it doesn't start, and he can still press again", "fingerprint" in said["error"]
                  and next(r for r in worker.store.approval_requests() if r["id"] == ask)["status"] == "pending" and fingers == ["Winston asks: Look into this problem?"], (said, fingers))
            app.hello.ask = lambda words: fingers.append(words) or "yes"
            check("his fingerprint starts it", app.action("approval-confirm", {"approval_id": ask}).get("ok"))
            other = question("The sound is off")
            check("and covers the next 20 minutes", app.action("approval-confirm", {"approval_id": other}).get("ok") and len(fingers) == 2, fingers)
        finally:
            browser.close()
            worker.stop()
            stop.set()
            web.shutdown()
    small()
    print(f"\n{sum(t.RESULTS)}/{len(t.RESULTS)} passed")
    return 0 if all(t.RESULTS) else 1


def small():
    """Hello's own rules, and the words shared by the PC and the phone."""
    now, asked = [0.0], []
    him = hello.Hello(ask=lambda w: asked.append(w) or "yes", ready=lambda: True, clock=lambda: now[0])
    him.confirm("a")
    now[0] = hello.COVERS + 1
    him.confirm("b")
    him.confirm("c", always=True)
    check("20 quiet minutes at the PC ask again, and adding a phone always asks", asked == ["a", "b", "c"], asked)
    check("without Windows Hello his button is still the yes", hello.Hello(ask=None, ready=lambda: False).confirm("x") == "")
    view = asks.approval_view({"id": "1", "tool": "browser_task", "status": "pending", "created": 0, "action": {"inputs": {"task": "Get the June statement", "site": "WeConnectU"}}}, 1)
    check("the phone asks in the PC's words", view["title"] == "Get the June statement", view)
    check("a yes at the PC still needs the PC's own record", "trusted local" in t.wmod._permission_error({"kind": "troubleshoot", "params": {"_permission": {
        "rule": "ask", "approved": True, "source": "trusted_local_operator", "version": 1, "approval_id": "approval-x"}}}, "pc", SimpleNamespace(approval_requests=lambda limit: [])))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
