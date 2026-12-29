"""Local control API for the window. Bound to 127.0.0.1 with a per-run token."""
from __future__ import annotations

import json
import logging
import mimetypes
import os
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote

from . import APP_VERSION, audio, browserai, calendars, day, fileindex, hello, itshim, lookup_desk, lookup_walk, navindex, notebook, ocr, paths, people, practice, preferences, quiet, reaching, screenoverlay, settingshelp, signature, signin, sshtools, touch, updates, winutil
from .fixtures import create_sample_folder
from .jobs import azores
from .outlook import Outlook, ConnectionProblem, MAILBOX
from .transport import TransientError

log = logging.getLogger("winston")

DEMO_REQUEST = {"building": "Azores", "unit": "3", "years": [2021, 2022], "root_id": "sample",
                "owner_register": "Owners register.csv"}


class App:
    """Glue between the HTTP API, the worker and the tray."""

    def __init__(self, cfg, worker):
        self.cfg, self.worker = cfg, worker
        self.token = secrets.token_urlsafe(24)
        self.window_seen = self.day_seen = 0.0
        self.quit_requested = threading.Event()
        self.tray = None
        self.server = None
        self._scan = {}
        self.microphone_lock = threading.RLock()
        self.audio = audio.Audio(cfg, worker.event)
        self.practice = practice.Practice(cfg, worker)
        self.practice_mode = False
        self.outlook = Outlook(paths.data_dir() / "outlook")
        self.appointments = day.Appointments(self.outlook)
        self.reach = worker.reach = reaching.Reach(self)
        self.updates = worker.updates = updates.Updates(self)
        self.hello = hello.Hello()
        self.signature = signature.Signature()
        self.signin = worker.signin = signin.SignIn(self)
        self.lookup = lookup_desk.Desk()
        self.walks = lookup_walk.Walks(self.lookup, self._claude_key, lambda do, **more: self.worker.desk_tell(do, **more))

    # ---------------------------------------------------------------- window
    def url(self):
        page = "Desk/index.html" if self.cfg.get("welcome_complete", False) else "Welcome%20UI/welcome.html"
        return f"http://127.0.0.1:{self.server.server_address[1]}/{page}#t={self.token}"

    def show_window(self):
        winutil.launch_window(self.url())
        self.worker.event("Window opened")
        return "opened"

    def show_setting(self, card=""):
        """Winston's Settings, opened on one card. He looks and changes it himself; nothing is switched here."""
        card = card if isinstance(card, str) and card.isalnum() else ""
        winutil.launch_window(f"http://127.0.0.1:{self.server.server_address[1]}/#t={self.token}" + (f"&open={card}" if card else ""))
        self.worker.event("Settings opened" + (f" on {card}" if card else ""))
        return "opened"

    def show_practice(self):
        if time.time() - self.window_seen < 4:
            hwnds = winutil.find_windows()
            if hwnds:
                winutil.focus_window(hwnds[0])
                return "focused"
        url = f"http://127.0.0.1:{self.server.server_address[1]}/Practice/practice.html#t={self.token}"
        winutil.launch_window(url)
        self.worker.event("Winston Practice opened")
        return "opened"

    def open_day(self):
        """From a card: bring Today forward if it is already open, instead of opening another window."""
        hwnds = winutil.find_windows() if time.time() - self.day_seen < 6 else []
        if not hwnds:
            return self.show_today()
        winutil.focus_window(hwnds[0])
        return "focused"

    @staticmethod
    def _claude_key() -> str:
        try:
            return browserai.load_key()
        except browserai.BrowserProblem:
            return ""

    def show_lookup(self, question=""):
        winutil.launch_window(f"http://127.0.0.1:{self.server.server_address[1]}/Lookup%20UI/lookup.html?q={quote(question)}#t={self.token}")
        self.worker.event("Lookup opened")

    def show_sign(self, mark=""):
        mark = mark if re.fullmatch(r"[0-9a-f]{32}", str(mark)) else ""
        winutil.launch_window(f"http://127.0.0.1:{self.server.server_address[1]}/sign.html?mark={mark}#t={self.token}")
        self.worker.event("A document was opened for his signature")

    def _signing(self, name, body):
        """The page where he sees the spot and says yes. Signing needs his fingerprint, asked for afresh every time."""
        import base64
        import hashlib
        from . import notebook, pdfsign, report
        from .jobs import signing
        mark = str(body.get("mark") or "")
        item = signing.pending(mark)
        if item is None:
            return {"error": "That one is no longer waiting. Ask me again to sign the document."}
        path = Path(item["path"])
        try:
            data = path.read_bytes()
        except OSError:
            signing.forget(mark)
            return {"error": "I can’t find that document any more. Nothing is signed."}
        if hashlib.sha256(data).hexdigest() != item["sha256"]:
            signing.forget(mark)
            return {"error": "That document has changed since I found it, so I’ve stopped. Ask me again."}
        try:
            if name == "sign-cancel":
                signing.forget(mark)
                return {"message": "Nothing was signed."}
            if name == "sign-move":
                page = int(body.get("page", item["page"]))
                if not 0 <= page < item["pages"]:
                    return {"error": "That page isn’t in the document."}
                if "across" in body:
                    item["box"] = pdfsign.around(data, page, float(body["across"]), float(body["down"]))
                elif page != item["page"]:
                    item["box"] = None                       # another page: he clicks where on it
                item["page"] = page
            if name in ("sign-page", "sign-move"):
                png, wide, high = pdfsign.picture(data, item["page"], item["box"])
                return {"name": path.name, "page": item["page"] + 1, "pages": item["pages"], "placed": item["box"] is not None, "how": item["how"], "date": item["date"],
                        "saved_as": pdfsign.beside(path).name, "width": wide, "height": high, "image": "data:image/png;base64," + base64.b64encode(png).decode("ascii")}
            if name == "sign-confirm":
                if item["box"] is None:
                    return {"error": "Click on the page where your signature should go first."}
                ink = self.signature.release(self.hello, f"sign {path.name}")          # his fingerprint, now, for this one document
                today = time.strftime("%d %B %Y").lstrip("0") if (item["date"] or body.get("date") is True) else ""
                signed = pdfsign.sign(data, ink, item["page"], item["box"], today)
                del ink
                out = pdfsign.beside(path)
                with open(out, "xb") as copy:                # a new file only: nothing is ever written over
                    try:
                        copy.write(signed)
                        copy.flush()
                    except OSError:                          # a full disk: half a contract must not lie there as "(signed)"
                        copy.close()
                        out.unlink(missing_ok=True)
                        raise
                if hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
                    raise pdfsign.Refused("The original changed while I was signing. Please check both files.")
                signing.forget(mark)
                when = time.strftime("%Y-%m-%d %H:%M")
                self.worker.event(f"Signed a copy: {out.name}, page {item['page'] + 1}, {when}")
                try:
                    notebook.note_help(item["job"], f"Signed a copy of {path.name} as {out.name}, page {item['page'] + 1}, {when}")
                except Exception:
                    pass
                report.add("document signed", "")
                return {"message": f"Signed. The copy is “{out.name}”, next to the original, which I haven’t changed. I haven’t sent it anywhere.", "saved_as": out.name}
        except pdfsign.Refused as why:
            return {"error": str(why)}
        except signature.SignatureProblem as why:
            report.add("signing refused", "")
            return {"error": f"{why}. Nothing was signed."}
        except FileExistsError:
            return {"error": "A signed copy with that name appeared meanwhile. Nothing was written over; please try again."}
        except (OSError, ValueError, TypeError):
            return {"error": "I couldn’t save the signed copy there. Nothing was changed."}
        raise ValueError("Unsupported request")

    def show_today(self):
        return self.show_window()

    def meeting_question(self) -> bool:
        """Whether a meeting question is still waiting for him. One nobody answered within a minute is dropped."""
        from .desktop import MEETING_ANSWER_SECONDS
        if not self.cfg.get("meeting_prompt_pending", False):
            return False
        if time.time() - float(self.cfg.get("meeting_prompt_at", 0) or 0) < MEETING_ANSWER_SECONDS:
            return True
        self.cfg.set("meeting_prompt_pending", False)
        return False

    # ---------------------------------------------------------------- Welcome's face step
    FACE_POSES = ("front", "left", "right", "up")          # the same four as desk/Welcome UI/welcome-flow.js and the desk unit

    def face_step(self, name, body):
        """The camera on the desk unit, for Welcome and Settings only. The picture passes through here to the page and is kept nowhere."""
        w = self.worker
        keep = lambda reply, *keys: {k: reply[k] for k in keys if k in reply}
        if name == "camera-preview-start":
            reply = w.camera("camera_preview_start", timeout=20)
            if reply.get("active") is not True:
                raise RuntimeError("I couldn’t open my camera just now.")
            w.event("The camera preview was opened")
            return {"frames": True, "transport": "private_link"}
        if name == "camera-preview-stop":
            try:
                w.camera("camera_preview_stop", timeout=10)
            except RuntimeError:
                pass                                      # it closes itself when nobody is asking
            return {"active": False}
        if name in ("camera-preview-state", "camera-preview-frame"):
            reply = w.camera(name.replace("-", "_"), timeout=6)
            return keep(reply, "active", "faces", "exclusive", "box", *(["jpeg"] if name.endswith("frame") else []))
        if name == "face-enroll":
            if body.get("consent") is not True or body.get("purpose") != "enrollment" or body.get("pose") not in self.FACE_POSES:
                raise ValueError("Learning a face needs your yes and one of the poses")
            reply = w.camera("face_enroll", timeout=25, consent=True, pose=body["pose"])
            if reply.get("saved") is True:
                w.event("His face was learned on the desk unit")
            return keep(reply, "status", "operation", "pose", "saved", "reason")
        reply = w.camera("face_verify", timeout=35)
        return keep(reply, "status", "operation", "reason")

    def release(self, approval_id, if_refused="unresolved"):
        """Give the desk unit a yes from this PC. `if_refused` is what the question goes back to when the desk unit plainly said no."""
        w = self.worker
        screenoverlay.answered(approval_id)
        if not w.store.approve_request(approval_id):
            return {"error": "That exact approval is no longer pending"}
        try:
            reply = w.approve_pending(approval_id)
        except Exception as exc:
            # Only a lost connection leaves it open whether the yes arrived.
            state = "unresolved" if isinstance(exc, TransientError) else if_refused
            w.store.finish_approval_request(approval_id, state, str(exc))
            return {
                "ok": False, "approval_id": approval_id, "state": state,
                "error": str(exc) + " Winston will reconcile this with the Pi; it is not approved.",
            }
        w.store.finish_approval_request(approval_id, "released")
        w.event(f"Trusted local approval released {approval_id}")
        return reply

    # ---------------------------------------------------------------- status
    def status(self):
        self.window_seen = time.time()
        cfg = self.cfg.snapshot()
        w = self.worker
        roots = {}
        for rid, r in cfg["roots"].items():
            roots[rid] = {"label": r["label"], "path": r["path"], "available": Path(r["path"]).is_dir()}
        pi = cfg["pi"]
        jobs = w.store.list(8, source=cfg["mode"])
        return {
            "resting": bool(getattr(w, "resting", False)),      # he is asleep until his case is touched: the window shows him having tea
            "version": APP_VERSION,
            "worker": w.status(),
            "user": os.environ.get("USERNAME", ""),
            "pid": os.getpid(),
            "mode": cfg["mode"],
            "welcome": {
                "complete": bool(cfg.get("welcome_complete", False)),
                "settings": self.welcome_settings(),
                "touch_practice": w.touch_practice_active(),
            },
            "welcome_runtime": {
                "voice": {**w.voice_status(), "describe": w.state.get("code") == "connected" and w.transport is not None and not w.transport.simulated},
                "speaker_verification": w.voiceid_status()["available"],
                "camera": w.camera_status(),
            },
            "camera": {
                "requested": bool(cfg.get("camera_checks_enabled", False)),
                "pi_status": cfg.get("camera_pi_status", "off"),
                "revision": int(cfg.get("camera_choice_revision", 0)),
                "voiceprint": "learned" if w.voiceid_status()["learned"] else "ready" if w.voiceid_status()["available"] else "not_installed",
            },
            "signin": self.signin.view(),
            "signature": self.signature.status(),
            "microphone": self.audio.status(),
            "touch": {
                "mapping": touch.normalize_shortcuts(cfg.get("touch_shortcuts")),
                "listening_available": bool(cfg.get("listening_available", False)),
                "meeting_prompt_pending": self.meeting_question(),
                "meeting_recording": bool(cfg.get("meeting_recording", False)),
                "meeting_backend": "not_wired",
            },
            "text_size": preferences.get(self.cfg, "page_text"),
            "quiet": quiet.reason(self.cfg),
            "keys_taken": list(getattr(getattr(self, "keys", None), "taken", [])),
            "start_at_sign_in": winutil.start_at_sign_in_healthy(),
            "updates": self.updates.view(),
            "nate_alert_number": str(cfg.get("nate_alert_number", "") or ""),
            "mailboxes": self._mailbox_list(),
            "roots": roots,
            "drafts_dir": cfg["drafts_dir"],
            "sender": cfg["sender"],
            "pi": {k: pi[k] for k in ("host", "port", "user", "host_key_fingerprint", "enrolled", "identity_changed")},
            "jobs": [_job_view(j) for j in jobs],
            "approvals": w.store.approval_requests(12),
            "troubleshooting": _troubleshooting_view(w.store),
            "microsoft365": self.outlook.status(),
            "desktop": {
                "notifications_enabled": bool(cfg.get("desktop_notifications", True)),
                "muted": bool(cfg.get("winston_muted", False)),
                "available": bool(self.tray and self.tray.icon.visible),
                "helper": getattr(self, "desktop", None).status() if getattr(self, "desktop", None) else
                    {"ready": False, "pending": 0, "failed": 0, "last_error": "desktop helper not started"},
                "requests": w.store.desktop_requests(8),
            },
            "index": getattr(self, "indexer", None).status() if getattr(self, "indexer", None) else
                {"state": "not_started", "message": "File index worker is not running."},
            "navigation_index": self.navigation_index_status(),
            "capabilities": {
                "index_scope": cfg.get("index_scope", "approved_roots"),
                "whole_pc_roots": fileindex.fixed_drive_roots(),
                "ocr": ocr.capability(),
                "screen_analysis_enabled": bool(cfg.get("screen_analysis_enabled", False)),
                "vision_provider_configured": bool(cfg.get("vision_provider_url", "")),
                "screen_ai_enabled": bool(cfg.get("screen_ai_enabled", False)),
                "ai_key_saved": browserai.key_saved(), "youtube_key_saved": lookup_desk.youtube_key_saved(),
                "helper_enabled": bool(cfg.get("helper_enabled", True)),
                "interaction_channels": ["winston_ui", "whatsapp"],
            },
            "events": list(w.events)[-40:],
            "demo": {"link_up": w.sim.link_up, "identity_changed": w.sim.identity_changed,
                     "jobs": list(w.sim.jobs.values())} if cfg["mode"] == "demo" else None,
        }

    # --------------------------------------------------------------- actions
    @staticmethod
    def navigation_index_status():
        path = navindex.index_path()
        if not path.is_file():
            return {
                "available": False,
                "path": str(path),
                "message": "The approved company navigation index is unavailable.",
            }
        try:
            coverage = navindex.coverage()["summary"]
            return {
                "available": True,
                "path": str(path),
                "files": coverage.get("files", 0),
                "cloud_only": coverage.get("cloud_only", 0),
                "roots": coverage.get("roots", 0),
                "message": "Approved company navigation index is available.",
            }
        except Exception as exc:
            return {
                "available": False,
                "path": str(path),
                "message": f"Company navigation index could not be read: {type(exc).__name__}",
            }

    def _mailbox_list(self):
        from . import mailbox
        return {"added": mailbox.here(self.cfg).listed(), "shared": mailbox.SHARED, "anthropic": mailbox.ANTHROPIC,
                "presets": {kind: {key: preset[key] for key in ("label", "address", "imap_host", "imap_port", "smtp_host", "smtp_port")}
                            for kind, preset in mailbox.PRESETS.items()}}

    def _mailboxes(self, name, body):
        """His other mailboxes, from Settings. A password comes in here once, is locked by Windows and is never sent back, logged
        or put in an event; only the address is named in the log."""
        from . import mailbox
        boxes, w = mailbox.here(self.cfg), self.worker
        try:
            if name == "mailbox-certificate":
                chosen = winutil.choose_file("Choose the certificate the Bridge exported (cert.pem)", (("Certificates", "*.pem *.crt *.cer"), ("All files", "*.*")))
                return {"path": chosen} if chosen else {"cancelled": True}
            if name == "mailbox-add":
                port = lambda key: body.get(key) if str(body.get(key) or "").strip() else None
                box = boxes.add(str(body.get("kind") or ""), body.get("address"), body.get("password"), imap_host=body.get("imap_host") or "",
                                imap_port=port("imap_port"), smtp_host=body.get("smtp_host") or "", smtp_port=port("smtp_port"),
                                certificate=str(body.get("certificate") or ""), may_read=body.get("may_read") is True)
                w.event(f"Mailbox added: {box['address']}")
                try:
                    boxes.check(box)
                except mailbox.Problem as exc:
                    return {"message": f"Added, but I couldn’t log in yet: {exc}", "mailboxes": boxes.listed()}
                return {"message": f"Added. I can log in to {box['address']}.", "mailboxes": boxes.listed()}
            if name == "mailbox-remove":
                boxes.remove(str(body.get("id") or ""))
                w.event("A mailbox and its password were removed")
                return {"message": "Removed, and its password is deleted.", "mailboxes": boxes.listed()}
            if name == "mailbox-read":
                boxes.allow(str(body.get("id") or ""), body.get("may_read") is True)
                return {"mailboxes": boxes.listed()}
        except mailbox.Problem as exc:
            return {"error": str(exc)}
        raise ValueError("Unsupported request")

    def _calendars(self, name, body):
        """Which of his Outlook calendars I read. Only he changes this, here in Settings."""
        box, mailbox_ = self.outlook, str(body.get("mailbox") or "").strip().casefold()
        try:
            if name != "calendars" and mailbox_ not in box.calendar_accounts():
                raise ConnectionProblem("Connect that mailbox's calendar first.")
            said = ""
            if name == "calendar-switch":
                box.switch_calendar(mailbox_, body.get("key") or "", body.get("on") is True)
            elif name == "calendar-add":
                said = f"Added. I can read the calendar of {box.add_calendar(mailbox_, body.get('address'))}."
            elif name == "calendar-remove":
                box.forget_calendar(mailbox_, str(body.get("address") or "").strip().casefold())
                said = "Removed. I won't look there any more."
            if name != "calendars":
                self.appointments.next = 0.0                   # Today follows at once
                if name == "calendar-switch":
                    return {"ok": True}
            rows = calendars.everything(box)
            return {"message": said, "standing": box.standing("calendar_shared"), "accounts": box.calendar_accounts(),
                    "missing": any(row.get("unlisted") for row in rows),
                    "calendars": [{**{key: row[key] for key in ("key", "mailbox", "address", "shared", "added", "main", "on")}, "name": calendars.called(row),
                                   "may": not row["shared"] or box.may_read_shared(row["mailbox"])} for row in rows if not row.get("unlisted")]}
        except ConnectionProblem as problem:
            return {"error": str(problem)}

    def action(self, name, body):
        w, cfg = self.worker, self.cfg
        if name == "day" or name.startswith("day-"):
            return day.action(self, name, body)
        if name == "notebook" or name.startswith("notebook-"):
            return notebook.action(self, name, body)
        if name == "preferences" or name.startswith("preference-"):
            return preferences.action(self, name, body)
        if name in itshim.NAMES:
            try:
                return itshim.action(self, name, body)
            except RuntimeError as exc:
                return {"error": str(exc)}
        if name == "command":
            text = body.get("text")
            if not isinstance(text, str) or len(text) > 4000:
                return {"error": "That's too long for one line. Please make it shorter."}
            from . import commands
            found = commands.parse(text)
            if found:
                return {"handled": True, "said": commands.run(self, *found)}
            return commands.email(self, text) or {"handled": False}
        if name in ("sign-page", "sign-move", "sign-confirm", "sign-cancel"):
            return self._signing(name, body)
        if name.startswith("mailbox-"):
            return self._mailboxes(name, body)
        if name == "ask-desk":
            # What he typed in Ask Winston and this PC has no short command for: the same conversation as a spoken question.
            text = body.get("text")
            if not isinstance(text, str) or not 0 < len(text.strip()) <= 600 or cfg.get("mode") == "demo" or getattr(self, "practice_mode", False):
                return {"handled": False}
            if not w.desk_type(text):
                return {"handled": False}
            return {"handled": True, "said": "I’m on it. My answer will come up on your screen."}
        if name in ("voice-prepare", "voice-preview", "voice-stop"):
            return w.voice_request(name.removeprefix("voice-"), body.get("voice"))
        if name == "signin-begin":
            if said := self.signin.begin():
                return {"error": said}
            return self.signin.view()
        if name == "signin-end":
            self.signin.end()
            return self.signin.view()
        if name == "camera-refresh":
            return w.camera_status(ask=True)
        if name in ("camera-preview-start", "camera-preview-state", "camera-preview-frame", "camera-preview-stop", "face-enroll", "face-verify"):
            return self.face_step(name, body)
        if name == "voice-refresh":
            found = w.refresh_voices()
            voices = [{"id": v["id"], "name": v["name"]} for v in found.get("catalog") or [] if isinstance(v, dict) and v.get("id") and v.get("name")]
            return {"voices": voices, "reached": bool(voices), "said": "" if voices else "I can’t reach my voices on the desk just now."}
        if name == "voice-describe":
            from . import helper
            found = w.voices("describe", description=helper.voice_description(cfg, body.get("words")))
            return {"samples": [{"id": mark, "name": f"Your description, {n}"} for n, mark in enumerate(found.get("samples") or [], 1)],
                    "left": found.get("left")}
        if name == "voice-keep":
            voice = body.get("voice")
            if not isinstance(voice, str) or not voice.startswith("own-") or len(voice) > 8:
                raise ValueError("Choose one of the samples first")
            kept = w.voices("choose", voice=voice, name="Your own")
            return {"voice": {"id": kept.get("voice"), "name": "Your own"}}
        if name == "voice-say":
            raise RuntimeError("Pi voice narration is not available; captions remain available")
        if name == "capability-help":
            from .capabilityguide import capability_index, explain, help_request
            from .worker import JOB_KINDS
            if body.get("catalog") is True:
                return {"capabilities": list(capability_index(JOB_KINDS).values())}
            query = body.get("question")
            if not isinstance(query, str) or len(query) > 500 or not help_request(query):
                return {"handled": False}
            return {"handled": True, **explain(query, JOB_KINDS, connected=w.state.get("code") == "connected",
                                               practice=cfg.get("mode") == "demo" or self.practice_mode)}
        if name == "maintenance-feedback":
            text = body.get("message")
            if not isinstance(text, str) or not text.strip() or len(text) > 480:
                return {"error": "Write a short note for Nate, up to 480 characters."}
            if cfg.get("mode") == "demo" or getattr(self, "practice_mode", False):
                return {"message": "Practice only. Your note stays here."}
            transport = w.transport
            if transport is None:
                return {"error": "Winston’s Pi is offline. Your note is still in the box."}
            result = transport.request({"op": "maintenance_feedback", "id": body.get("id"), "message": text.strip()}, timeout=10)
            if not result.get("ok"):
                return {"error": "The Pi couldn’t accept the note. You can retry."}
            return {"message": "Your note is with Winston, ready for WhatsApp delivery to Nate."}
        if name.startswith("people"):
            try:
                if name == "people-add":
                    people.add(body.get("name"), body.get("address"))
                elif name == "people-remove":
                    people.remove(str(body.get("name") or ""))
                elif name == "people-proposed":
                    count = people.answer(body.get("yes") is True, [list(map(str, r)) for r in body.get("rows") or [] if isinstance(r, list)])
                    w.event(f"Nate's list of people: {count} added" if count else "Nate's list of people was not used")
                elif name != "people":
                    return {"error": "unknown request"}
            except people.Wrong as why:
                return {"error": str(why)}
            return people.view()
        if name == "update-check":
            return {"message": self.updates.check()}
        if name == "update-key":
            # A read-only GitHub key for the one repository, typed here by a person. Encrypted for this Windows user, never shown again.
            try:
                updates.save_key(str(body.get("key") or "")) if body.get("key") else updates.forget_key()
            except ValueError as exc:
                return {"error": str(exc)}
            w.event("Update key saved" if body.get("key") else "Update key removed")
            return {"message": "Key saved" if body.get("key") else "Key removed"}
        if name == "update-answer":
            choice = body.get("choice")
            if choice not in ("now", "tonight", "no"):
                return {"error": "Choose Install now, Tonight or Not now."}
            return {"message": self.updates.answer(choice)}
        if name == "nate-number":
            # Where Winston's alerts for Nate go. Typed here by a person; Winston has no tool that can change it.
            number = re.sub(r"[\s()-]", "", str(body.get("number") or ""))
            if number.startswith("0") and len(number) == 10:
                number = "+27" + number[1:]                  # a South African cellphone number as it is usually written
            if not re.fullmatch(r"\+[1-9][0-9]{7,14}", number):
                return {"error": "That doesn’t look like a cellphone number. Write it like +27 82 123 4567."}
            if cfg.get("mode") == "demo" or getattr(self, "practice_mode", False):
                return {"message": "Practice only. Nothing was changed."}
            transport = w.transport
            try:
                result = transport.request({"op": "maintainer_number", "number": number}, timeout=10) if transport is not None else {}
            except Exception:
                result = {}
            if not result.get("ok"):
                return {"error": "My desk unit couldn’t take the number just now. It may need its update, or it isn’t connected."}
            cfg.set("nate_alert_number", number)
            w.event("Nate's alert number was changed in Settings")
            return {"message": "Saved. Nate must send me one WhatsApp message from that number before my alerts can reach it."}
        if name == "practice-status":
            return self.practice.status()
        if name == "practice-select":
            return self.practice.select(str(body.get("scenario", "")))
        if name == "practice-observe":
            return self.practice.observe(
                str(body.get("scenario", "")), body.get("observation", ""), body.get("outcome", ""),
            )
        if name == "practice-run":
            return self.practice.run(str(body.get("scenario", "")), body.get("request_id", ""))
        if name == "desk-microphones":
            # The microphones on his desk are the only ones. "toggle" is the same as one tap on Winston's head.
            do = body.get("do") or "status"
            if do not in ("status", "toggle", "hear"):
                raise ValueError("Unsupported request")
            if do == "hear":
                heard = w.desk_hear()
                return {"reached": bool(heard), "heard": heard,
                        "said": {"clear": "I heard you clearly.", "unclear": "I heard a voice, but not clearly enough to make out the words. Try a little closer to me.",
                                 "nothing": "I heard nothing in ten seconds. Speak towards me, and if it stays like this tell Nate.",
                                 "old": "My desk unit needs its update before I can do this."}.get(heard, "I can’t reach my microphones on the desk just now.")}
            now = w.desk_talk(do)
            if do == "toggle":
                cfg.set("listening_available", now == "open")
            return {"reached": bool(now), "state": now,
                    "said": {"open": "They’re on: I’m listening.", "waiting": "They’re on. Say “Winston” and I’ll listen.", "closed": "They’re off. Tap me, or press the button, to switch them on.",
                             "lent": "They’re busy with a voice lesson just now."}.get(now, "I can’t reach my microphones on the desk just now.")}
        if name == "microphone-status":
            return self.audio.status()
        if name == "microphone-configure":
            return self.audio.configure(body.get("mode"), body.get("device_id", ""))
        if name == "microphone-test-start":
            with self.microphone_lock:
                desktop = getattr(self, "desktop", None)
                if cfg.get("meeting_recording", False) or cfg.get("meeting_prompt_pending", False):
                    return {"error": "The microphone test is unavailable during a meeting or meeting confirmation."}
                if desktop and desktop.voice.active():
                    return {"error": "Stop the local desk voice before starting the microphone test."}
                return self.audio.start("mic_test")
        if name == "microphone-test-stop":
            return self.audio.stop()
        if name == "meeting-confirm-start":
            if not cfg.get("meeting_prompt_pending", False):
                return {"error": "There is no pending meeting-start question."}
            cfg.set("meeting_prompt_pending", False)
            return {
                "ok": False,
                "state": "unavailable",
                "error": "Meeting recording is not wired in this candidate. No audio was captured.",
            }
        if name == "meeting-decline":
            cfg.set("meeting_prompt_pending", False)
            return {"ok": True, "state": "declined"}
        if name == "microsoft365-status":
            return self.outlook.status()
        if name in ("calendars", "calendar-switch", "calendar-add", "calendar-remove"):
            return self._calendars(name, body)
        if name == "microsoft365-wanted":
            return self.outlook.want(body.get("mailbox") or MAILBOX, body.get("capabilities") or [])
        if name == "microsoft365-connect":
            return self.outlook.start(
                body.get("mailbox") or MAILBOX,
                body.get("capabilities") or [],
                body.get("resource", ""),
            )
        if name == "microsoft365-disconnect":
            return self.outlook.disconnect(body.get("mailbox") or MAILBOX)
        if name == "microsoft365-verify":
            try:
                return self.outlook.verify(
                    body.get("mailbox") or MAILBOX,
                    body.get("capability") or "outlook_index",
                    body.get("resource", ""),
                )
            except ConnectionProblem as exc:
                return {"error": str(exc), "state": "unverified"}
        if name == "pause":
            w.pause()
        elif name == "resume":
            w.resume()
        elif name == "retry":
            w.retry_now()
        elif name == "index-scope":
            scope = body.get("scope")
            if scope not in ("approved_roots", "whole_pc"):
                return {"error": "Index scope must be approved_roots or whole_pc"}
            cfg.set("index_scope", scope)
            w.event(f"Index scope changed to {scope}")
            if getattr(self, "indexer", None):
                self.indexer.refresh_now()
        elif name == "screen-analysis":
            enabled = bool(body.get("enabled"))
            cfg.set("screen_analysis_enabled", enabled)
            w.event("Screen analysis " + ("enabled" if enabled else "disabled"))
        elif name == "screen-ai":
            enabled = bool(body.get("enabled"))
            cfg.set("screen_ai_enabled", enabled)
            w.event("Claude may explain what is on the screen" if enabled else "Nothing on the screen is sent to Claude")
        elif name == "show-me":
            question = body.get("question")
            if not isinstance(question, str) or not question.strip() or len(question) > 500:
                return {"error": "Tell me what you're trying to do, in a sentence."}
            if not cfg.get("screen_analysis_enabled", False):
                return {"error": settingshelp.blocked("screen_look", self)}
            if getattr(self, "_showing", None) and self._showing.is_alive():
                return {"error": "I'm still looking. One moment."}
            from . import showme
            self._showing = threading.Thread(target=showme.answer, args=(question.strip(), self), name="winston-show-me", daemon=True)
            self._showing.start()
        elif name == "helper":
            enabled = bool(body.get("enabled"))
            cfg.set("helper_enabled", enabled)
            w.event("Claude may step in when Winston is stuck" if enabled else "Claude no longer steps in when Winston is stuck")
        elif name == "ai-key":
            # The key is encrypted for this Windows user, and never sent back to the page or logged.
            try:
                browserai.save_key(str(body.get("key") or "")) if body.get("key") else browserai.forget_key()
            except ValueError as exc:
                return {"error": str(exc)}
            w.event("Claude key saved" if body.get("key") else "Claude key removed")
        elif name == "youtube-key":
            try:
                lookup_desk.save_youtube_key(str(body.get("key") or "")) if body.get("key") else lookup_desk.forget_youtube_key()
            except ValueError as exc:
                return {"error": str(exc)}
            w.event("YouTube key saved" if body.get("key") else "YouTube key removed")
        elif name == "signature-save":
            try:
                saved = self.signature.save(body.get("picture"))
            except signature.SignatureProblem as problem:
                return {"error": str(problem)}
            w.event("Signature saved on this PC, locked to this Windows account")           # never the picture, or anything about it
            return saved
        elif name == "signature-delete":
            saved = self.signature.delete()
            w.event("Signature deleted from this PC")
            return saved
        elif name == "mute":
            muted = bool(body.get("muted"))
            cfg.set("winston_muted", muted)
            preferences.follow(self)
            w.event("Winston muted: what he would say shows on screen instead" if muted else "Winston unmuted")
        elif name == "welcome-settings":
            if "settings" in body:
                settings = body.get("settings")
                if not isinstance(settings, dict):
                    return {"error": "Welcome settings must be an object"}
                if "about" in settings:
                    settings = {**settings, "about": preferences.clean_about(settings["about"])}
                cfg.save_welcome(settings, complete=bool(body.get("complete")))
                preferences.follow(self)
                w.event("Welcome settings and touch shortcuts saved")
            return self.welcome_settings()
        elif name == "welcome-progress":
            return self.welcome_progress(body)
        elif name == "welcome-restart":
            if body.get("confirm") is not True:
                return {"error": "Confirm before restarting Welcome."}
            cfg.restart_welcome()
            w.event("Welcome restarted; saved preferences and connections were kept")
            return self.welcome_state()
        elif name == "welcome-finish":
            return self.welcome_finish(body)
        elif name == "touch-practice":
            w.set_touch_practice(bool(body.get("on")))
            return {"ok": True, "active": w.touch_practice_active(), "until": time.time() + 300
                    if w.touch_practice_active() else 0}
        elif name == "touch-practice-events":
            events = w.store.touch_practice_events(body.get("after", 0), 30)
            return {"events": events}
        elif name == "approval-confirm":
            approval_id = str(body.get("approval_id", ""))
            if said := itshim.before_yes(self, approval_id):
                return {"error": said}
            return self.release(approval_id)
        elif name == "approval-decline":
            approval_id = str(body.get("approval_id", ""))
            self.signin.said_no.add(approval_id)              # his no wins from a look that is still going on
            screenoverlay.answered(approval_id)
            try:
                reply = w.decline_pending(approval_id)
            except Exception as exc:
                w.store.finish_approval_request(approval_id, "unresolved_decline", str(exc))
                return {
                    "ok": False, "approval_id": approval_id,
                    "state": "unresolved_decline", "error": str(exc),
                }
            w.store.finish_approval_request(approval_id, "declined")
            return reply
        elif name == "troubleshoot-reply":
            job_id = str(body.get("job_id", ""))
            stop = body.get("action") == "cancel"
            text = body.get("reply")
            if not stop and (not isinstance(text, str) or not text.strip() or len(text) > 1000):
                return {"error": "Type your answer first (up to 1000 characters)."}
            try:
                w.troubleshoot_reply(job_id, None if stop else text.strip(), "cancel" if stop else None)
            except Exception as exc:
                return {"error": str(exc)}
            screenoverlay.answered(job_id)
            return {"message": "Stopped. Winston will close this problem." if stop
                    else "Sent. Winston will carry on from your answer."}
        elif name == "camera-settings":
            enabled = bool(body.get("enabled"))
            cfg.set("camera_checks_enabled", enabled)
            cfg.set("camera_choice_revision", int(cfg.get("camera_choice_revision", 0)) + 1)
            cfg.set(
                "camera_pi_status",
                "pending_enable" if enabled else "pending_disable",
            )
            w.event(
                "Camera checks "
                + ("requested; waiting for Pi acknowledgement"
                   if enabled else "disabled locally; waiting for Pi to release the device")
            )
            return {
                "enabled": enabled,
                "pi_status": cfg.get("camera_pi_status"),
                "complete": False,
            }
        elif name == "camera-delete":
            cfg.set("camera_checks_enabled", False)
            cfg.set("camera_choice_revision", int(cfg.get("camera_choice_revision", 0)) + 1)
            cfg.set("camera_pi_status", "pending_delete")
            w.event("Face profile deletion requested; waiting for Pi acknowledgement")
            return {
                "enabled": False,
                "pi_status": "pending_delete",
                "complete": False,
            }
        elif name == "lookup-ask":
            question = body.get("question")
            previous = body.get("previous")
            if not isinstance(question, str) or len(question) > 300:
                return {"message": "Please ask a question of 300 characters or fewer."}
            previous_is_id = isinstance(previous, str) and 0 < len(previous) <= 64
            previous_is_result = isinstance(previous, dict) and len(previous) <= 100
            if previous is not None and not (previous_is_id or previous_is_result):
                return {"message": "The previous Lookup answer is not available. Ask the opening question again."}
            return self.lookup.ask(question, previous)
        elif name == "lookup-explain":
            return self.walks.start(body.get("id"))
        elif name == "lookup-explain-where":
            return self.walks.where(body.get("walk"))
        elif name == "lookup-explain-stop":
            return self.walks.stop()
        elif name == "quit":
            self.quit_requested.set()
        elif name == "show":
            return {"result": self.show_practice() if self.practice_mode else self.show_window()}
        elif name == "choose-folder":
            current = cfg.get("roots").get("sample")
            initial = str(Path(current["path"]).parent) if current else None
            p = body.get("path") if body.get("path") and os.environ.get("WINSTON_TEST_API") else \
                winutil.choose_folder("Choose the documents folder Winston may read", initial)
            if not p:
                return {"cancelled": True}
            if not Path(p).is_dir():
                return {"error": "That folder does not exist"}
            cfg.set_root("sample", Path(p).name, p)
            w.event(f"Documents folder set to “{Path(p).name}”")
            w.wake.set()
        elif name in ("add-folder", "add-usual-folders"):
            # More places he lets Winston read, beside the first folder. He chooses them himself, here, at his PC.
            from . import reach
            if name == "add-folder":
                chosen = body.get("path") if body.get("path") and os.environ.get("WINSTON_TEST_API") else \
                    winutil.choose_folder("Choose another folder Winston may read")
                if not chosen:
                    return {"cancelled": True}
                wanted = [chosen]
            else:
                wanted = [str(folder) for folder in reach.usual(body.get("home") if os.environ.get("WINSTON_TEST_API") else None)]
            added, refused = [], []
            for folder in wanted:
                why = reach.refuse(folder)
                if why:
                    refused.append(why)
                    continue
                have = {str(Path(r["path"]).resolve()).casefold() for r in cfg.get("roots").values()}
                if str(Path(folder).resolve()).casefold() in have:
                    continue
                cfg.set_root(reach.name_for(folder, cfg.get("roots")), Path(folder).name, str(Path(folder)))
                added.append(Path(folder).name)
            if added:
                w.event("Folders added: " + ", ".join(added))
                w.wake.set()
            if not added and refused:
                return {"error": refused[0]}
            return {"added": added, "refused": refused}
        elif name == "remove-folder":
            from . import reach
            if not reach.forget(cfg, str(body.get("id") or "")):
                return {"error": "I don’t know that folder."}
            w.event("A folder was removed from what I may read")
            w.wake.set()
        elif name == "create-sample":
            parent = body.get("path") if body.get("path") and os.environ.get("WINSTON_TEST_API") else \
                winutil.choose_folder("Where should Winston create the synthetic sample folder?")
            if not parent:
                return {"cancelled": True}
            root = create_sample_folder(Path(parent))
            cfg.set_root("sample", root.name, str(root))
            w.event(f"Created synthetic sample folder “{root.name}” and selected it")
            w.wake.set()
        elif name == "start-at-sign-in":
            winutil.set_start_at_sign_in(bool(body.get("enabled")))
            cfg.set("start_at_sign_in", bool(body.get("enabled")))
            w.event("Start at sign-in " + ("turned on" if body.get("enabled") else "turned off"))
        elif name == "open-drafts":
            d = Path(cfg.get("drafts_dir"))
            d.mkdir(parents=True, exist_ok=True)
            os.startfile(str(d))
        elif name == "open-result":
            job = w.store.get(body.get("job_id", ""))
            if not job or not job["result"]:
                return {"error": "No result for that job"}
            if "draft_file" not in job["result"]:
                return {"error": "This job has no draft file"}
            target = Path(job["result"]["draft_file"])
            if body.get("which") == "draft":
                os.startfile(str(target))
            else:
                winutil.reveal_in_explorer(target)
        # ------------------------------------------------ Pi enrollment (real)
        elif name == "enroll-scan":
            host, port, user = body.get("host", "").strip(), int(body.get("port") or 22), body.get("user", "").strip()
            if not host or not user:
                return {"error": "Enter the Pi address and the worker account name"}
            pub = sshtools.ensure_device_key(f"winston-device-{cfg.get('device_id')}")
            keys, err = sshtools.scan_host_keys(host, port)
            if not keys:
                return {"error": f"Could not reach the Pi to read its identity ({err or 'no answer'})",
                        "device_public_key": pub}
            self._scan = {"host": host, "port": port, "user": user, "keys": keys}
            restrict = ('restrict,command="/usr/local/lib/winston/winston-job-gate --device '
                        + cfg.get("device_id") + '" ')
            return {"fingerprints": [{"type": t, "fingerprint": f} for t, _, f in keys],
                    "device_public_key": pub, "authorized_keys_line": restrict + pub}
        elif name == "enroll-confirm":
            expected = sshtools.normalise_fingerprint(body.get("fingerprint", ""))
            s = self._scan
            if not s:
                return {"error": "Read the Pi identity first"}
            keys, _ = sshtools.scan_host_keys(s["host"], s["port"])
            match = [k for k in keys if k[2] == expected]
            if not match:
                w.event("Enrollment refused: the fingerprint you entered does not match the Pi", "warn")
                return {"error": "The fingerprint does not match what the Pi presented. Do not continue — "
                                 "check the fingerprint shown on the Pi itself."}
            t, blob, fp = match[0]
            sshtools.pin_host_key(s["host"], s["port"], t, blob)
            cfg.update_pi(host=s["host"], port=s["port"], user=s["user"], host_key_fingerprint=fp,
                          enrolled=True, identity_changed=False)
            cfg.set("mode", "pi")
            w.event(f"Enrolled Pi {s['host']} with verified host key {fp}")
            w.wake.set()
        elif name == "use-demo":
            cfg.set("mode", "demo")
            w.event("Switched to LOCAL DEMO mode (simulated Pi)")
            w.wake.set()
        # ------------------------------------------------------- demo controls
        elif name == "demo-submit":
            if cfg.get("mode") != "demo":
                return {"error": "Demo jobs are only available in demo mode"}
            jid, new = w.sim.submit("azores-unit3-2021-2022", azores.KIND, DEMO_REQUEST)
            w.event(f"[SIMULATED] Pi queued request as {jid}" if new else
                    f"[SIMULATED] Duplicate request — Pi already has it as {jid}; nothing new queued")
            w.wake.set()
            return {"job_id": jid, "new": new}
        elif name == "demo-submit-job":
            # Simulated Pi request for any registered job kind (used by the test harness).
            if cfg.get("mode") != "demo":
                return {"error": "Demo jobs are only available in demo mode"}
            from .worker import JOB_KINDS
            if body.get("kind") not in JOB_KINDS:
                return {"error": "Unknown job kind"}
            jid, new = w.sim.submit(str(body.get("request_key") or time.time()), body["kind"], body.get("params") or {})
            w.event(f"[SIMULATED] Pi queued {body['kind']} request as {jid}" if new else
                    f"[SIMULATED] Duplicate request — Pi already has it as {jid}")
            w.wake.set()
            return {"job_id": jid, "new": new}
        elif name == "demo-link":
            w.sim.link_up = bool(body.get("up"))
            w.event("[SIMULATED] Network link " + ("restored" if w.sim.link_up else "dropped"),
                    "info" if w.sim.link_up else "warn")
            if w.sim.link_up:
                w.wake.set()
        elif name == "demo-identity":
            w.sim.identity_changed = bool(body.get("changed"))
            w.event("[SIMULATED] Pi host key changed" if w.sim.identity_changed
                    else "[SIMULATED] Demo device re-enrolled with the new Pi identity")
            w.wake.set()
        elif name == "demo-redeliver":
            w.sim.redeliver(body.get("job_id", ""))
            w.event(f"[SIMULATED] Pi re-sent job {body.get('job_id')} (as if it missed the result)")
            w.wake.set()
        elif name == "demo-reset":
            w.sim.reset()
            w.store.delete_source("demo")
            w.event("[SIMULATED] Demo queue cleared (existing drafts on disk are kept)")
        else:
            return {"error": "unknown action"}
        return {"ok": True}

    def welcome_settings(self):
        cfg = self.cfg.snapshot()
        settings = dict(cfg.get("welcome_settings") or {})
        shortcuts = touch.normalize_shortcuts(cfg.get("touch_shortcuts"))
        settings["taps"] = {gesture: {"action": action} for gesture, action in shortcuts.items()}
        return settings

    # First-run Welcome. Progress is saved as Craige goes; only welcome-finish marks it complete.
    WELCOME_STAGES = ("hello", "style", "intro", "face", "voiceid", "microsoft365", "email", "day", "about", "signature", "feedback", "finish")
    WELCOME_PROGRESS_KEYS = ("name", "voice", "personality", "choices", "about")

    def welcome_state(self):
        cfg = self.cfg.snapshot()
        progress = cfg.get("welcome_progress") or {}
        stage = progress.get("stage")
        return {
            "complete": bool(cfg.get("welcome_complete", False)),
            "stage": stage if stage in self.WELCOME_STAGES else "hello",
            "settings": self.welcome_settings(),
        }

    def welcome_progress(self, body):
        """Remember where Welcome is and the choices so far. Never touches taps, camera state or completion."""
        if "stage" not in body:
            return self.welcome_state()
        stage, patch = body.get("stage"), body.get("settings") or {}
        if stage not in self.WELCOME_STAGES:
            return {"error": "Unknown Welcome stage"}
        if not isinstance(patch, dict):
            return {"error": "Welcome settings must be an object"}
        current = self.cfg.get("welcome_settings") or {}
        if "about" in patch:
            patch = {**patch, "about": preferences.clean_about(patch["about"])}
        current.update({key: value for key, value in patch.items() if key in self.WELCOME_PROGRESS_KEYS})
        self.cfg.set("welcome_settings", current)
        self.cfg.set("welcome_progress", {"stage": stage, "at": time.time()})
        return self.welcome_state()

    def welcome_finish(self, body):
        """The final Finish: save what was chosen, keep the current taps and camera choice, and mark complete."""
        patch = body.get("settings") or {}
        if not isinstance(patch, dict):
            return {"error": "Welcome settings must be an object"}
        settings = {**self.welcome_settings(), **patch}
        if "about" in settings:
            settings["about"] = preferences.clean_about(settings["about"])
        privacy = dict(settings.get("privacy") or {})
        privacy.setdefault("cameraChecks", bool(self.cfg.get("camera_checks_enabled", False)))
        settings["privacy"] = privacy
        self.cfg.save_welcome(settings, complete=True)
        self.cfg.set("welcome_progress", {"stage": "finish", "at": time.time(), "done": True})
        self.worker.event("Welcome finished")
        self.outlook.warm_connections()
        return self.welcome_state()

    # ------------------------------------------------------------------ http
    def serve(self, port=0):
        app = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _host_ok(self):
                host = self.headers.get("Host", "")
                return host in (f"127.0.0.1:{self.server.server_address[1]}", f"localhost:{self.server.server_address[1]}")

            def _send(self, code, body, ctype="application/json"):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy",
                                 "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
                                 "img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
                                 "connect-src 'self' blob:; frame-src 'self' https://www.youtube-nocookie.com")
                try:
                    self.end_headers()
                    self.wfile.write(data)
                except ConnectionError:      # he moved to another page before the answer was ready
                    self.close_connection = True

            def _authed(self):
                return self._host_ok() and secrets.compare_digest(self.headers.get("X-Winston-Token", ""), app.token)

            def do_GET(self):
                if not self._host_ok():
                    return self._send(403, {"error": "forbidden"})
                if self.path.startswith("/api/status"):
                    if not self._authed():
                        return self._send(401, {"error": "unauthorised"})
                    return self._send(200, app.status())
                name = unquote(self.path.split("?")[0]).lstrip("/") or "index.html"
                if name == "Desk" or name.startswith("Desk/"):
                    desk_name = name[5:] or "index.html"
                    root = paths.desk_home_dir().resolve()
                    f = (root / desk_name).resolve()
                    if root not in f.parents or not f.is_file():
                        return self._send(404, {"error": "not found"})
                    ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
                    return self._send(200, f.read_bytes(), ctype)
                roots = (paths.ui_dir().resolve(), paths.desk_dir().resolve())
                f = next(((root / name).resolve() for root in roots
                          if (root / name).resolve().is_relative_to(root)
                          and (root / name).resolve().is_file()), None)
                if not f:
                    return self._send(404, {"error": "not found"})
                ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
                return self._send(200, f.read_bytes(), ctype)

            def do_POST(self):
                if not self._authed():
                    return self._send(401, {"error": "unauthorised"})
                n = int(self.headers.get("Content-Length") or 0)
                try:
                    body = json.loads(self.rfile.read(n) or b"{}")
                except ValueError:
                    body = {}
                name = self.path.split("?")[0].removeprefix("/api/")
                try:
                    return self._send(200, app.action(name, body))
                except Exception as e:
                    log.exception("action %s failed", name)
                    return self._send(500, {"error": str(e)})

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        threading.Thread(target=self.server.serve_forever, name="winston-ui-api", daemon=True).start()
        return self.server.server_address[1]


CHECK_NAMES = {
    "wifi_link": "Wi-Fi connection", "gateway": "Router", "dns": "Name lookup (DNS)",
    "service_reachability": "Whether the website or service answers", "service_status": "Windows service",
    "process_status": "Whether the app is running", "resource_pressure": "PC memory and processor",
    "recent_errors": "Recent Windows errors", "bandwidth": "Internet speed",
    "screen_observe": "One screenshot of the app", "screen_watch": "A short screen watch",
    "screen_describe_latest": "The area you selected on screen",
}


def _troubleshooting_view(store, limit=5):
    """Each recent troubleshooting session as Craige should see it: the open question and a plain record."""
    def found(item):
        if item.get("unavailable"):
            name = CHECK_NAMES.get(item["unavailable"], str(item["unavailable"]).replace("_", " ").capitalize())
            return f"{name} wasn't available: {item.get('reason', '')}".strip()
        if item.get("visible_text"):
            return "On screen: " + item["visible_text"][:300]
        return "; ".join(f"{k.replace('_', ' ')} {v}" for k, v in item.items() if not isinstance(v, (dict, list)))

    def told(item):
        # Every answer is recorded once as "reply"; "visible" and "exact_error" repeat it for the checks.
        if item.get("action") == "cancel":
            return "You stopped the session"
        return f"You said: {item['reply']}" if item.get("reply") else ""

    sessions = []
    for job_id, session in store.recent_troubleshooting(limit):
        job = store.get(job_id) or {}
        waiting = job.get("status") == "needs_input"
        sessions.append({
            "id": job_id,
            "status": job.get("status") or session.get("status"),
            "waiting": waiting,
            "question": (job.get("message") or session.get("question")) if waiting else None,
            "symptom": session.get("symptom"),
            "goal": session.get("goal"),
            "app": session.get("app"),
            "outcome": session.get("outcome"),
            "told": [t for t in map(told, session.get("reported") or []) if t][-12:],
            "checked": [CHECK_NAMES.get(c["check"], str(c["check"]).replace("_", " "))
                        for c in session.get("checks_attempted") or [] if c.get("check")][-12:],
            "found": [f for f in map(found, session.get("observed") or []) if f][-12:],
            "updated": session.get("updated"),
        })
    sessions.sort(key=lambda t: not t["waiting"])     # a question waiting for him comes first; otherwise newest first
    return sessions


def _job_view(j):
    r = j["result"] or {}
    return {"id": j["id"], "kind": j["kind"], "status": j["status"], "step": j["step"], "message": j["message"],
            "deliveries": j["deliveries"], "reported": bool(j["reported"]), "updated": j["updated"],
            "result": {k: r.get(k) for k in ("draft_file", "combined_pdf", "recipient", "sending_mailbox", "owner",
                                             "sources_in_order", "documents_considered", "attachment", "subject",
                                             "reused_existing_output", "outlook_draft", "summary", "headline")} if r else None}
