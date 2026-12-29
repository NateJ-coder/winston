"""Connections to the Pi's restricted Winston job interface.

Protocol: newline-delimited JSON over the SSH session's stdin/stdout. On the
Pi, the device key is pinned in authorized_keys to a forced command
(pi/winston-job-gate.py) that only understands these operations:

    hello, poll, progress, result

The worker never executes commands sent by the Pi. Jobs are typed requests
that must match a locally registered job kind.
"""
from __future__ import annotations

import ipaddress
import json
import queue
import subprocess
import threading
import time
import uuid

from . import paths, sshtools


class TransportError(Exception):
    pass


class TransientError(TransportError):
    """Temporary failure: retry with backoff."""


class IdentityChanged(TransportError):
    """Pi host key differs from the enrolled one: stop until re-enrolled."""


class AuthFailed(TransportError):
    """Pi refused the device key: setup required."""


class NotEnrolled(TransportError):
    pass


def classify_ssh_failure(stderr: str) -> TransportError:
    s = stderr or ""
    low = s.lower()
    if "remote host identification has changed" in low or "host key for" in low and "has changed" in low:
        return IdentityChanged("Pi host key does not match the enrolled key")
    if "no " in low and "host key is known" in low:
        return NotEnrolled("Pi host key is not enrolled on this device")
    if "host key verification failed" in low:
        return IdentityChanged("Pi host key verification failed")
    if "permission denied" in low:
        return AuthFailed("Pi refused this device key")
    for needle, friendly in (("connection refused", "Pi is not accepting connections"),
                             ("timed out", "Pi did not answer (timed out)"),
                             ("could not resolve", "Pi address not found on this network"),
                             ("unreachable", "Network unreachable"),
                             ("connection reset", "Connection to the Pi was interrupted"),
                             ("broken pipe", "Connection to the Pi was interrupted"),
                             ("connection closed", "Pi closed the connection")):
        if needle in low:
            return TransientError(friendly)
    tail = s.strip().splitlines()[-1] if s.strip() else "Connection to the Pi ended"
    return TransientError(tail[:160])


SPARE_NAME = "winston.local"         # the desk unit's own name on the office network


def spare_for(host) -> str:
    """The name to try when the enrolled address doesn't answer: a router may have given the desk unit another number."""
    try:
        address = ipaddress.ip_address(str(host))
    except ValueError:
        return ""
    return SPARE_NAME if address.version == 4 and address.is_private and not address.is_loopback else ""


class SshTransport:
    simulated = False
    label = "Pi over SSH"

    def __init__(self, host, port, user, device_id):
        self.host, self.port, self.user, self.device_id = host, int(port), user, device_id
        self.proc = None
        self._lines = queue.Queue()
        self._responses = {}
        self._response_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._stderr = []
        self.reached_as = self.host

    def connect(self):
        """The enrolled address first, then the desk unit's name. Only the key that was pinned at pairing is accepted on either."""
        try:
            return self._connect(self.host)
        except (TransientError, IdentityChanged) as first:      # another machine may have been given the old number
            spare = spare_for(self.host)
            if not spare:
                raise
            try:
                return self._connect(spare, pinned_as=self.host)
            except TransportError:
                raise first from None

    def _connect(self, host, pinned_as=""):
        self.close()
        self.reached_as = host
        args = sshtools.ssh_base_args(host, self.port, self.user, pinned_as) + ["winston-jobs-v1"]
        try:
            self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1,
                                         creationflags=sshtools.CREATE_NO_WINDOW)
        except OSError as e:
            raise TransientError(f"Could not start ssh: {e}")
        self._lines = queue.Queue()
        self._responses = {}
        self._stderr = []
        threading.Thread(target=self._pump, args=(self.proc.stdout, self._lines), daemon=True).start()
        threading.Thread(target=self._pump_err, args=(self.proc.stderr,), daemon=True).start()
        return self.request({"op": "hello", "device": self.device_id, "version": "0.1.0"}, timeout=20)

    def _pump(self, stream, q):
        try:
            for line in stream:
                try:
                    reply = json.loads(line)
                    rid = reply.get("rid")
                except (AttributeError, ValueError):
                    rid = None
                if rid:
                    with self._response_lock:
                        waiting = self._responses.get(rid)
                    if waiting:
                        waiting.put(reply)
                        continue
                q.put(line)
        finally:
            q.put(None)
            with self._response_lock:
                waiting = list(self._responses.values())
            for pending in waiting:
                pending.put(None)

    def _pump_err(self, stream):
        for line in stream:
            self._stderr.append(line)

    def request(self, msg, timeout=40):
        if not self.proc or self.proc.poll() is not None:
            raise self._failure()
        msg = dict(msg, rid=uuid.uuid4().hex[:8])
        rid = msg["rid"]
        waiting = queue.Queue(maxsize=1)
        with self._response_lock:
            self._responses[rid] = waiting
        try:
            try:
                with self._write_lock:
                    self.proc.stdin.write(json.dumps(msg) + "\n")
                    self.proc.stdin.flush()
            except OSError:
                raise self._failure()
            try:
                reply = waiting.get(timeout=timeout)
            except queue.Empty:
                self.close()
                raise TransientError("Pi did not answer in time")
            if reply is None:
                raise self._failure()
            if not isinstance(reply, dict):
                raise TransientError("Unreadable reply from Pi job interface")
        finally:
            with self._response_lock:
                self._responses.pop(rid, None)
        if not reply.get("ok", False):
            raise TransportError(reply.get("error", "Pi rejected the request"))
        return reply

    def _failure(self):
        if self.proc:
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        time.sleep(0.1)
        err = classify_ssh_failure("".join(self._stderr))
        self.close()
        return err

    def close(self):
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            try:
                p.stdin.close()
            except OSError:
                pass
            try:
                p.wait(timeout=2)
            except subprocess.TimeoutExpired:
                p.kill()


# ---------------------------------------------------------------- demo mode

class SimulatedPi:
    """Synthetic stand-in for the Pi job service. Labelled as simulated everywhere.

    State persists in the profile so a restarted worker sees the same jobs,
    like the real Pi would.
    """

    def __init__(self):
        self._lock = threading.RLock()
        self.file = paths.data_dir() / "demo_pi_state.json"
        self.link_up = True
        self.identity_changed = False
        self.jobs = {}
        self.requests = {}
        self.events = []
        if self.file.exists():
            try:
                d = json.loads(self.file.read_text(encoding="utf-8"))
                self.jobs, self.requests = d.get("jobs", {}), d.get("requests", {})
            except ValueError:
                pass

    def _save(self):
        self.file.write_text(json.dumps({"jobs": self.jobs, "requests": self.requests}, indent=1), encoding="utf-8")

    def submit(self, request_key, kind, params):
        """A request reaching the Pi (desk, WhatsApp...). Duplicate requests map to one job."""
        with self._lock:
            if request_key in self.requests:
                jid = self.requests[request_key]
                return jid, False
            jid = "job-" + time.strftime("%Y%m%d") + "-" + uuid.uuid4().hex[:6]
            self.jobs[jid] = {"id": jid, "kind": kind, "params": params, "state": "queued",
                              "deliveries": 0}
            self.requests[request_key] = jid
            self._save()
            return jid, True

    def redeliver(self, jid):
        with self._lock:
            if jid in self.jobs:
                self.jobs[jid]["state"] = "queued"
                self._save()

    def reset(self):
        with self._lock:
            self.jobs, self.requests = {}, {}
            self._save()

    def on_connect(self):
        with self._lock:
            # Leased but unacknowledged jobs are offered again after a reconnect.
            for j in self.jobs.values():
                if j["state"] == "leased":
                    j["state"] = "queued"
            self._save()

    def handle(self, msg):
        with self._lock:
            op = msg.get("op")
            if op == "hello":
                return {"ok": True, "server": "simulated-pi"}
            if op == "camera_sync":
                return {
                    "ok": True,
                    "applied": True,
                    "revision": msg.get("revision"),
                    "enabled": bool(msg.get("enabled")),
                    "deleted": bool(msg.get("delete_profile")),
                }
            if op == "poll":
                for j in self.jobs.values():
                    if j["state"] == "queued":
                        j["state"] = "leased"
                        j["deliveries"] += 1
                        self._save()
                        return {"ok": True, "job": {"id": j["id"], "kind": j["kind"], "params": j["params"]}}
                return {"ok": True, "job": None}
            if op == "progress":
                return {"ok": True}
            if op == "result":
                j = self.jobs.get(msg.get("id"))
                if not j:
                    return {"ok": False, "error": "unknown job"}
                dup = "recorded_result" in j
                j["state"] = "done"
                if dup:
                    j["duplicate_reports"] = j.get("duplicate_reports", 0) + 1
                else:  # first report wins; a redelivered job cannot create a second record
                    j["recorded_result"] = {"status": msg.get("status"), "message": msg.get("message"),
                                            "result": msg.get("result"), "at": time.time()}
                    j["status"] = msg.get("status")
                self._save()
                return {"ok": True, "duplicate": dup}
            return {"ok": False, "error": "unsupported operation"}


class DemoTransport:
    simulated = True
    label = "Simulated Pi (local demo)"

    def __init__(self, pi: SimulatedPi):
        self.pi = pi
        self.connected = False

    def connect(self):
        time.sleep(0.4)
        if self.pi.identity_changed:
            raise IdentityChanged("Simulated: Pi host key does not match the enrolled key")
        if not self.pi.link_up:
            raise TransientError("Simulated: network unreachable")
        self.connected = True
        self.pi.on_connect()
        return self.pi.handle({"op": "hello"})

    def request(self, msg, timeout=40):
        if not self.connected:
            raise TransientError("Simulated: not connected")
        if msg.get("op") == "poll":
            # long-poll stand-in: wait briefly so the loop is not busy
            end = time.time() + min(1.0, timeout)
            while time.time() < end:
                if not self.pi.link_up:
                    break
                time.sleep(0.1)
        if not self.pi.link_up:
            self.connected = False
            raise TransientError("Simulated: connection lost")
        if self.pi.identity_changed:
            self.connected = False
            raise IdentityChanged("Simulated: Pi host key changed")
        return self.pi.handle(msg)

    def close(self):
        self.connected = False
