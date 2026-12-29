"""The background worker: owns the Pi connection, polls for typed jobs, runs them.

Runs for as long as the app runs (window open or not). One job at a time.
"""
from __future__ import annotations

import collections
import datetime as dt
import logging
import os
import random
import threading
import time
import uuid
from pathlib import Path

from . import helper, itshim, notebook, preferences, quiet, report, screenoverlay, touch, winutil
from .jobs import allow, azores, documents, files, lookuppage, microsoft, pccheck, preference, printing, reading, sendmail, signing, troubleshoot, web, writemail
from .store import TERMINAL, Store
from .transport import (AuthFailed, DemoTransport, IdentityChanged, NotEnrolled, SimulatedPi, SshTransport,
                        TransientError, TransportError)

log = logging.getLogger("winston")

BACKOFF_BASE = float(os.environ.get("WINSTON_BACKOFF_BASE", "2"))
BACKOFF_CAP = float(os.environ.get("WINSTON_BACKOFF_CAP", "60"))
DEMO_STEP_DELAY = float(os.environ.get("WINSTON_DEMO_STEP_DELAY", "1.5"))

JOB_KINDS = {azores.KIND: azores.run, documents.SEARCH_KIND: documents.run_search,
             documents.RETRIEVE_KIND: documents.run_retrieve, files.SEARCH_KIND: files.run_search,
             files.STATUS_KIND: files.run_status, files.OPEN_KIND: files.run_open,
             files.EDIT_KIND: files.run_edit_copy, files.NOTE_KIND: files.run_summary_note,
             files.OCR_KIND: files.run_ocr, files.OBSERVE_KIND: files.run_observe,
             files.WATCH_KIND: files.run_watch, files.DESCRIBE_KIND: files.run_describe_latest,
             files.POINT_KIND: files.run_point,
             troubleshoot.KIND: troubleshoot.run, microsoft.KIND: microsoft.run,
             sendmail.KIND: sendmail.run, web.KIND: web.run, preference.KIND: preference.run,
             writemail.KIND: writemail.run, reading.MAIL_KIND: reading.run_mail, reading.CALENDAR_KIND: reading.run_calendar,
             pccheck.KIND: pccheck.run, printing.KIND: printing.run, allow.KIND: allow.run, lookuppage.KIND: lookuppage.run, signing.KIND: signing.run}
JOB_APPROVALS = {files.OPEN_KIND: "ask", files.EDIT_KIND: "ask", files.OCR_KIND: "ask",
                 files.OBSERVE_KIND: "ask", files.WATCH_KIND: "ask",
                 files.POINT_KIND: "ask", files.DESCRIBE_KIND: "ask", troubleshoot.KIND: "ask", sendmail.KIND: "ask",
                 web.KIND: "ask", allow.KIND: "ask"}

# What the activity card says when a task starts. Plain words, the way Winston would say it.
TASK_TITLES = {
    documents.SEARCH_KIND: "Searching your documents",
    files.SEARCH_KIND: "Searching the file index",
    documents.RETRIEVE_KIND: "Checking a document",
    files.OPEN_KIND: "Opening a file",
    files.EDIT_KIND: "Editing a copy of a file",
    files.NOTE_KIND: "Writing a summary note",
    files.OCR_KIND: "Reading a scanned document",
    files.OBSERVE_KIND: "Looking at your screen",
    files.WATCH_KIND: "Watching your screen",
    files.DESCRIBE_KIND: "Looking at what you selected",
    files.POINT_KIND: "Finding the right spot",
    files.STATUS_KIND: "Checking the file index",
    troubleshoot.KIND: "Troubleshooting",
    azores.KIND: "Preparing the Azores draft",
    microsoft.KIND: "Checking your mailbox",
    sendmail.KIND: "Sending the email",
    web.KIND: "Working on a website",
    preference.KIND: "Changing how I do things",
    writemail.KIND: "Writing your email",
    reading.MAIL_KIND: "Reading your email",
    reading.CALENDAR_KIND: "Looking at your calendar",
    pccheck.KIND: "Checking your PC",
    printing.KIND: "Printing",
    signing.KIND: "Getting a document ready to sign",
    allow.KIND: "Passing on your OK",
    lookuppage.KIND: "Opening Lookup",
}
STOP_CHECK_SECONDS = 3.0   # how often a long step asks the Pi whether his head was tapped


class JobCancelled(azores.JobError):
    """He asked Winston to stop: Esc twice at the desk, or a tap on Winston's head."""
    status = "cancelled"


STATE_LABELS = {
    "starting": "Starting…",
    "not_setup": "Not set up — open Settings",
    "connecting": "Connecting…",
    "connected": "Connected",
    "reconnecting": "Connection lost — retrying",
    "paused": "Paused",
    "identity_changed": "Device identity changed — setup required",
    "auth_failed": "Pi refused this device — setup required",
    "stopping": "Stopping…",
}


def backoff_delay(attempt: int) -> float:
    """Capped exponential backoff with ±20% jitter. attempt starts at 1."""
    d = min(BACKOFF_CAP, BACKOFF_BASE * (2 ** (attempt - 1)))
    return round(d * random.uniform(0.8, 1.2), 1) if d < BACKOFF_CAP else round(BACKOFF_CAP * random.uniform(0.8, 1.0), 1)


class Interrupted(Exception):
    pass


class Worker:
    def __init__(self, cfg):
        self.cfg = cfg
        self.store = Store()
        self.sim = SimulatedPi()
        self.wake = threading.Event()
        self._stop = False
        self._lock = threading.RLock()
        self.events = collections.deque(maxlen=200)
        report.WORKER = self
        self.state = {"code": "starting", "label": STATE_LABELS["starting"], "detail": "", "attempt": 0,
                      "next_retry_at": None, "simulated": cfg.get("mode") == "demo", "since": time.time()}
        self.current = None   # {"id", "steps": [...], "step"}
        self.transport = None
        self.link_lost_during_job = False
        self.thread = threading.Thread(target=self._run, name="winston-worker", daemon=True)
        self._touch_practice_until = 0.0
        self._camera_retry_after = 0.0
        self._voice_retry_after = 0.0
        self._voiceid = {"available": False, "learned": False}
        self._camera = {"reached": False, "why": ""}          # what the desk unit says about its camera, for Welcome's face step
        self._looking = threading.Lock()                      # one look by the camera at a time
        self.signin = None                                    # signin.py, set by the app
        self.passed = {}                                      # approval -> the note to show, for what went ahead on his sign-in
        self._shared, self._share_retry_after = None, 0.0
        self._voice_status = {
            "say": False, "preview": False, "catalog": [],
            "reason": "The Pi voice service is not connected; captions remain available.",
        }

    # ------------------------------------------------------------ public api
    def start(self):
        self.event("Worker started as %s" % os.environ.get("USERNAME", "current user"))
        self.thread.start()

    def stop(self):
        self._stop = True
        self._set_state("stopping")
        self.wake.set()
        self.thread.join(timeout=8)
        if self.transport:
            self.transport.close()
        self.event("Worker stopped")

    def pause(self):
        self.cfg.set("paused", True)
        self.event("Paused by user")
        self.wake.set()

    def resume(self):
        self.cfg.set("paused", False)
        self.event("Resumed by user")
        self.wake.set()

    def retry_now(self):
        self.wake.set()

    def approve_pending(self, approval_id: str):
        transport = self.transport
        if transport is None or self.state.get("code") != "connected":
            raise RuntimeError("The Pi is disconnected. The exact approval remains pending.")
        reply = transport.request(
            {"op": "approval_confirm", "id": approval_id}, timeout=15
        )
        if not reply.get("ok"):
            raise RuntimeError(reply.get("error") or "The Pi did not confirm the approval")
        return reply

    def decline_pending(self, approval_id: str):
        transport = self.transport
        if transport is None or self.state.get("code") != "connected":
            raise RuntimeError("The Pi is disconnected; the decline remains pending.")
        reply = transport.request(
            {"op": "approval_decide", "id": approval_id, "decision": "declined"},
            timeout=15,
        )
        if not reply.get("ok"):
            raise RuntimeError(reply.get("error") or "The Pi did not confirm the decline")
        return reply

    def troubleshoot_reply(self, job_id: str, reply: str | None = None, action: str | None = None):
        """Send Craige's answer to a troubleshooting question, typed in Winston's window, through the Pi.

        The Pi keeps the answer with the job and hands the job back, so the session resumes exactly as if
        the answer had come from any other channel.
        """
        transport = self.transport
        if transport is None or self.state.get("code") != "connected":
            raise RuntimeError("Winston's Pi is offline. Your answer is still in the box.")
        job = self.store.get(job_id)
        if not job or job["kind"] != troubleshoot.KIND or job["status"] != "needs_input":
            raise RuntimeError("Winston isn't waiting for an answer on that problem any more.")
        # Restate the question first: if the link dropped while it was asked, the Pi may not know yet.
        transport.request({"op": "progress", "id": job_id, "status": "needs_input",
                           "text": job["message"] or ""}, timeout=10)
        request = {"op": "troubleshoot_reply", "id": job_id, "reply_id": str(uuid.uuid4())}
        request.update({"reply": reply} if action is None else {"action": action})
        answer = transport.request(request, timeout=15)
        if not answer.get("ok"):
            raise RuntimeError(answer.get("error") or "The Pi did not accept the answer")
        self.event(f"Troubleshooting {job_id}: " + ("stopped by you" if action == "cancel" else "your answer was sent"))
        self.wake.set()
        return answer

    def email_request(self, **fields):
        """An email he asked for at this PC, or "send it" about the last draft (job_id). The Pi queues it like any other request."""
        if self.cfg.get("mode") == "demo":
            if "job_id" in fields:
                raise RuntimeError("This is practice, so nothing goes out.")
            self.sim.submit(str(uuid.uuid4()), writemail.KIND, fields)
            self.wake.set()
            return {"ok": True}
        transport = self.transport
        if transport is None or self.state.get("code") != "connected":
            raise RuntimeError("My desk unit isn't connected, so I can't do emails just now.")
        try:
            return transport.request({"op": "email", "id": str(uuid.uuid4()), **fields}, timeout=15)
        except TransportError as exc:
            if "unsupported operation" in str(exc):
                raise RuntimeError("My desk unit needs its update before I can do emails from here. Please tell Nate.") from None
            raise RuntimeError(str(exc)) from None

    def desk_talk(self, do) -> str:
        """Ask the desk unit's own microphones to open or close: "open", "closed", or "" when it can't listen there."""
        transport = self.transport
        if transport is None or transport.simulated or self.state.get("code") != "connected":
            return ""
        try:
            reply = transport.request({"op": "talk", "do": do}, timeout=8)
        except TransportError:                       # not reachable, or an older desk unit
            return ""
        return str(reply.get("state") or "") if reply.get("ok") and reply.get("available") else ""

    def desk_type(self, text) -> bool:
        """A typed line this PC has no short command for, handed to the conversation on the desk unit. False when it can't be."""
        transport = self.transport
        if transport is None or transport.simulated or self.state.get("code") != "connected" or not 0 < len(text.strip()) <= 600:
            return False
        try:
            reply = transport.request({"op": "talk", "do": "type", "text": text.strip()}, timeout=8)
        except TransportError:
            return False
        return bool(reply.get("ok") and reply.get("available"))

    def desk_hear(self, seconds=11, pause=time.sleep) -> str:
        """The listening test: the desk unit hears for ten seconds and says whether a voice reached it. "clear", "unclear",
        "nothing", "old" for a desk unit from before the test, or "" when it can't be asked. The words never come here."""
        transport = self.transport
        if transport is None or transport.simulated or self.state.get("code") != "connected":
            return ""
        try:
            began = transport.request({"op": "talk", "do": "hear"}, timeout=8)
            if not began.get("ok"):
                return "old"
            if not began.get("available") or "now" not in began:
                return "" if "now" in began else "old"
            for _ in range(int(seconds)):
                pause(1)
                heard = transport.request({"op": "talk", "do": "status"}, timeout=8).get("heard") or {}
                if float(heard.get("at") or 0) >= float(began["now"]) - 0.5:
                    return "clear" if heard.get("clear") else "unclear"
        except (TransportError, TypeError, ValueError):
            return ""
        return "nothing"

    def desk_tell(self, do, **more) -> dict:
        """Have the desk unit say something line by line ("tell"), stop it ("hush"), or say where it is ("status").
        {} when it can't: not connected, an older one, not listening, or he wants quiet. Quiet evenings are for what he
        didn't ask for, so they don't stop this; a call, "be quiet" and the mute switch do."""
        transport, why = self.transport, quiet.reason(self.cfg)
        if transport is None or transport.simulated or self.state.get("code") != "connected" or (do == "tell" and why not in ("", "evening")):
            return {}
        if do == "tell":
            more["anyway"] = why == "evening"
        try:
            reply = transport.request({"op": "talk", "do": do, **more}, timeout=8)
        except TransportError:
            return {}
        return reply if reply.get("ok") and reply.get("available") else {}

    def voice_status(self):
        with self._lock:
            if self.state.get("code") != "connected" or self.transport is None:
                return {"say": False, "preview": False, "catalog": [],
                        "reason": "The Pi voice service is not connected; captions remain available."}
            return dict(self._voice_status)

    def voice_request(self, operation, voice_id=None):
        if operation not in ("prepare", "preview", "stop"):
            raise ValueError("Unsupported voice operation")
        transport = self.transport
        if transport is None or self.state.get("code") != "connected" or transport.simulated:
            raise RuntimeError("The Pi voice service is not connected")
        request = {"op": "voice_" + operation}
        if operation != "stop":
            if not isinstance(voice_id, str) or not voice_id or len(voice_id) > 160:
                raise ValueError("A verified voice ID is required")
            request["voice"] = voice_id
        reply = transport.request(request, timeout=70 if operation == "preview" else 10)
        if not reply.get("ok"):
            raise RuntimeError(reply.get("error") or "The Pi voice service rejected the request")
        return reply

    def voices(self, do, **fields):
        """Voices made for him on the desk unit: samples of one he described, or keeping the one he picked. The key stays on the Pi."""
        if do not in ("describe", "choose"):
            raise ValueError("Unsupported voice operation")
        transport = self.transport
        if transport is None or self.state.get("code") != "connected" or transport.simulated:
            raise RuntimeError("My voice isn't connected, so I can't make one just now")
        reply = transport.request({"op": "voices", "do": do, **fields}, timeout=120 if do == "describe" else 70)
        if not reply.get("ok"):
            raise RuntimeError(str(reply.get("error") or "That didn't work")[:240])
        if isinstance(reply.get("voices"), list):                       # the voice he kept is in the list at once
            with self._lock:
                self._voice_status = {**self._voice_status, "catalog": [{**v, "playable": True} for v in reply["voices"] if isinstance(v, dict)]}
        return reply

    def camera_status(self, ask=False):
        """Whether Welcome can use the camera on the desk unit, and the plain reason when it can't. `ask` asks the desk unit now."""
        transport = self.transport
        if transport is None or self.state.get("code") != "connected" or transport.simulated:
            return {"preview": False, "enroll": False, "verify": False, "reached": False, "pi_ready": False, "why": "I can’t reach my camera just now."}
        if ask:
            self._ask_camera(transport)
        return {"preview": False, "enroll": False, "verify": False, "pi_ready": False, **self._camera}

    def _ask_camera(self, transport):
        try:
            reply = transport.request({"op": "camera_status"}, timeout=10)
        except TransientError:
            raise
        except TransportError as exc:
            old = "unsupported operation" in str(exc)        # a desk unit from before this question existed
            self._camera = {"reached": old, "pi_ready": False,
                            "why": "My desk unit needs its update before I can use my camera here." if old else "I can’t reach my camera just now."}
            return
        self._camera = {"reached": True, "pi_ready": reply.get("pi_ready") is True, "why": str(reply.get("why") or "")[:200],
                        "preview": reply.get("preview") is True and reply.get("preview_transport") in ("pi_screen", "private_link"),
                        "preview_transport": reply.get("preview_transport") if reply.get("preview") is True else None,
                        "enroll": reply.get("enroll") is True, "verify": reply.get("verify") is True,
                        "one_look": reply.get("one_look") is True, "learned": reply.get("learned") is True}

    def face_ready(self) -> str:
        """Why one look by the desk camera can't say whether it's him: "off", "away", "old", "no camera", "not learned", or nothing."""
        if not self.cfg.get("camera_checks_enabled", False):
            return "off"
        transport = self.transport
        if transport is None or transport.simulated or self.state.get("code") != "connected" or not self._camera.get("reached"):
            return "away"
        if not self._camera.get("pi_ready"):
            return "no camera"
        if not self._camera.get("one_look"):
            return "old"
        return "" if self._camera.get("learned") else "not learned"

    def face_check(self) -> str:
        """One fresh look, for the one thing that needs to know now. "match" only when it is clearly him; anything else says why not.
        The mark goes there and back, so an answer to another question can never count for this one. No picture comes here."""
        if why := self.face_ready():
            return why
        if not self._looking.acquire(blocking=False):
            return "busy"
        try:
            mark = uuid.uuid4().hex
            reply = self.transport.request({"op": "face_verify", "for": mark}, timeout=40)
            if reply.get("for") != mark:
                return "old"
            return str(reply.get("status") or "inconclusive")
        except (TransportError, AttributeError):
            return "away"
        finally:
            self._looking.release()

    def camera(self, op, timeout=15, **fields):
        """One camera request to the desk unit, for Welcome's face step. Raises in plain words when it can't be asked."""
        transport = self.transport
        if transport is None or self.state.get("code") != "connected" or transport.simulated:
            raise RuntimeError("I can’t reach my camera just now.")
        try:
            return transport.request({"op": op, **fields}, timeout=timeout)
        except TransportError as exc:
            raise RuntimeError("My desk unit needs its update before I can use my camera here." if "unsupported operation" in str(exc)
                               else str(exc)[:200] or "I can’t reach my camera just now.") from None

    def refresh_voices(self):
        """He pressed "Try again" where the voices are chosen: ask the desk unit for them now. Never raises; the page shows what came back."""
        transport = self.transport
        if transport is not None and self.state.get("code") == "connected" and not transport.simulated:
            try:
                self._ask_voices(transport)
            except Exception as exc:                 # the line dropped while asking: he is told the voices can't be reached
                with self._lock:
                    self._voice_status = {"say": False, "preview": False, "catalog": [], "reason": str(exc)[:200] or "The Pi voice service is unavailable"}
        return self.voice_status()

    def _sync_voice(self, transport):
        if transport.simulated or time.monotonic() < self._voice_retry_after:
            return
        self._voice_retry_after = time.monotonic() + 30
        self._ask_voices(transport)
        self._ask_camera(transport)
        self.refresh_voiceid(transport)

    def _ask_voices(self, transport):
        try:
            reply = transport.request({"op": "voice_status"}, timeout=15)
        except TransientError:
            raise
        except TransportError as exc:
            reply = {"ok": False, "error": str(exc)}
        if (reply.get("ok") is True and isinstance(reply.get("catalog"), list)
                and type(reply.get("preview")) is bool):
            status = {"say": False, "preview": reply["preview"], "catalog": reply["catalog"],
                      "reason": reply.get("reason")}
        else:
            status = {"say": False, "preview": False, "catalog": [],
                      "reason": reply.get("error") or "The Pi voice service is unavailable"}
        with self._lock:
            self._voice_status = status

    def refresh_voiceid(self, transport=None):
        """Whether the desk unit can learn his voice, and whether it knows it already."""
        transport = transport or self.transport
        try:
            reply = transport.request({"op": "voiceid", "do": "status"}, timeout=15) if transport else {}
        except TransientError:
            raise
        except TransportError:
            reply = {}                                # an older desk unit
        self._voiceid = {"available": reply.get("available") is True, "learned": reply.get("learned") is True}

    def voiceid_status(self):
        return dict(self._voiceid) if self.state.get("code") == "connected" else {"available": False, "learned": self._voiceid["learned"]}

    def cancel_current(self, how: str) -> bool:
        """Ask the running job to stop at its next step. False when no job is running."""
        with self._lock:
            current = self.current
            if current is None:
                return False
            if current.get("finished"):
                return False                      # the card already says done, stopped or problem
            if current.get("cancel"):
                return True
            current["cancel"] = how
        self.event(f"Stopping job {current['id']}: "
                   + {"esc": "you pressed Esc twice", "command": "you told Winston to stop",
                      "whatsapp": "you said cancel on WhatsApp"}.get(how, "you tapped Winston's head"))
        screenoverlay.activity("working", "Stopping as soon as this step ends.", note=True)
        return True

    def muted(self) -> bool:
        """True while he should show his words instead of speaking them, whatever the reason (quiet.py)."""
        return bool(quiet.reason(self.cfg))

    def share_preferences(self):
        """Tell the desk unit what changed, aside, so nothing here waits for the network."""
        self._share_retry_after = 0.0
        transport = getattr(self, "transport", None)
        if transport is None or transport.simulated or self.state.get("code") != "connected":
            return                                   # the next connection does it

        def run():
            try:
                self._sync_preferences(transport)
            except TransportError:
                pass                                 # the poll loop tries again

        threading.Thread(target=run, name="winston-share-preferences", daemon=True).start()

    def _sync_preferences(self, transport):
        """His name, manner, voice, quiet and resting time, for what the desk unit says and when."""
        if transport.simulated or time.monotonic() < self._share_retry_after:
            return
        wanted = preferences.for_pi(self)
        if wanted == self._shared:
            return
        try:
            reply = transport.request({"op": "preferences_sync", "preferences": wanted}, timeout=10)
        except TransientError:
            raise
        except TransportError as exc:
            reply = {"ok": False, "error": str(exc)}
        if reply.get("ok"):
            self._shared = wanted
        else:                                        # an older desk unit doesn't know this yet
            self._share_retry_after = time.monotonic() + 60

    def _typical_steps(self, kind: str) -> int:
        """How many steps this kind of task took last time, for the progress bar."""
        try:
            return int((self.cfg.get("typical_steps") or {}).get(kind, 0))
        except (AttributeError, TypeError, ValueError):
            return 0

    def _remember_steps(self, kind: str, count: int):
        if count <= 0:
            return
        try:
            typical = dict(self.cfg.get("typical_steps") or {})
            if typical.get(kind) != count:
                typical[kind] = count
                self.cfg.set("typical_steps", typical)
        except (AttributeError, OSError, TypeError):
            pass

    def stop_speaking(self, how: str):
        """Ask the Pi to stop talking. Runs aside, so the desk never waits on the network."""
        def run():
            try:
                self.voice_request("stop")
            except (RuntimeError, ValueError, TransportError) as exc:
                self.event(f"Winston could not be stopped mid-sentence: {exc}", "warn")

        threading.Thread(target=run, name="winston-stop-speaking", daemon=True).start()
        self.event({"call": "A call started, so Winston stopped speaking", "evening": "It's evening, so Winston stopped speaking"}.get(
            how, "You asked Winston to stop speaking" + (" (Esc twice)" if how == "esc" else "")))
        screenoverlay.speech("I'll be quiet.", over="stopped")

    def set_touch_practice(self, enabled: bool):
        self._touch_practice_until = time.time() + 300 if enabled else 0.0
        self.event("Touch practice " + ("started" if enabled else "stopped"))

    def touch_practice_active(self):
        return time.time() < self._touch_practice_until

    def event(self, text, level="info"):
        entry = {"t": time.time(), "text": text, "level": level}
        self.events.append(entry)
        getattr(log, "warning" if level == "warn" else "info")(text)
        if level != "info":                       # what went wrong, for Nate's report: a kind and a reason, nothing of his
            report.add(level, text)

    def status(self):
        with self._lock:
            st = dict(self.state)
        if st["next_retry_at"]:
            st["retry_in"] = max(0, round(st["next_retry_at"] - time.time()))
        st["mode"] = self.cfg.get("mode")
        st["paused"] = self.cfg.get("paused")
        st["current"] = dict(self.current) if self.current else None
        if st["current"]:
            st["current"]["elapsed_seconds"] = round(time.time() - st["current"].get("started", time.time()))
        return st

    # --------------------------------------------------------------- state
    def _set_state(self, code, detail="", attempt=0, next_retry_at=None):
        with self._lock:
            changed = code != self.state["code"]
            self.state.update(code=code, label=STATE_LABELS[code], detail=detail, attempt=attempt,
                              next_retry_at=next_retry_at, simulated=self.cfg.get("mode") == "demo")
            if changed:
                self.state["since"] = time.time()
        if changed:
            prefix = "[SIMULATED] " if self.cfg.get("mode") == "demo" else ""
            self.event(f"{prefix}Connection state: {STATE_LABELS[code]}" + (f" ({detail})" if detail else ""),
                       "warn" if code in ("reconnecting", "identity_changed", "auth_failed") else "info")

    def _sleep(self, seconds):
        """Interruptible wait. Returns early on wake (pause, resume, retry, setup change)."""
        self.wake.clear()
        self.wake.wait(seconds)

    def _make_transport(self):
        if self.cfg.get("mode") == "demo":
            return DemoTransport(self.sim)
        pi = self.cfg.get("pi")
        if not pi.get("enrolled"):
            return None
        return SshTransport(pi["host"], pi["port"], pi["user"], self.cfg.get("device_id"))

    # ---------------------------------------------------------------- loop
    def _run(self):
        attempt = 0
        while not self._stop:
            if self.cfg.get("paused"):
                self._close_transport()
                self._set_state("paused")
                self._sleep(3600)
                continue
            if self._identity_blocked():
                self._close_transport()
                self._set_state("identity_changed", "Run Setup to re-enroll this device")
                self._sleep(3600)
                continue
            transport = self._make_transport()
            if transport is None:
                self._set_state("not_setup")
                self._sleep(3600)
                continue
            self.transport = transport
            mode = self.cfg.get("mode")
            try:
                self._set_state("connecting", transport.label, attempt)
                transport.connect()
                attempt = 0
                self._set_state("connected", transport.label)
                self._session(transport, mode)
            except IdentityChanged as e:
                self._mark_identity_changed(str(e))
            except (AuthFailed, NotEnrolled) as e:
                self._close_transport()
                self._set_state("auth_failed", str(e))
                self._sleep(3600)
            except TransientError as e:
                self._close_transport()
                attempt += 1
                delay = backoff_delay(attempt)
                self._set_state("reconnecting", f"{e}; attempt {attempt}, next try in {delay:.0f}s",
                                attempt, time.time() + delay)
                self._sleep(delay)
            except Interrupted:
                pass
            except TransportError as e:
                self._close_transport()
                attempt += 1
                delay = backoff_delay(attempt)
                self._set_state("reconnecting", f"Pi error: {e}", attempt, time.time() + delay)
                self._sleep(delay)
            except Exception as e:  # never let the worker die silently
                log.exception("worker loop error")
                self.event(f"Unexpected worker error: {e}", "warn")
                self._close_transport()
                self._sleep(5)
        self._close_transport()

    def _identity_blocked(self):
        if self.cfg.get("mode") == "demo":
            return self.sim.identity_changed
        return self.cfg.get("pi").get("identity_changed")

    def _mark_identity_changed(self, why):
        self._close_transport()
        if self.cfg.get("mode") != "demo":
            self.cfg.update_pi(identity_changed=True)
        self.event(f"Stopped connecting: {why}", "warn")
        self._set_state("identity_changed", "Run Setup to re-enroll this device")

    def _close_transport(self):
        if self.transport:
            self.transport.close()
            self.transport = None
        self._voice_retry_after = 0.0
        self._shared = None
        with self._lock:
            self._voice_status = {
                "say": False, "preview": False, "catalog": [],
                "reason": "The Pi voice service is not connected; captions remain available.",
            }

    def _session(self, transport, mode):
        source = mode
        while not self._stop:
            if self.cfg.get("paused") or self.cfg.get("mode") != mode:
                self._close_transport()
                return
            # 1) report results that could not be delivered earlier
            for job in self.store.unreported(source):
                self._report(transport, job)
            # 2) resume local unfinished work (e.g. after restart or folder reselected)
            for job in self.store.unfinished(source):
                if job["status"] == "waiting_folder" and not self._root_available(job["params"].get("root_id")):
                    continue
                if job["status"] == "needs_input":
                    continue
                self._execute(transport, job)
            self._sync_camera(transport)
            self._reconcile_approvals(transport)
            self._sync_voice(transport)
            self._sync_preferences(transport)
            # 3) ask the Pi for new work
            reply = transport.request({"op": "poll", "wait": 20}, timeout=40)
            for approval in reply.get("approvals") or []:
                self._on_approval_request(approval)
            for event in reply.get("events") or []:
                self._on_event(transport, event)
            j = reply.get("job")
            if j:
                self._on_delivery(transport, j, source)

    def _on_approval_request(self, item):
        item["device"] = self.cfg.get("device_id")
        created = self.store.receive_approval_request(item)
        if created:
            self.event(
                f"Approval needed locally: {item['tool']} for request {item['request_id']}"
            )
            if self.signin is None or not self.signin.take(item):
                self.ask_ok(item)

    def ask_ok(self, item, spent=0.0):
        """Put the question to him. `spent` is how much of its time has gone already."""
        if not any(row["id"] == item["id"] and row["status"] == "pending" for row in self.store.approval_requests(100)):
            return                                            # answered meanwhile
        from .asks import QUICK, approval_view
        title = approval_view({**item, "status": "pending", "created": time.time()}, time.time())["title"]
        self._needs_him(item["id"], title, "I need your OK", max(5, (60 if item["tool"] in QUICK else 600) - spent))

    def _needs_him(self, key: str, title: str, label: str, seconds: float):
        """Tell him something waits for his answer. While he presents, Windows holds the message for later."""
        if winutil.presenting() or not screenoverlay.ask(key, title, label, seconds):
            try:
                self.store.enqueue_desktop_request(f"needs-him:{key}:{int(time.time())}", "desktop_notification",
                                                   {"title": label, "message": title, "needs_him": True})
            except Exception as exc:
                self.event(f"Could not show that something needs an answer: {exc}", "warn")

    def _reconcile_approvals(self, transport):
        for item in self.store.approval_requests_by_status(
            "unresolved", "unresolved_decline", "confirming"
        ):
            try:
                if item["status"] in ("unresolved", "confirming"):
                    reply = transport.request(
                        {"op": "approval_status", "id": item["id"]}, timeout=10
                    )
                else:
                    reply = transport.request(
                        {
                            "op": "approval_decide", "id": item["id"],
                            "decision": "declined",
                        },
                        timeout=10,
                    )
            except TransportError:
                return
            state = reply.get("state")
            if item["status"] == "confirming" and state in ("pending", "offered"):
                self.store.finish_approval_request(item["id"], "unresolved")
            elif state in ("approved", "declined", "withdrawn", "expired"):
                self.store.finish_approval_request(
                    item["id"], "released" if state == "approved" else state
                )

    def _sync_camera(self, transport):
        status = self.cfg.get("camera_pi_status", "off")
        if status not in ("pending_enable", "pending_disable", "pending_delete"):
            return
        desired = {
            "enabled": bool(self.cfg.get("camera_checks_enabled", False)),
            "delete_profile": status == "pending_delete",
            "revision": int(self.cfg.get("camera_choice_revision", 0)),
        }
        if time.monotonic() < self._camera_retry_after:
            return
        try:
            reply = transport.request({"op": "camera_sync", **desired}, timeout=15)
        except TransportError as exc:
            if str(exc) != "unsupported operation":
                raise
            # Keep the consent change pending until a capable gate acknowledges it.
            self._camera_retry_after = time.monotonic() + 60
            return
        if int(reply.get("revision") or 0) != desired["revision"]:
            return
        if not reply.get("ok") or not reply.get("applied"):
            return
        if int(self.cfg.get("camera_choice_revision", 0)) != desired["revision"]:
            return
        self.cfg.set(
            "camera_pi_status",
            "deleted" if desired["delete_profile"] else ("enabled" if desired["enabled"] else "off"),
        )

    def _on_event(self, transport, event):
        event_id = str(event.get("id", ""))
        kind = event.get("kind")
        if kind == "winston_said":
            # A line Winston says on the Pi: a subtitle while he speaks, or, when he is muted, a notice
            # in place of speaking it.
            payload = event.get("payload") or {}
            text = " ".join(str(payload.get("text") or "").split())[:600]
            if self.muted():
                if text and not quiet.hold_back(self.cfg):
                    screenoverlay.notice("", text)
                elif text:
                    self.event("Kept quiet: " + text[:120])
            elif payload.get("done"):
                screenoverlay.speech(text, over="done")
            elif text:
                screenoverlay.speech(text, first=bool(payload.get("first")))
            if event_id:
                transport.request({"op": "event_ack", "id": event_id}, timeout=10)
            return
        if kind == "winston_resting":
            # Nobody has needed him for the time he chose. One small note that goes by itself, and his window shows him at rest.
            self.resting = True
            reach = getattr(self, "reach", None)
            if reach is None:
                screenoverlay.notice("", "I'm having a rest. Touch my case when you need me.")
            else:                                             # only worth a card while he is there; never spoken, he is closing his microphones
                reach.tell("rest", "I'm having a rest. Touch my case when you need me.", speak=False, minor=True)
            self.event("Winston is resting")
            if event_id:
                transport.request({"op": "event_ack", "id": event_id}, timeout=10)
            return
        if kind == "update_answer":
            updates = getattr(self, "updates", None)          # his spoken answer to the one question an update asks
            if event_id:
                transport.request({"op": "event_ack", "id": event_id}, timeout=10)
            if updates is not None:
                updates.heard(event.get("payload") or {})
            return
        if getattr(self, "reach", None) is not None and kind in touch.EVENT_GESTURES | {"winston_wake": 1}:
            self.reach.seen()                                 # a tap on Winston's head: somebody is at the desk
        if kind == "winston_wake":
            self.resting = False
            payload = event.get("payload") or {}
            # His face decides only when he switched the face check on for this PC. Whatever the desk unit made of its
            # camera otherwise (none fitted, nothing set up yet, a choice left over from another PC) never blocks a tap.
            camera_requested = bool(self.cfg.get("camera_checks_enabled", False))
            # And when the desk unit says it isn't checking faces at taps at all ("disabled": that part isn't set up there),
            # a tap goes through: a face learned in Welcome must never be the reason his taps stop working.
            presence_ok = (not camera_requested or payload.get("status") == "disabled"
                           or (payload.get("wake_allowed") is True and payload.get("status") == "match"))
            if self.touch_practice_active():
                desktop_kind = "touch_practice"
            elif not presence_ok:
                # Opening the microphone may need his face; closing it never does. A tap that is refused says why on his screen.
                desktop_kind = ("touch_listen_off" if payload.get("wake_gesture") == "one"
                                and self.cfg.get("listening_available", False) else "touch_refused")
            else:
                desktop_kind = "touch_listen_wake"       # a touch while he rests only wakes him, whatever that tap is set to do
            request_id = f"pi-event:{event_id}"
            created = self.store.enqueue_desktop_request(request_id, desktop_kind, {
                "gesture": "wake",
                "kind": desktop_kind,
                "source_event": event_id,
                "presence": payload.get("status", "unknown"),
            })
            transport.request({"op": "event_ack", "id": event_id}, timeout=10)
            wake_outcome = (
                "recorded tutorial gesture" if desktop_kind == "touch_practice"
                else "woke Winston" if presence_ok
                else "closed the microphone" if desktop_kind == "touch_listen_off"
                else f"refused, face check said {str(payload.get('status', 'unknown'))[:30]}"
            )
            self.event(
                f"Wake event {event_id}: {wake_outcome}"
                + ("" if created else " (already resolved)")
            )
            return
        if kind == "touch_interrupt":
            request_id = f"pi-event:{event_id}"
            created = self.store.enqueue_desktop_request(request_id, "touch_interrupt", {
                "gesture": "interrupt", "source_event": event_id,
            })
            if event_id:
                transport.request({"op": "event_ack", "id": event_id}, timeout=10)
            self.event(
                "First contact asked Winston to stop speaking"
                + ("" if created else " (already resolved)")
            )
            return
        if not event_id or kind not in touch.EVENT_GESTURES:
            self.event(f"Rejected unsupported Pi event {event_id or '<missing>'}", "warn")
            if event_id:
                transport.request({"op": "event_ack", "id": event_id}, timeout=10)
            return
        if self.touch_practice_active():
            payload = touch.resolve(event, self.cfg.get("touch_shortcuts"))
            desktop_kind = "touch_practice"
        else:
            payload = touch.resolve(event, self.cfg.get("touch_shortcuts"))
            desktop_kind = payload["kind"]
        request_id = f"pi-event:{event_id}"
        created = self.store.enqueue_desktop_request(request_id, desktop_kind, payload)
        transport.request({"op": "event_ack", "id": event_id}, timeout=10)
        if created:
            self.event(f"Queued {desktop_kind} for {payload['gesture']} gesture {event_id}")
        else:
            stored = self.store.desktop_request(request_id)
            self.event(
                f"Pi event {event_id} already resolved to {stored['kind'] if stored else desktop_kind}; "
                "acknowledgment re-sent"
            )

    def _on_delivery(self, transport, j, source):
        job, is_new = self.store.receive(j["id"], j["kind"], j.get("params", {}), source)
        reply_id = j.get("params", {}).get("reply_id")
        if reply_id:
            transport.request({"op": "reply_ack", "id": j["id"], "reply_id": reply_id}, timeout=10)
        if not is_new:
            if job["status"] in TERMINAL:
                self.event(f"Job {j['id']} delivered again — already {job['status']}; re-sending stored result, "
                           "no new output created")
                self.store.update(job["id"], reported=0)
                self._report(transport, self.store.get(job["id"]))
                return
            self.event(f"Job {j['id']} delivered again — continuing the existing job")
        else:
            self.event(f"Received job {j['id']} ({j['kind']})")
        if j["kind"] not in JOB_KINDS:
            self.store.update(j["id"], status="rejected", message=f"Unknown job type '{j['kind']}' — not allowed")
            self.event(f"Rejected job {j['id']}: job type not registered on this PC", "warn")
            self._report(transport, self.store.get(j["id"]))
            return
        if permission_error := _permission_error(
            j, self.cfg.get("device_id"), self.store, itshim.trusted(self.cfg)
        ):
            self.store.update(j["id"], status="rejected", message=permission_error)
            self.event(f"Rejected job {j['id']}: {permission_error}", "warn")
            self._report(transport, self.store.get(j["id"]))
            return
        yes = (j.get("params") or {}).get("_permission") or {}
        if yes.get("phone"):                     # answered on his phone, so the question here is settled too
            self.store.finish_approval_request(yes["approval_id"], "released")
            screenoverlay.answered(yes["approval_id"])
            self.event(f"He said yes to {j['id']} on his phone")
        if off := preferences.switched_off(self.cfg, j["kind"]):
            self.store.update(j["id"], status="rejected", message=off)
            self.event(f"Job {j['id']} not started: {off}")
            screenoverlay.notice("", off)
            self._report(transport, self.store.get(j["id"]))
            return
        self._execute(transport, self.store.get(j["id"]))

    def _root_available(self, root_id):
        root = self.cfg.get("roots").get(root_id or "")
        return bool(root) and Path(root["path"]).is_dir()

    def _execute(self, transport, job):
        runner = JOB_KINDS[job["kind"]]
        self.current = {"id": job["id"], "kind": job["kind"], "steps": [], "step": None, "started": time.time()}
        self.link_lost_during_job = False
        ctx = JobContext(self, transport, job)
        carry = None
        self.store.update(job["id"], status="running", message="Running")
        from .day import doing, job_view
        screenoverlay.answered(job["id"])
        screenoverlay.activity("working", doing(job), fresh=True, task={"expected": self._typical_steps(job["kind"])})
        if note := self.passed.pop(((job["params"] or {}).get("_permission") or {}).get("approval_id"), ""):
            screenoverlay.notice("", note)                    # beside the work it is about
        try:
            result = runner(job["id"], job["params"], ctx)
            carry = result.pop("_carry", None)       # other people's words, for the desk unit to read to him once: never written down here
            reused = bool(result.get("reused_existing_output"))
            status = result.get("job_status", "completed")
            if "draft_file" in result:
                message = "Completed (existing output reused)" if reused else "Completed — draft prepared"
                detail = f"Draft: {result['draft_file']}"
            else:
                message = detail = result.get("headline", "Completed")
            self.store.update(job["id"], status=status, result=result, step=None, message=message)
            self.event(f"Job {job['id']} {status}. {detail}")
            current = self.current or {}
            self._remember_steps(job["kind"], len(current.get("steps", ())) + bool(current.get("step")))
            view = job_view(self.store.get(job["id"]))
            current["finished"] = True
            screenoverlay.activity("done", view["about"], task={"title": view["title"]})
        except JobCancelled as e:
            (self.current or {})["finished"] = True
            done = [*(self.current or {}).get("steps", ())]
            said = ("Done before that: " + "; ".join(done[-3:]).rstrip(".") + ". ") if done else ""
            self.store.update(job["id"], status=e.status, step=None, message=said + str(e))
            self.event(f"Job {job['id']} stopped at your request", "warn")
            ctx.progress(e.status, said + str(e))
            screenoverlay.activity("stopped", said + "Nothing more will happen with this.")
        except azores.JobError as e:
            (self.current or {})["finished"] = True
            self.store.update(job["id"], status=e.status, message=str(e))
            self.event(f"Job {job['id']}: {e}", "warn")
            ctx.progress(e.status, str(e))
            waiting = e.status in ("needs_input", "waiting_folder")
            if job["kind"] == troubleshoot.KIND and e.status == "needs_input":
                screenoverlay.close()       # his question gets the card that waits for an answer
                self._needs_him(job["id"], str(e), "I have a question", 1800)
            else:
                screenoverlay.activity("waiting" if waiting else "problem", str(e))
        except Interrupted:
            (self.current or {})["finished"] = True
            self.store.update(job["id"], status="running", message="Winston closed. This continues when he is back.")
            raise
        except Exception as e:
            (self.current or {})["finished"] = True
            message = f"{type(e).__name__}: {e}"
            self.store.update(job["id"], status="failed", message=message)
            self.event(f"Job {job['id']} failed unexpectedly: {message}", "warn")
            log.exception("job %s failed unexpectedly", job["id"])
            ctx.progress("failed", message)
            screenoverlay.activity("problem", "Something went wrong on my side. Nate can see what happened in Settings.")
        finally:
            steps = [*(self.current or {}).get("steps", ()), (self.current or {}).get("step")]
            self.current = None
        job = self.store.get(job["id"])
        if job["status"] in TERMINAL:
            self._write_down(job, steps)
            if self.link_lost_during_job:
                self.event("Connection was lost during the job; result kept locally and will be reported "
                           "after reconnecting")
                raise TransientError("connection lost during job")
            self._report(transport, job, carry)

    def _write_down(self, job, steps):
        """Keep it in the notebook. When it failed, Claude works out what he can do, without holding anything up."""
        try:
            notebook.record(job)
        except Exception as exc:       # the notebook must never get in the way of the work
            self.event(f"The notebook could not be written: {exc}", "warn")
            return
        if job["status"] == "failed" and job["source"] != "demo":
            threading.Thread(target=self._get_help, args=(job, [s for s in steps if s]), name="winston-helper", daemon=True).start()

    def _get_help(self, job, steps):
        try:
            asked = notebook.asked(job)
            advice = helper.next_step(self.cfg, asked, job["message"] or "", steps, notebook.told(job["kind"], asked))
            if not advice:
                return
            notebook.note_help(job["id"], advice)
            if screenoverlay.state().phase == "problem" and self.current is None:
                screenoverlay.activity("problem", advice)
            else:
                screenoverlay.notice("About " + asked[:60], advice)
            self.event(f"Claude suggested a next step for job {job['id']}")
        except Exception as exc:
            self.event(f"No help for job {job['id']}: {exc}", "warn")

    def _report(self, transport, job, carry=None):
        result = _summary(job["result"])
        if carry and isinstance(result, dict):
            result = result | carry
        reply = transport.request({"op": "result", "id": job["id"], "status": job["status"],
                                   "message": job["message"], "result": result})
        self.store.update(job["id"], reported=1)
        dup = " (Pi already had it — duplicate ignored)" if reply.get("duplicate") else ""
        self.event(f"Reported result of {job['id']} to {'simulated ' if transport.simulated else ''}Pi{dup}")


def _summary(result):
    if not result:
        return None
    if "summary" in result:  # document jobs provide their own compact summary
        return result["summary"]
    return {
        k: result.get(k)
        for k in (
            "draft_file", "recipient", "sending_mailbox", "attachment",
            "sources_in_order", "subject", "body", "approval_preview", "outlook_draft", "headline", "sent",
        )
    }


def _permission_error(delivery, device_id, approval_store=None, phones=None):
    """Check the current catalog rule again when the Windows worker receives work."""
    rule = JOB_APPROVALS.get(delivery.get("kind"))
    if not rule:
        return ""
    import hashlib
    import json

    params = dict(delivery.get("params") or {})
    permission = params.pop("_permission", None)
    if (not isinstance(permission, dict) or permission.get("rule") != rule
            or not permission.get("approved")
            or permission.get("source") != "trusted_local_operator"):
        return f"{delivery['kind']} requires explicit approval"
    if permission.get("version") != 1:
        return f"{delivery['kind']} approval version is not accepted by this worker"
    if not isinstance(permission.get("approval_id"), str) or not permission["approval_id"].startswith("approval-"):
        return "Approval is not linked to a pending trusted confirmation"
    if approval_store is not None:
        rows = {
            row["id"]: row for row in approval_store.approval_requests(limit=100)
        }
        record = rows.get(permission["approval_id"])
        if permission.get("phone") is not None:
            if why := itshim.phone_yes(permission, device_id, phones, time.time()):
                return why
            if record and (record["status"] == "declined" or record["scope_sha256"] != permission.get("scope_sha256")):
                return "Approval is not a current trusted local confirmation"
        elif (
            not record
            or record["status"] not in ("confirming", "approved", "released")
            or record["scope_sha256"] != permission.get("scope_sha256")
            or record["device"] != device_id
        ):
            return "Approval is not a current trusted local confirmation"
    now = time.time()
    issued_at = permission.get("issued_at")
    expires_at = permission.get("expires_at")
    if not isinstance(issued_at, (int, float)) or not isinstance(expires_at, (int, float)):
        return "Approval is missing its issue and expiry times"
    if issued_at > now + 5 or now >= expires_at or expires_at - issued_at > 605:
        return "Approval is stale, future-dated or expired"
    if delivery.get("kind") == troubleshoot.KIND:
        # A later reply resumes the same approved troubleshooting action.
        for key in ("reply", "reply_id", "action"):
            params.pop(key, None)
    scope = hashlib.sha256(json.dumps({
        "device": device_id, "tool": delivery.get("kind"), "inputs": params,
    }, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    if permission.get("scope_sha256") != scope:
        return "Approval does not match the exact execution request"
    return ""


class JobContext:
    def __init__(self, worker: Worker, transport, job):
        self.w, self.transport, self.job = worker, transport, job
        cfg = worker.cfg
        self.drafts_dir = cfg.get("drafts_dir")
        self.sender = cfg.get("sender")
        self.simulated = transport.simulated
        self._progress_at = 0.0

    def log(self, text):
        self.w.event(text)

    def today(self):
        return dt.date.today()

    def now_iso(self):
        return dt.datetime.now().astimezone().isoformat(timespec="seconds")

    def desktop_request(self, request_id: str, kind: str, payload: dict, timeout=35):
        """Queue visible desktop work, wait once, and report explicit failure."""
        if not self.w.store.enqueue_desktop_request(request_id, kind, payload):
            existing = self.w.store.desktop_request(request_id)
            if existing and existing["status"] == "done":
                return existing
        end = time.time() + timeout
        while time.time() < end:
            row = self.w.store.desktop_request(request_id)
            if row and row["status"] == "done":
                return row
            if row and row["status"] == "failed":
                raise azores.JobError(row.get("last_error") or "Desktop action failed")
            self._checkpoint()
            time.sleep(0.2)
        message = f"Desktop action did not finish within {timeout} seconds"
        self.w.store.mark_desktop_request(request_id, "failed", message)
        raise azores.JobError(message)

    def root_label(self, root_id):
        r = self.w.cfg.get("roots").get(root_id)
        return r["label"] if r else root_id

    def root_path(self, root_id) -> Path:
        r = self.w.cfg.get("roots").get(root_id)
        if not r:
            raise azores.FolderUnavailable("No folder chosen yet — choose the documents folder in Settings")
        p = Path(r["path"])
        if not p.is_dir():
            raise azores.FolderUnavailable(
                f"Folder “{r['label']}” is not available (renamed, moved or disconnected). "
                "Choose it again in Settings — the job will continue automatically.")
        return p

    def _checkpoint(self):
        w = self.w
        if w._stop:
            raise Interrupted()
        if w.cfg.get("paused"):
            w.store.update(self.job["id"], status="paused", message="Paused by user")
            w._set_state("paused", "job will continue on Resume")
            while w.cfg.get("paused") and not w._stop:
                w._sleep(3600)
            if w._stop:
                raise Interrupted()
            w.store.update(self.job["id"], status="running", message="Running")
            w._set_state("connected" if self.transport.simulated or getattr(self.transport, "proc", None)
                         else "reconnecting", self.transport.label)
        current = w.current
        # A long step still notices a tap on Winston's head: every few seconds it reports the step again,
        # and the Pi answers whether he tapped.
        if (current is not None and current.get("step") and not current.get("cancel")
                and time.time() - self._progress_at >= STOP_CHECK_SECONDS):
            self.progress("running", current["step"])
        if current is not None and current.get("cancel"):
            raise JobCancelled("Stopped at your request.")

    def step(self, name):
        self._checkpoint()
        w = self.w
        if w.current is not None:
            if w.current["step"]:
                w.current["steps"].append(w.current["step"])
            w.current["step"] = name
        w.store.update(self.job["id"], step=name)
        w.event(f"Job {self.job['id']}: {name}")
        screenoverlay.activity("working", name)
        self.progress("running", name)
        if w.current is not None and w.current.get("cancel"):  # tapped as this step began
            raise JobCancelled("Stopped at your request.")
        if self.simulated and DEMO_STEP_DELAY:
            end = time.time() + DEMO_STEP_DELAY
            while time.time() < end:
                time.sleep(0.1)
                self._checkpoint()

    def progress(self, status, text):
        if self.w.link_lost_during_job:
            return
        if status == "running":
            self._progress_at = time.time()
        try:
            reply = self.transport.request(
                {"op": "progress", "id": self.job["id"], "status": status, "text": text}, timeout=10)
        except TransportError as e:
            self.w.link_lost_during_job = True
            self.w._set_state("reconnecting", f"{e} — finishing the job locally", 0, None)
            return
        # The Pi answers a running step with whether he tapped Winston's head since the job began.
        if status == "running" and isinstance(reply, dict) and reply.get("stop") is True:
            self.w.cancel_current(reply.get("how") or "tap")
