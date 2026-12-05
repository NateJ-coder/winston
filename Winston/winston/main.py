"""Entry point. Double-click: start (or reopen) Winston. --background: start without a window."""
from __future__ import annotations

import json
import logging
import logging.handlers
import os
import sys
import threading
import urllib.request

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
    background = "--background" in argv
    log = _setup_logging()

    if not winutil.acquire_single_instance():
        if not background:
            if not _ask_running_instance_to_show(log):
                winutil.message_box("Winston is already running but did not respond.\n"
                                    "Look for the Winston icon in the system tray.")
        return 0

    from .config import Config
    from .server import App
    from .tray import Tray
    from .worker import Worker

    log.info("Winston %s starting for %s (pid %s)%s", APP_VERSION, os.environ.get("USERNAME"), os.getpid(),
             " in background" if background else "")
    cfg = Config()
    worker = Worker(cfg)
    app = App(cfg, worker)
    port = app.serve(int(os.environ.get("WINSTON_PORT", "0")))
    inst = paths.instance_file()
    inst.write_text(json.dumps({"pid": os.getpid(), "port": port, "token": app.token}), encoding="utf-8")
    worker.start()

    tray = Tray(app)
    app.tray = tray

    def on_ready():
        worker.event("Tray icon ready")
        if not background:
            app.show_window()

    def wait_for_quit():
        app.quit_requested.wait()
        worker.event("Quit requested by user")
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
