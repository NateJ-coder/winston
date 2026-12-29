"""Entry point. Double-click: start (or reopen) Winston. --background: start without a window."""
from __future__ import annotations

import json
import logging
import logging.handlers
import os
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from . import APP_VERSION, paths, winutil


def _setup_logging():
    h = logging.handlers.RotatingFileHandler(paths.log_file(), maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root = logging.getLogger("winston")
    root.setLevel(logging.INFO)
    root.addHandler(h)
    return root


def _ask_running_instance_to_show(log) -> bool:
    try:
        info = json.loads(paths.instance_file().read_text(encoding="utf-8"))
        req = urllib.request.Request(f"http://127.0.0.1:{info['port']}/api/show", data=b"{}", method="POST",
                                     headers={"X-Winston-Token": info["token"], "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            log.info("Second launch: existing worker pid %s answered %s", info.get("pid"), r.read().decode())
        return True
    except Exception as e:
        log.warning("Second launch could not reach the running worker: %s", e)
        return False


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    practice = "--practice" in argv
    if practice and not os.environ.get("WINSTON_HOME"):
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        os.environ["WINSTON_HOME"] = str(base / "Winston" / "Practice")
        os.environ.setdefault("WINSTON_DRAFTS", str(Path(os.environ["WINSTON_HOME"]) / "Drafts"))
    if "--watchdog" in argv:
        child_args = paths.launcher_command() + ["--background"]
        while True:
            child = subprocess.run(child_args, creationflags=0x08000000)
            if child.returncode == 0:
                return 0
            time.sleep(1)
    background = "--background" in argv
    log = _setup_logging()

    if not winutil.acquire_single_instance():
        if not background:
            if not _ask_running_instance_to_show(log):
                winutil.message_box("Winston is already running but did not respond.\n"
                                    "Look for the Winston icon in the system tray.")
        return 0

    from .config import Config
    from .audio import CaptureError
    from .desktop import DesktopHelper
    from .localvoice import DeskVoiceStopError
    from .indexer import IndexWorker
    from .server import App
    from .tray import Tray
    from .worker import Worker

    log.info("Winston %s starting for %s (pid %s)%s", APP_VERSION, os.environ.get("USERNAME"), os.getpid(),
             " in background" if background else "")
    cfg = Config()
    cfg.set("listening_available", False)
    worker = Worker(cfg)
    app = App(cfg, worker)
    app.practice_mode = practice
    worker.m365 = app.outlook
    worker.signature = app.signature
    from . import reaching, selfcheck
    selfcheck.start(app)                           # answers "send_to_pc.py --check" from Nate's laptop; reads Winston's own state only
    app.updates.start()
    reaching.start(app)
    port = app.serve(int(os.environ.get("WINSTON_PORT", "0")))
    inst = paths.instance_file()
    inst.write_text(json.dumps({"pid": os.getpid(), "port": port, "token": app.token}), encoding="utf-8")
    worker.start()
    if cfg.get("welcome_complete", False) or any(
        account.get("sample_check") == "pending" for account in app.outlook.status()["accounts"]
    ):
        app.outlook.warm_connections()

    tray = Tray(app)
    app.tray = tray
    desktop = DesktopHelper(app)
    app.desktop = desktop

    def stop_winston(how):
        """Esc pressed twice, or "stop", while the card shows work or speech. (A head tap reaches the job directly.)"""
        if worker.cancel_current(how):
            return
        desktop.voice.interrupt()
        worker.stop_speaking(how)

    from . import screenoverlay
    screenoverlay.on_stop(stop_winston)
    from . import screenbundle
    screenbundle.cleanup_expired()      # anything left from before a restart
    screenoverlay.on_open(app.open_day)
    screenoverlay.enable_activity()
    from . import commands, preferences, quiet
    preferences.look(cfg)
    app.keys, app.quiet_watch = commands.Keys(app), quiet.Watch(app)
    from .notebook import DayWatcher
    watcher = DayWatcher(cfg)
    indexer = IndexWorker(cfg, worker.event)
    app.indexer = indexer

    def on_ready():
        worker.event("Tray icon ready")
        desktop.start()
        indexer.start()
        watcher.start()
        app.keys.start()
        app.quiet_watch.start()
        if not background:
            app.show_practice() if practice else app.show_window()

    def wait_for_quit():
        app.quit_requested.wait()
        app.outlook.stop_warmup()
        app.keys.stop()
        app.quiet_watch.stop()
        try:
            app.audio.shutdown()
        except CaptureError as exc:
            worker.event(f"Microphone did not stop cleanly: {exc}", "warn")
        app.signin.end("Winston closed")
        worker.event("Quit requested by user")
        try:
            desktop.stop()
        except DeskVoiceStopError as exc:
            worker.event(f"Local desk voice did not stop cleanly: {exc}", "warn")
        indexer.stop()
        watcher.stop()
        winutil.close_windows()
        worker.stop()
        app.server.shutdown()
        try:
            inst.unlink()
        except OSError:
            pass
        log.info("Winston exited cleanly")
        tray.stop()

    threading.Thread(target=wait_for_quit, daemon=True).start()
    tray.run(on_ready)
    return 0
