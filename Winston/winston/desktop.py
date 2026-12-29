"""Per-user desktop action helper.

Remote services may only enqueue durable, typed requests. This helper owns
visible UI operations and reports success or a retryable failure locally.
"""
from __future__ import annotations

import threading
import hashlib
import os
import sqlite3
import subprocess
import time
import uuid
from pathlib import Path
from .localvoice import DeskVoice
from .store import ONE_TIME_DESKTOP_ACTIONS


class UnsupportedDesktopAction(RuntimeError):
    pass


class DesktopUnavailable(RuntimeError):
    pass


NO_DESK = "I can’t reach my microphones on the desk just now."
WAITING_FOR_MEETING = "I’m waiting for your answer about recording the meeting. Answer it at the top of my Settings window, or tap me again in a minute."
MEETING_ANSWER_SECONDS = 60
# Why a tap did nothing, when he has the face check on. Keyed by what the desk unit's camera reported.
REFUSED = {
    "no_match": "I couldn’t see that it was you, so I’ve stayed closed. Look at me and tap again.",
    "camera_unavailable": "My camera isn’t working, so I couldn’t check it’s you and I’ve stayed closed. You can switch the face check off: it’s in Settings, under “Recognising your face”.",
    "disabled": "The face check is on here, but my desk unit hasn’t picked that up yet, so I’ve stayed closed. Give it a minute and tap again.",
}
REFUSED["error"] = REFUSED["timeout"] = REFUSED["camera_unavailable"]


class DesktopHelper:
    def __init__(self, app):
        self.app = app
        self.worker = app.worker
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, name="winston-desktop-helper", daemon=True)
        self.started = False
        self.last_error = None
        self.voice = DeskVoice(app)
        self._speech_cut_at = float("-inf")

    def start(self):
        if self.started:
            return
        self.worker.store.recover_desktop_requests()
        self.started = True
        self.thread.start()

    def stop(self):
        self._stop.set()
        if self.thread.is_alive():
            self.thread.join(timeout=5)
        if self.voice.active():
            self.voice.stop()

    def status(self):
        requests = self.worker.store.desktop_requests(20)
        return {
            "ready": self.started and self.thread.is_alive() and not self._stop.is_set(),
            "pending": sum(r["status"] in ("pending", "running", "retry") for r in requests),
            "failed": sum(r["status"] == "failed" for r in requests),
            "last_error": self.last_error,
        }

    def _tell(self, text: str):
        """One plain line for him: on Winston's card, or as a Windows notification when the card can't be shown."""
        from . import screenoverlay
        if screenoverlay.notice("", text) is not None:
            return
        tray = getattr(self.app, "tray", None)
        if tray is not None and getattr(getattr(tray, "icon", None), "visible", False):
            tray.notify(text, "Winston")

    def notify_listening(self, active: bool):
        self._queue_listening_notice({"active": active})

    def notify_listening_unavailable(self):
        self._queue_listening_notice({"unavailable": True})

    def _queue_listening_notice(self, payload):
        if not self.app.cfg.get("welcome_complete", False):
            return
        try:
            self.worker.store.enqueue_desktop_request(
                f"listening-notice:{uuid.uuid4().hex}",
                "listening_notification",
                payload,
            )
        except (OSError, sqlite3.Error) as exc:
            self.worker.event(f"Could not queue microphone status notification: {exc}", "warn")

    def _on_card(self, title: str, message: str) -> bool:
        """Show a notification on Winston's card. False when a Windows one should go out instead: he is
        presenting or full screen (Windows keeps it for later), or the card is busy."""
        from . import screenoverlay, winutil
        return not winutil.presenting() and screenoverlay.notice(title, message) is not None

    def _explain(self, bundle: dict):
        """Work out what he selected, beside the desk's other work, and put it on the card if it's still open."""
        from . import screenoverlay, screenvision
        chosen = (bundle.get("selection") or {}).get("path")
        source = screenvision.LOCAL
        try:
            vision = screenvision.look_at_bundle(
                bundle, "What is this, and what matters in it?", self.app.cfg)
            if vision:
                said, source = vision["answer"], vision["source"]
            else:
                said = screenvision.words_only(next((item.get("text", "") for item in (bundle.get("preload") or {}).get("items") or []
                                                     if item.get("view") == "selection"), ""))
        except screenvision.ScreenAnalysisError as exc:
            said = str(exc)
        except Exception as exc:
            self.worker.event(f"Could not explain the selected area: {type(exc).__name__}: {exc}", "warn")
            said = "Something went wrong while I was looking. Please show me again."
        screenoverlay.answer(said, source, chosen)

    def _cut_off_speech(self) -> bool:
        """Stop Winston if he is talking. True when he was."""
        from . import screenoverlay
        if not screenoverlay.state().speaking:
            return False
        self.worker.stop_speaking("tap")
        return True

    def _run(self):
        while not self._stop.is_set():
            request = self.worker.store.next_desktop_request()
            if not request:
                self._stop.wait(0.25)
                continue
            self.worker.store.mark_desktop_request(request["id"], "running")
            try:
                self._execute(request)
            except DesktopUnavailable as exc:
                self.last_error = str(exc)
                self.worker.store.mark_desktop_request(request["id"], "retry", str(exc))
                self.worker.event(f"Desktop request {request['id']} waiting: {exc}", "warn")
                self._stop.wait(1)
            except UnsupportedDesktopAction as exc:
                self.last_error = str(exc)
                self.worker.store.mark_desktop_request(request["id"], "failed", str(exc))
                self.worker.event(f"Desktop request {request['id']} rejected: {exc}", "warn")
            except Exception as exc:
                message = f"{type(exc).__name__}: {exc}"
                self.last_error = message
                retryable = request["kind"] not in ONE_TIME_DESKTOP_ACTIONS and request["attempts"] < 5
                status = "retry" if retryable else "failed"
                self.worker.store.mark_desktop_request(request["id"], status, message)
                self.worker.event(f"Desktop request {request['id']} failed: {message}", "warn")
                self._stop.wait(1)
            else:
                self.last_error = None
                self.worker.store.mark_desktop_request(request["id"], "done")
                self.worker.event(f"Desktop request {request['id']} completed ({request['kind']})")

    def _execute(self, request: dict):
        kind = request["kind"]
        payload = request["payload"]
        if kind in ("touch_noop", "touch_practice"):
            return
        if kind == "touch_unavailable":
            raise UnsupportedDesktopAction(
                f"Touch shortcut '{payload.get('action', '')}' is unavailable in this build; "
                "the gesture tutorial shows the supported actions"
            )
        if kind in ("touch_quiet", "touch_stop", "touch_bar"):
            from . import commands
            commands.run(self.app, {"touch_quiet": "quiet_toggle", "touch_stop": "stop", "touch_bar": "bar"}[kind])
            return
        if kind == "blocked_setting":             # a job was stopped by a setting: remember its card for "open that setting"
            card = str(payload.get("card") or "")
            if card in ("likes", "microsoft", "camera", "files"):
                self.app.blocked_setting = card
            return
        if kind == "open_setting":                # asked aloud or on WhatsApp: the card of the setting that last stopped him
            from . import settingshelp
            settingshelp.open_last(self.app)
            return
        if kind == "sign_open":                   # the page that shows him where his signature would go; it signs nothing by itself
            self.app.show_sign(str(payload.get("mark") or ""))
            return
        if kind == "lookup_open":                 # a question he asked aloud: the page shows what Winston is saying
            self.app.show_lookup(str(payload.get("question") or "")[:300])
            return
        if kind == "touch_interrupt":
            if self._cut_off_speech():
                self._speech_cut_at = time.monotonic()
            self.voice.interrupt()
            self.worker.event("First contact requested speech interruption; it does not toggle listening")
            return
        if kind == "touch_refused":
            self._tell(REFUSED.get(str(payload.get("presence")), REFUSED["no_match"]))
            self.worker.event(f"A tap was refused: the face check said {str(payload.get('presence'))[:30]}", "warn")
            return
        if kind in ("touch_listen_toggle", "touch_listen_wake", "touch_listen_off"):
            # The microphones on his desk are the only ones. This PC's own microphone is never opened for a tap.
            if self.voice.active():
                self.voice.stop()
            cfg = self.app.cfg
            if kind != "touch_listen_off":
                # Nothing records a meeting in this version, so a recording flag left set, or a meeting question nobody
                # answered, must never keep the desk microphones shut. A question he was only just asked is the one real reason to wait.
                if cfg.get("meeting_recording", False):
                    cfg.set("meeting_recording", False)
                    self.worker.event("A recording flag was left set with nothing recording; cleared", "warn")
                if cfg.get("meeting_prompt_pending", False):
                    if time.time() - float(cfg.get("meeting_prompt_at", 0) or 0) < MEETING_ANSWER_SECONDS:
                        self._tell(WAITING_FOR_MEETING)
                        raise UnsupportedDesktopAction("Waiting for his answer to the meeting question.")
                    cfg.set("meeting_prompt_pending", False)
                    self.worker.event("A meeting question nobody answered was dropped")
            now = self.worker.desk_talk({"touch_listen_toggle": "toggle", "touch_listen_wake": "wake", "touch_listen_off": "close"}[kind])
            self.app.cfg.set("listening_available", now == "open")
            if not now:
                self.worker.event("A tap could not reach the microphones on the desk", "warn")
                if not payload.get("quietly"):
                    self._tell(NO_DESK)
            elif not payload.get("quietly"):             # "Quiet until 14:30" is already on the screen
                from . import screenoverlay
                screenoverlay.mic("Mic on" if now == "open" else "Mic off")
            return
        if kind == "listening_notification":
            unavailable = payload.get("unavailable") is True
            active = False if unavailable else payload["active"]
            if bool(self.app.cfg.get("listening_available", False)) != active:
                return
            from . import screenoverlay
            if screenoverlay.mic("Mic not available" if unavailable else "Mic on" if active else "Mic off"):
                if unavailable:
                    self.worker.event("Microphone unavailable. Check your input and meeting settings.", "warn")
                return
            tray = self.app.tray
            icon = getattr(tray, "icon", None)
            if tray is None or icon is None or not icon.visible:
                raise DesktopUnavailable("signed-in desktop notification UI is not ready")
            message = (
                "My microphones can't be reached just now."
                if unavailable else "Mic on" if active else "Mic off"
            )
            tray.notify(message, "Winston")
            return
        if kind == "desktop_notification":
            cfg = getattr(self.app, "cfg", None)
            if cfg is not None and not cfg.get("desktop_notifications", True):
                self.worker.event("Desktop notification suppressed by user preference")
                return
            if cfg is not None and not payload.get("needs_him"):
                from . import quiet
                if quiet.hold_back(cfg):
                    self.worker.event("Kept a notification for later: " + str(payload.get("message", ""))[:120])
                    return
            title = str(payload.get("title", "Winston"))
            if self._on_card("" if title == "Winston" else title,
                             str(payload.get("message", "Winston received a touch event."))):
                return
            tray = self.app.tray
            icon = getattr(tray, "icon", None)
            if tray is None or icon is None or not icon.visible:
                raise DesktopUnavailable("signed-in desktop notification UI is not ready")
            tray.notify(
                str(payload.get("message", "Winston received a touch event.")),
                str(payload.get("title", "Winston")),
            )
            return
        if kind == "show_winston":
            self.app.show_window()
            return
        if kind == "open_today":
            self.app.show_today()
            return
        if kind == "meeting_prompt":
            if self.voice.active():
                self.voice.stop()
            if bool(self.app.cfg.get("meeting_recording", False)):
                return
            self.app.cfg.set("meeting_prompt_pending", True)
            self.app.cfg.set("meeting_prompt_at", time.time())        # an answer is waited for only this long
            self.app.cfg.set("meeting_recording", False)
            self._tell("Shall I record this meeting? Answer at the top of my Settings window. Nothing is recorded yet.")
            self.worker.event("Meeting recording asked for confirmation; recording did not start")
            return
        if kind in ("select_screen", "watch_screen"):
            from . import screenbundle
            indexer = getattr(self.app, "indexer", None)
            if indexer:
                indexer.pause_scan()
            try:
                if kind == "select_screen":
                    cfg = getattr(self.app, "cfg", None)
                    if cfg is not None and not cfg.get("screen_analysis_enabled", False):
                        from . import settingshelp
                        self._on_card("", settingshelp.blocked("screen_look", self.app))
                        raise UnsupportedDesktopAction(
                            "Screen selection is disabled in Settings. Turn on explicit screen analysis "
                            "and tap again."
                        )
                    from . import screenoverlay
                    stop_status = screenoverlay.selecting()
                    try:
                        selected = screenbundle.select_rectangle()
                    finally:
                        screen_clear = stop_status()
                    if selected.get("cancelled"):
                        raise UnsupportedDesktopAction("Screen selection timed out or was cancelled")
                    if not screen_clear:
                        # Not retried: that would put the crosshair up again unasked.
                        screenoverlay.observation(
                            "I couldn't get my own card out of the way in time. Please show me again.",
                            phase="not_captured",
                        )
                        raise UnsupportedDesktopAction(
                            "Nothing was captured: Winston's status overlay was not confirmed off "
                            "the screen")
                    try:
                        metadata = screenbundle.create_selection_bundle(selected["bounds"])
                    except screenbundle.SelectionCancelled as exc:
                        screenoverlay.observation("That was too small for me to see. Tap three times, then drag a box "
                                                  "around the part you mean.", phase="not_captured")
                        raise UnsupportedDesktopAction(str(exc)) from None
                    screenoverlay.present_selection(metadata)
                    metadata = screenbundle.preload_selection(metadata)
                    threading.Thread(target=self._explain, args=(metadata,), name="winston-explain", daemon=True).start()
                else:
                    duration = max(1, min(float(payload.get("duration", 10)), 30))
                    interval = max(0.5, min(float(payload.get("interval", 1)), 5))
                    from . import screenoverlay
                    done = screenoverlay.watching(duration)
                    stopped = screenoverlay.watch_stopped()
                    try:
                        metadata = screenbundle.watch_frames(duration=duration, interval=interval, stop=stopped)
                    finally:
                        done()          # he isn't watching any more, so the card must not say so
                    if stopped.is_set():
                        screenbundle.forget(metadata)
                        raise UnsupportedDesktopAction("You stopped me watching. I didn't keep any of it.")
                    screenoverlay.observation("I've stopped watching. I'm working out what happened.")
                    screenbundle.preload_watch(metadata)
            finally:
                if indexer:
                    indexer.resume_scan()
            return
        if kind == "open_file":
            path = Path(str(payload.get("path", "")))
            if not path.is_file():
                raise RuntimeError(f"File is not available: {path}")
            expected = str(payload.get("sha256", "")).lower()
            if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
                raise UnsupportedDesktopAction("Open-file request is missing a verified SHA-256")
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
            if digest.hexdigest() != expected:
                raise RuntimeError("File changed after verification; open refused")
            app = str(payload.get("application", "")).casefold()
            if app == "notepad":
                proc = subprocess.Popen(["notepad.exe", str(path)])
            elif app:
                raise UnsupportedDesktopAction(f"Desktop application is not registered: {app}")
            else:
                os.startfile(str(path))
                proc = None
            screen = payload.get("screen")
            if screen is not None:
                self._move_to_screen(proc, int(screen))
            return
        raise UnsupportedDesktopAction(f"Desktop action is not registered: {kind}")

    @staticmethod
    def _move_to_screen(proc, display: int):
        import win32con
        import win32gui
        import win32process

        monitors = [item[2] for item in win32gui.EnumDisplayMonitors(None, None)]
        if display < 1 or display > len(monitors):
            raise UnsupportedDesktopAction(
                f"Display {display} does not exist; {len(monitors)} display(s) available"
            )
        before = win32gui.GetForegroundWindow()
        hwnd = 0
        deadline = time.time() + 4
        while time.time() < deadline:
            if proc and proc.pid:
                windows = []
                win32gui.EnumWindows(
                    lambda handle, found: found.append(handle)
                    if win32process.GetWindowThreadProcessId(handle)[1] == proc.pid
                    and win32gui.IsWindowVisible(handle)
                    else None,
                    windows,
                )
                hwnd = windows[0] if windows else 0
            if not hwnd:
                current = win32gui.GetForegroundWindow()
                if current and current != before:
                    hwnd = current
            if hwnd:
                break
            time.sleep(0.1)
        if not hwnd:
            raise RuntimeError("The file opened, but Winston could not identify its window")
        left, top, right, bottom = monitors[display - 1]
        width, height = right - left, bottom - top
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.SetWindowPos(
            hwnd, win32con.HWND_TOP, left + 12, top + 12,
            max(640, width - 24), max(480, height - 24),
            win32con.SWP_SHOWWINDOW,
        )
