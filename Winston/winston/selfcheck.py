"""Winston's check of himself on this PC, for Nate: what is connected, and whether each thing he can be asked for is ready.

It reads Winston's own state and asks the desk unit one cheap "are you there". It changes nothing, does nothing he could be
asked to do, and reads no email, calendar or screen. The lines it gives hold no address, number, name, file name or message:
a mailbox is named by its domain only, and a fault by its kind and time only.

Nate asks for it from his laptop (send_to_pc.py --check): that leaves an empty file in the report folder, the running app
answers with check.txt beside it, and the laptop reads that file.
"""
from __future__ import annotations

import datetime as dt
import re
import sys
import threading
import time
from pathlib import Path

from . import APP_VERSION, preferences

ASK, ANSWER = "check.ask", "check.txt"
# what he can ask for, the PC job behind it (None: it runs on the desk unit), and what else it needs
ROWS = [
    ("Read an email", "outlook_read", "mail"), ("Draft an email", "email_write", ""), ("Send an email", "email_write", "send"),
    ("Read the calendar", "calendar", "calendar"), ("Open a meeting link", "calendar", "calendar"),
    ("Look something up, spoken", None, "desk"), ("Lookup page on his screen", "lookup_show", "key"),
    ("Look at his screen", "screen_observe", ""), ("Show me where", "screen_point", ""),
    ("Find a file", "doc_search", "folder"), ("Print a document", "print_file", ""), ("Sign a PDF", "pdf_sign", "signature"), ("Check the PC", "pc_check", ""),
    ("Change how Winston behaves", "preference_change", ""), ("Typed questions in Ask Winston", None, "desk"),
]


def build() -> str:
    """The build this app was made from, when its folder is named for it (as send_to_pc.py names it)."""
    found = re.findall(r"(?<![0-9a-f])[0-9a-f]{12}(?![0-9a-f])", str(Path(sys.executable).resolve()))
    return found[-1] if found else ""


def _ago(then, now) -> str:
    if not isinstance(then, (int, float)) or then <= 0:
        return "not known"
    minutes = max(0, int((now - then) // 60))
    return "less than a minute ago" if minutes < 1 else f"{minutes} minutes ago" if minutes < 120 else f"{minutes // 60} hours ago"


def _route(host: str) -> str:
    host = str(host or "")
    if host.startswith("100.") or host.endswith(".ts.net"):
        return "Tailscale"
    if re.match(r"(?:192\.168\.|10\.|172\.(?:1[6-9]|2\d|3[01])\.)", host):
        return "the office network"
    return "its name on the network" if host else "not set"


def _domain(address) -> str:
    return str(address or "").rsplit("@", 1)[-1][:60] if "@" in str(address or "") else "none"


def _errors(folder: Path, most=5) -> list:
    """The last few faults: their time and kind only, never what they said."""
    found = []
    try:
        for day in sorted(folder.glob("20??-??-??.txt"), reverse=True)[:3]:
            for line in reversed(day.read_text(encoding="utf-8", errors="replace").splitlines()):
                if hit := re.fullmatch(r"(\d\d:\d\d:\d\d) ([^:]{1,40}):.*", line):
                    found.append(f"{day.stem} {hit[1]}  {re.sub(r'[^A-Za-z _-]', '', hit[2])[:40]}")
                    if len(found) >= most:
                        return found
    except OSError:
        pass
    return found


def _tick(connector, capability) -> str:
    """Why a ticked choice is still not his to use, or "" when it was never ticked (or the connector is too old to say)."""
    standing = getattr(connector, "standing", None)
    where = standing(capability) if callable(standing) else "none"
    return {
        "ticked": "ticked, but Connect was never pressed, so Microsoft has not been asked (Settings, Email and calendar, press the button under the ticks).",
        "asking": "ticked, and the Microsoft page is open now: finish it in the browser.",
        "refused": "ticked and asked for, but Microsoft did not agree or the page was closed (Settings, Email and calendar, “Update what I may use for this mailbox”).",
    }.get(where, "")


def lines(status: dict, cfg, connector=None, ping=None, report: Path | None = None, now=None, version=None) -> list:
    """`status` is the app's own status page; `ping` asks the desk unit whether it is there ({} when it didn't answer)."""
    now = now or time.time()
    out, worker, pi = [], status.get("worker") or {}, status.get("pi") or {}
    say = out.append
    made = build() if version is None else version
    say(f"Winston on this PC: build {made or 'not known (not started from a build folder)'}, app {APP_VERSION}.")
    connected = worker.get("code") == "connected" and not worker.get("simulated")
    if worker.get("simulated") or status.get("mode") == "demo":
        say("Desk unit: NOT CONNECTED. This PC is in practice mode: no desk unit has been paired.")
    else:
        say(f"Desk unit: {'connected' if connected else 'NOT CONNECTED (' + re.sub(r'[^A-Za-z ]', '', str(worker.get('label') or 'unknown'))[:40] + ')'}"
            f" over {_route(pi.get('host'))}; this has been so since {_ago(worker.get('since'), now)}.")
    there = {}
    if connected and ping:
        try:
            there = ping() or {}
        except Exception:
            there = {}
    if connected:
        say("Desk unit answered just now: " + ("yes." if there.get("ok") else "NO. It is connected but did not answer a question."))
    say("Desk unit's version: it does not report one to this PC. Run “2 Test the Pi” for that.")
    if there.get("ok"):
        state = str(there.get("state") or "off")
        say("Desk microphones: " + {"open": "on, listening", "waiting": "on, waiting for his name", "closed": "switched off (one tap switches them on)",
                                    "lent": "busy with a voice lesson", "resting": "resting (one touch wakes him)"}.get(state, "NOT READY: the talking part on the desk unit is not running"))
        trouble = re.sub(r"[^A-Za-z0-9 ,.'’:-]", "", str(there.get("voice") or ""))[:160]
        say("Voice on the desk: " + (f"NOT READY: {trouble}" if trouble else "no trouble reported."))
        piper = there.get("piper")
        say("Piper, the stand-in voice: " + ("present." if piper is True else "NOT PRESENT on the desk unit." if piper is False else "not reported by this desk unit (older build)."))
    voice = ((status.get("welcome_runtime") or {}).get("voice") or {})
    chosen = preferences.get(cfg, "voice") if cfg is not None else ""
    say(f"Voices: {len(voice.get('catalog') or [])} listed by the desk unit; one is chosen: {'yes' if chosen else 'no'}.")
    say(f"Resting: {'he is resting now' if status.get('resting') else 'awake'}; “Rest when I’m not needed” is {preferences.get(cfg, 'rest') if cfg is not None else 'not known'}.")

    say("")
    say("What he can be asked for:")
    signed = connector.signed_in() if connector is not None else None
    for what, kind, needs in ROWS:
        why = preferences.switched_off(cfg, kind) if kind and cfg is not None else ""
        if not why and not connected:
            why = "the desk unit is not connected, and every request comes through it."
        if not why and needs == "mail":
            box = connector.account_for("outlook_read") if connector is not None else None
            why = "" if box else (_tick(connector, "outlook_read") or (
                "not signed in to Microsoft (Settings, Email and calendar, Connect Microsoft 365)." if not signed
                else "“Read your emails” is not ticked (Settings, Email and calendar, Choose exactly what I may use)."))
            what += f" (mailbox at {_domain(box)})" if box else ""
        if not why and needs == "calendar":
            box = connector.account_for("calendar_read", "calendar_write") if connector is not None else None
            why = "" if box else "the calendar is not connected (Settings, Email and calendar, tick “See your appointments” and connect)."
        if not why and needs == "send":
            box = connector.account_for("outlook_send") if connector is not None else None
            why = ("“Sending email” is switched off in Settings." if cfg is not None and preferences.get(cfg, "help_send") == "off"
                   else "" if box else (_tick(connector, "outlook_send") or "sending is not ticked for his Microsoft mailbox (Settings, Email and calendar).") + " Drafts still work.")
        if not why and needs == "key" and not (status.get("capabilities") or {}).get("ai_key_saved"):
            why = "no Claude key is saved on this PC (Settings, For Nate, Claude)."
        if not why and needs == "signature" and not (status.get("signature") or {}).get("saved"):
            why = "no signature is saved yet (Settings, Welcome, sign on the pen pad)."
        if not why and needs in ("folder", "signature") and not status.get("roots"):
            why = "no documents folder is chosen (Settings, Your documents)."
        say(f"  {what}: " + (f"NOT READY: {why}" if why else "ready"))
    boxes = ((status.get("mailboxes") or {}).get("added") or [])
    for box in boxes:
        say(f"  Other mailbox at {_domain(box.get('address'))}: " + ("ready to be read" if box.get("may_read") else "NOT READY: “Winston may read this” is not ticked (Settings, Email and calendar)"))
    if not boxes:
        say("  Other mailboxes (fuzio.co.za, Proton): none added (Settings, Email and calendar, Add a mailbox).")

    say("")
    camera, learn = status.get("camera") or {}, ((status.get("welcome_runtime") or {}).get("camera") or {})
    say("Camera for Welcome: " + ("ready." if learn.get("pi_ready") else "NOT READY: the desk unit says its camera or face program is not available."))
    say("Face check at a waking touch: " + ("on." if camera.get("requested") else "off (Settings, Recognising your face)."))
    inside = status.get("signin") or {}
    say("Signed in to Winston (everyday things don't ask): " + (f"yes, until {inside.get('until')}." if inside.get("on") else "no; every one of them asks."))
    say("Seeing that it's him, for that and for whether he is at his desk: " + {
        "": "ready.", "off": "NOT READY: “Use my camera to check it’s you” is off (Settings, Recognising your face).", "not learned": "NOT READY: his face hasn't been learned yet (Settings, Teach me your face).",
        "old": "NOT READY: the desk unit needs build six.", "no camera": "NOT READY: the desk unit says its camera or face program is not available."}.get(
            str(inside.get("camera", "away")), "NOT READY: the desk unit is not connected."))
    say("WhatsApp: runs on the desk unit and cannot be seen from this PC. “2 Test the Pi” checks it.")
    say("Nate’s alert number typed in Settings: " + ("yes." if status.get("nate_alert_number") else "no; the number from the first pairing is used."))
    say("Starts when he signs in to Windows: " + ("yes." if status.get("start_at_sign_in") else "NO (Settings, “Start by myself when this PC is turned on”)."))
    writes = False
    if report is not None:
        try:
            probe = report / ".check-probe"
            probe.write_text("x", encoding="utf-8")
            probe.unlink()
            writes = True
        except OSError:
            writes = False
    say("Report folder can be written: " + ("yes." if writes else "NO."))
    faults = _errors(report) if report is not None else []
    say("")
    say("Last faults (time and kind only):" if faults else "Last faults: none recorded.")
    out.extend("  " + fault for fault in faults)
    return out


def answer(app) -> list:
    """The lines for this running app."""
    from . import paths
    worker = app.worker

    def ping():
        transport = getattr(worker, "transport", None)
        return transport.request({"op": "talk", "do": "status"}, timeout=6) if transport is not None else {}
    return lines(app.status(), app.cfg, getattr(worker, "m365", None) or getattr(app, "outlook", None), ping, paths.sub("Report"))


def watch(app, stop: threading.Event, every=2.0):
    """Answer when Nate's laptop asks. The request is an empty file; the answer is a text file beside it."""
    from . import paths
    while not stop.wait(every):
        try:
            folder = paths.sub("Report")
            if not (folder / ASK).exists():
                continue
            stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            try:
                text = "\n".join([f"Winston's check of himself, {stamp}", ""] + answer(app))
            except Exception as error:
                text = f"Winston's check of himself, {stamp}\n\nThe check itself failed ({type(error).__name__}). Copy this line to Claude."
            (folder / ANSWER).write_text(text + "\n", encoding="utf-8")
            (folder / ASK).unlink(missing_ok=True)
        except OSError:
            pass


def start(app):
    stop = threading.Event()
    threading.Thread(target=watch, args=(app, stop), name="winston-selfcheck", daemon=True).start()
    return stop
