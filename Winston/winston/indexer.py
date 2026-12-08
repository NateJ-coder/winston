"""Crash-tolerant per-user file catalog refresh in a Windows session."""
from __future__ import annotations

import threading

from . import docsearch, fileindex

INDEX_INTERVAL = 6 * 60 * 60


class IndexWorker:
    def __init__(self, cfg, event):
        self.cfg = cfg
        self.event = event
        self._stop = threading.Event()
        self._wakeup = threading.Event()
        self._paused = threading.Event()
        self.last_status = None
        self.thread = threading.Thread(target=self._run, name="winston-file-index", daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self._stop.set()
        self._wakeup.set()
        if self.thread.is_alive():
            self.thread.join(timeout=10)

    def refresh_now(self):
        self._wakeup.set()

    def pause_scan(self):
        self._paused.set()

    def resume_scan(self):
        self._paused.clear()

    def status(self):
        return dict(self.last_status or {
            "state": "idle", "files_seen": 0, "files_indexed": 0,
            "message": "Approved roots have not been indexed yet.",
        })

    def _run(self):
        while not self._stop.is_set():
            roots = self.cfg.get("roots") or {}
            whole_pc = self.cfg.get("index_scope") == "whole_pc"
            approved = fileindex.fixed_drive_roots() if whole_pc else {
                name: record["path"] for name, record in roots.items()
            }
            if approved and not self.cfg.get("paused"):
                try:
                    fileindex.register_roots(approved, scope="whole_pc" if whole_pc else "approved")
                    existing_roots = fileindex.roots()
                    stale_roots = set(existing_roots) - set(approved)
                    for stale in stale_roots:
                        fileindex.remove_root(stale)
                    for name, path in approved.items():
                        if name in roots:
                            continue
                        try:
                            docsearch.register_root(name, path)
                        except (OSError, ValueError) as exc:
                            self.event(f"Could not register search root {name}: {type(exc).__name__}", "warn")
                    self.last_status = {"state": "running", "message": "Scanning approved file roots."}
                    self.event("File catalog refresh started")
                    result = fileindex.refresh(
                        self.cfg.get("device_id"), extract_content=True,
                        progress=lambda state: self._progress(state),
                    )
                    self.last_status = {
                        **result, "state": "complete" if result["complete"] else "partial",
                    }
                    self.event(
                        f"File catalog refreshed: {result['files_indexed']} files, "
                        f"{result['unreadable']} unreadable"
                    )
                except Exception as exc:
                    self.last_status = {
                        "state": "failed", "message": f"{type(exc).__name__}: {exc}",
                    }
                    self.event(f"File catalog refresh failed: {self.last_status['message']}", "warn")
            self._wakeup.wait(INDEX_INTERVAL)
            self._wakeup.clear()

    def _progress(self, state):
        if self._paused.is_set():
            self.last_status = {
                **state, "state": "paused",
                "message": "Index scan paused for a screen interaction.",
            }
            while self._paused.is_set() and not self._stop.is_set():
                self._paused.wait(0.25)
        self.last_status = {
            **state,
            "state": "running",
            "message": f"Scanning {state['root']}: {state['files_seen']} path(s) seen.",
        }
