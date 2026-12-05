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
from pathlib import Path

from . import paths
from .jobs import azores, documents
from .store import TERMINAL, Store
from .transport import (AuthFailed, DemoTransport, IdentityChanged, NotEnrolled, SimulatedPi, SshTransport,
                        TransientError, TransportError)

log = logging.getLogger("winston")

BACKOFF_BASE = float(os.environ.get("WINSTON_BACKOFF_BASE", "2"))
BACKOFF_CAP = float(os.environ.get("WINSTON_BACKOFF_CAP", "60"))
DEMO_STEP_DELAY = float(os.environ.get("WINSTON_DEMO_STEP_DELAY", "1.5"))

JOB_KINDS = {azores.KIND: azores.run, documents.SEARCH_KIND: documents.run_search,
             documents.RETRIEVE_KIND: documents.run_retrieve}

STATE_LABELS = {
    "starting": "Starting…",
    "not_setup": "Not set up — open Setup",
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
        self.state = {"code": "starting", "label": STATE_LABELS["starting"], "detail": "", "attempt": 0,
                      "next_retry_at": None, "simulated": cfg.get("mode") == "demo", "since": time.time()}
        self.current = None   # {"id", "steps": [...], "step"}
        self.transport = None
        self.link_lost_during_job = False
        self.thread = threading.Thread(target=self._run, name="winston-worker", daemon=True)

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

    def event(self, text, level="info"):
        entry = {"t": time.time(), "text": text, "level": level}
        self.events.append(entry)
        getattr(log, "warning" if level == "warn" else "info")(text)

    def status(self):
        with self._lock:
            st = dict(self.state)
        if st["next_retry_at"]:
            st["retry_in"] = max(0, round(st["next_retry_at"] - time.time()))
        st["mode"] = self.cfg.get("mode")
        st["paused"] = self.cfg.get("paused")
        st["current"] = self.current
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
            # 3) ask the Pi for new work
            reply = transport.request({"op": "poll", "wait": 20}, timeout=40)
            j = reply.get("job")
            if j:
                self._on_delivery(transport, j, source)

    def _on_delivery(self, transport, j, source):
        job, is_new = self.store.receive(j["id"], j["kind"], j.get("params", {}), source)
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
        self._execute(transport, self.store.get(j["id"]))

    def _root_available(self, root_id):
        root = self.cfg.get("roots").get(root_id or "")
        return bool(root) and Path(root["path"]).is_dir()

    def _execute(self, transport, job):
        runner = JOB_KINDS[job["kind"]]
        self.current = {"id": job["id"], "kind": job["kind"], "steps": [], "step": None}
        self.link_lost_during_job = False
        ctx = JobContext(self, transport, job)
        self.store.update(job["id"], status="running", message="Running")
        try:
            result = runner(job["id"], job["params"], ctx)
            reused = bool(result.get("reused_existing_output"))
            status = result.get("job_status", "completed")
            if "draft_file" in result:
                message = "Completed (existing output reused)" if reused else "Completed — draft prepared"
                detail = f"Draft: {result['draft_file']}"
            else:
                message = detail = result.get("headline", "Completed")
            self.store.update(job["id"], status=status, result=result, step=None, message=message)
            self.event(f"Job {job['id']} {status}. {detail}")
        except azores.JobError as e:
            self.store.update(job["id"], status=e.status, message=str(e))
            self.event(f"Job {job['id']}: {e}", "warn")
            ctx.progress(e.status, str(e))
        finally:
            self.current = None
        job = self.store.get(job["id"])
        if job["status"] in TERMINAL:
            if self.link_lost_during_job:
                self.event("Connection was lost during the job; result kept locally and will be reported "
                           "after reconnecting")
                raise TransientError("connection lost during job")
            self._report(transport, job)

    def _report(self, transport, job):
        reply = transport.request({"op": "result", "id": job["id"], "status": job["status"],
                                   "message": job["message"], "result": _summary(job["result"])})
        self.store.update(job["id"], reported=1)
        dup = " (Pi already had it — duplicate ignored)" if reply.get("duplicate") else ""
        self.event(f"Reported result of {job['id']} to {'simulated ' if transport.simulated else ''}Pi{dup}")


def _summary(result):
    if not result:
        return None
    if "summary" in result:  # document jobs provide their own compact summary
        return result["summary"]
    return {k: result.get(k) for k in ("draft_file", "recipient", "sending_mailbox", "attachment", "sources_in_order")}


class JobContext:
    def __init__(self, worker: Worker, transport, job):
        self.w, self.transport, self.job = worker, transport, job
        cfg = worker.cfg
        self.drafts_dir = cfg.get("drafts_dir")
        self.sender = cfg.get("sender")
        self.simulated = transport.simulated

    def log(self, text):
        self.w.event(text)

    def today(self):
        return dt.date.today()

    def now_iso(self):
        return dt.datetime.now().astimezone().isoformat(timespec="seconds")

    def root_label(self, root_id):
        r = self.w.cfg.get("roots").get(root_id)
        return r["label"] if r else root_id

    def root_path(self, root_id) -> Path:
        r = self.w.cfg.get("roots").get(root_id)
        if not r:
            raise azores.FolderUnavailable("No folder chosen yet — choose the documents folder in Setup")
        p = Path(r["path"])
        if not p.is_dir():
            raise azores.FolderUnavailable(
                f"Folder “{r['label']}” is not available (renamed, moved or disconnected). "
                "Choose it again in Setup — the job will continue automatically.")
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

    def step(self, name):
        self._checkpoint()
        w = self.w
        if w.current is not None:
            if w.current["step"]:
                w.current["steps"].append(w.current["step"])
            w.current["step"] = name
        w.store.update(self.job["id"], step=name)
        w.event(f"Job {self.job['id']}: {name}")
        self.progress("running", name)
        if self.simulated and DEMO_STEP_DELAY:
            end = time.time() + DEMO_STEP_DELAY
            while time.time() < end:
                time.sleep(0.1)
                self._checkpoint()

    def progress(self, status, text):
        if self.w.link_lost_during_job:
            return
        try:
            self.transport.request({"op": "progress", "id": self.job["id"], "status": status, "text": text},
                                   timeout=10)
        except TransportError as e:
            self.w.link_lost_during_job = True
            self.w._set_state("reconnecting", f"{e} — finishing the job locally", 0, None)
