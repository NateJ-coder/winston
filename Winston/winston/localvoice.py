"""Local Windows fallback for the desk button. Only fixed desk commands leave the recognizer."""
from __future__ import annotations

import subprocess
import threading

from . import commands, paths, quiet


class DeskVoiceStopError(RuntimeError):
    pass


class DeskVoice:
    def __init__(self, app):
        self.app = app
        self.process = None
        self.lock = threading.RLock()
        self.quiet = False

    def start(self):
        with self.lock:
            if self.process is not None and self.process.poll() is None:
                return
            cfg = self.app.cfg
            if cfg.get("meeting_recording", False) or cfg.get("meeting_prompt_pending", False):
                return
            if not cfg.get("welcome_complete", False):
                mode = "welcome"
            elif cfg.get("audio_input_mode", "follow") != "follow":
                mode = "pinned"
            else:
                mode = "commands"
            helper = paths.ui_dir() / "DeskVoice.exe"
            if not helper.is_file():
                helper = paths.ui_dir().parents[1] / "build" / "DeskVoice.exe"
            process = subprocess.Popen(
                [str(helper), mode],
                creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
            )
            self.process = process
            self.quiet = bool(quiet.reason(cfg))
            self._send("quiet" if self.quiet else "speak")
            threading.Thread(target=self._read, args=(process,), daemon=True).start()

    def _read(self, process):
        try:
            for line in process.stdout:
                command = line.strip()
                with self.lock:
                    if self.process is not process:
                        return
                    if command == "ready":
                        self.app.cfg.set("listening_available", True)
                        self.app.worker.event("Windows local desk commands ready on the default microphone")
                        self.app.desktop.notify_listening(True)
                    elif command == "today":
                        self.app.show_today()
                    elif command.startswith("do ") and command[3:] in commands.PATTERNS:
                        self.app.worker.event(f"Heard: {command[3:]}")
                        threading.Thread(target=commands.run, args=(self.app, command[3:]), name="winston-heard", daemon=True).start()
                    elif command == "unavailable":
                        self.app.worker.event("Windows local speech or microphone unavailable", "warn")
        finally:
            process.stdout.close()
            code = process.wait()
            with self.lock:
                process.stdin.close()
                if self.process is process:
                    self.process = None
                    was_listening = self.app.cfg.get("listening_available", False)
                    self.app.cfg.set("listening_available", False)
                    if was_listening:
                        self.app.desktop.notify_listening(False)
                    elif self.app.cfg.get("welcome_complete", False):
                        self.app.desktop.notify_listening_unavailable()
                    if code:
                        self.app.worker.event("The local desk voice could not start", "warn")

    def active(self):
        with self.lock:
            return self.process is not None and self.process.poll() is None

    def _send(self, line):
        try:
            self.process.stdin.write(line + "\n")
            self.process.stdin.flush()
        except (AttributeError, OSError, ValueError):
            pass

    def interrupt(self):
        with self.lock:
            if self.active():
                self._send("interrupt")

    def set_quiet(self, on: bool):
        """While quiet, he still listens for his commands but answers without speaking."""
        with self.lock:
            self.quiet = on
            if self.active():
                self._send("quiet" if on else "speak")

    def stop(self):
        with self.lock:
            process = self.process
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=4)
                except subprocess.TimeoutExpired as exc:
                    raise DeskVoiceStopError("The local desk voice is still stopping; try again shortly.") from exc
            if self.process is process:
                self.process = None
            self.app.cfg.set("listening_available", False)
