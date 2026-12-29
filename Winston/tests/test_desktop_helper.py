"""Offline desktop helper durability and registration tests."""
from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston.desktop import DesktopHelper  # noqa: E402
from winston.store import Store  # noqa: E402


RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" — {detail}" if detail else ""), flush=True)


class Tray:
    def __init__(self):
        class Icon:
            visible = True
        self.icon = Icon()
        self.notices = []

    def notify(self, message, title):
        self.notices.append((title, message))


class Worker:
    def __init__(self, store):
        self.store = store
        self.events = []

    def event(self, text, level="info"):
        self.events.append((text, level))


class App:
    def __init__(self, store):
        self.worker = Worker(store)
        self.tray = Tray()
        self.opened = 0
        self.cfg = type("Cfg", (), {"get": lambda self, key, default=None: True if key == "desktop_notifications"
                                  else default})()

    def show_window(self):
        self.opened += 1


def wait_for(predicate, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        if predicate():
            return True
        time.sleep(0.03)
    return False


def main():
    store = Store(Path(tempfile.mkdtemp(prefix="winston-desktop-")) / "state.db")
    app = App(store)
    helper = DesktopHelper(app)
    created = store.enqueue_desktop_request(
        "touch-1", "desktop_notification", {"title": "Winston", "message": "Pi touch received."}
    )
    duplicate = store.enqueue_desktop_request(
        "touch-1", "desktop_notification", {"title": "Winston", "message": "Pi touch received."}
    )
    check("desktop request is durable and duplicate ID is ignored", created and not duplicate)

    helper.start()
    check("notification is displayed exactly once",
          wait_for(lambda: app.tray.notices) and len(app.tray.notices) == 1
          and store.desktop_requests()[0]["status"] == "done",
          repr(app.tray.notices))
    store.mark_desktop_request("touch-1", "done")
    time.sleep(0.2)
    check("completed request is not replayed after polling resumes", len(app.tray.notices) == 1)

    store.enqueue_desktop_request("open-1", "show_winston", {})
    check("typed show-window request runs through helper",
          wait_for(lambda: app.opened == 1) and store.desktop_requests()[1]["status"] == "done")
    helper.stop()

    store.enqueue_desktop_request("crash-1", "desktop_notification",
                                  {"title": "Winston", "message": "Recovered after crash."})
    store.mark_desktop_request("crash-1", "running")
    app2 = App(store)
    helper_restarted = DesktopHelper(app2)
    helper_restarted.start()
    check("running desktop request is recovered after process restart",
          wait_for(lambda: any(r["id"] == "crash-1" and r["status"] == "done"
                               for r in store.desktop_requests()))
          and len(app2.tray.notices) == 1)
    helper_restarted.stop()

    store.enqueue_desktop_request("unsafe-1", "shell_command", {"command": "whoami"})
    helper2 = DesktopHelper(app)
    helper2.start()
    check("unregistered action is rejected and made visible in local state",
          wait_for(lambda: store.desktop_requests(1)[0]["status"] == "failed")
          and "not registered" in store.desktop_requests(1)[0]["last_error"])
    helper2.stop()

    never_started = DesktopHelper(App(store))
    never_started.stop()
    check("stopping before helper startup is safe", not never_started.thread.is_alive())

    quiet_app = App(store)
    quiet_app.cfg = type("Cfg", (), {"get": lambda self, key, default=None: False
                        if key == "desktop_notifications" else default})()
    store.enqueue_desktop_request("quiet-1", "desktop_notification",
                                  {"title": "Winston", "message": "Silent route check."})
    quiet_helper = DesktopHelper(quiet_app)
    quiet_helper.start()
    check("notification preference suppresses display but records completion",
          wait_for(lambda: any(r["id"] == "quiet-1" and r["status"] == "done"
                               for r in store.desktop_requests()))
          and quiet_app.tray.notices == [])
    quiet_helper.stop()
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"RESULTS: {passed}/{len(RESULTS)} PASS")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
