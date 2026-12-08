#!/usr/bin/env python3
"""Durable, read-only report-search broker for a future authenticated voice client."""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import signal
import socket
import socketserver
import sqlite3
import struct
import uuid
from contextlib import contextmanager
from pathlib import Path

import winston_jobs as jobs

log = logging.getLogger(__name__)


def _envelope(task, revision, status, spoken="", reason=None):
    return {"task": task, "revision": revision, "status": status,
            "spoken": spoken, "choices": [], "reason": reason}


def _identifier(value):
    return isinstance(value, str) and 0 < len(value) <= 128 and value.isascii() and all(
        char.isalnum() or char in "._-" for char in value
    )


class VoiceBroker:
    """Local component, not an authentication boundary or a public server."""

    def __init__(self, database, state_dir, device, folder):
        self.database = Path(database)
        self.state_dir = Path(state_dir)
        self.device = device
        self.folder = folder
        catalog = jobs.discover_tools(self.state_dir, device)
        spec = next((tool for tool in catalog["tools"] if tool["name"] == "doc_search"), None)
        if folder not in catalog["roots"] or not spec or spec["approval"] != "none" or spec["access"] != "read":
            raise ValueError("An enrolled device with an approved read-only search folder is required")
        self.database.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.database.is_symlink():
            raise ValueError("The broker database cannot be a symbolic link")
        if os.name == "posix":
            directory = self.database.parent.stat()
            if directory.st_uid != os.getuid() or directory.st_mode & 0o077:
                raise ValueError("The broker database directory must be private to this service user")
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY, conversation TEXT NOT NULL, revision INTEGER NOT NULL,
                    cancelled INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS revisions (
                    task TEXT NOT NULL, revision INTEGER NOT NULL, inputs TEXT NOT NULL,
                    request_id TEXT NOT NULL UNIQUE, job_id TEXT,
                    PRIMARY KEY (task, revision)
                );
                CREATE TABLE IF NOT EXISTS calls (
                    conversation TEXT NOT NULL, call_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
                    task TEXT NOT NULL, revision INTEGER NOT NULL,
                    PRIMARY KEY (conversation, call_id)
                );
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
            db.execute("BEGIN IMMEDIATE")
            binding = json.dumps([str(self.state_dir.resolve()), device, folder])
            previous = db.execute("SELECT value FROM settings WHERE key='binding'").fetchone()
            if previous and previous["value"] != binding:
                raise ValueError("The broker database belongs to another device or state directory")
            db.execute("INSERT OR IGNORE INTO settings VALUES('binding', ?)", (binding,))

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(str(self.database), timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def find_report(self, conversation, call_id, description=None, *, building=None,
                    unit=None, year=None, replaces=None, separate=False):
        """Submit or revise a search; conversation and call IDs come from a trusted client."""
        try:
            return self._find_report(conversation, call_id, description, building, unit,
                                     year, replaces, separate)
        except (ValueError, jobs.JobToolError):
            return _envelope(None, None, "failed", reason="The search request was invalid or not permitted.")
        except Exception as exc:
            log.error("Voice search broker failed (%s)", type(exc).__name__)
            return _envelope(None, None, "failed", reason="The search service is unavailable. Try again.")

    def _find_report(self, conversation, call_id, description, building, unit, year, replaces, separate):
        if not _identifier(conversation) or not _identifier(call_id) or type(separate) is not bool:
            raise ValueError("Invalid call identity")
        if replaces is not None and (not _identifier(replaces) or separate):
            raise ValueError("Invalid task")
        values = {"description": description, "building": building, "unit": unit, "year": year}
        for key in ("description", "building", "unit"):
            value = values[key]
            if value is not None and (not isinstance(value, str) or not value.strip() or len(value) > 200):
                raise ValueError("Invalid search text")
            if isinstance(value, str):
                values[key] = value.strip()
        if year is not None and (type(year) is not int or not 1900 <= year <= 2100):
            raise ValueError("Invalid year")
        fingerprint = hashlib.sha256(json.dumps(
            [values, replaces, separate], sort_keys=True, separators=(",", ":")
        ).encode()).hexdigest()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            call = db.execute("SELECT * FROM calls WHERE conversation=? AND call_id=?",
                              (conversation, call_id)).fetchone()
            if call:
                if call["fingerprint"] != fingerprint:
                    raise ValueError("Call ID already used for different inputs")
                task, revision = call["task"], call["revision"]
            else:
                current = None
                if replaces:
                    current = db.execute("SELECT * FROM tasks WHERE id=? AND conversation=? AND cancelled=0",
                                         (replaces, conversation)).fetchone()
                    if not current:
                        return _envelope(None, None, "needs_choice",
                                         "Which search would you like to change?")
                elif not separate:
                    current = db.execute(
                        "SELECT * FROM tasks WHERE conversation=? AND cancelled=0 ORDER BY rowid DESC LIMIT 1",
                        (conversation,),
                    ).fetchone()
                if current:
                    previous = db.execute("SELECT inputs, job_id FROM revisions WHERE task=? AND revision=?",
                                          (current["id"], current["revision"])).fetchone()
                    if not replaces and previous["job_id"]:
                        state = jobs.job_status(self.state_dir, previous["job_id"])["state"]
                        if state in ("completed", "partial", "failed", "cancelled"):
                            current = None
                    if current:
                        old = json.loads(previous["inputs"])
                        merged = {key: values[key] if values[key] is not None else old[key] for key in values}
                        task = current["id"]
                        if merged == old:
                            revision = current["revision"]
                        else:
                            revision = current["revision"] + 1
                            values = merged
                            db.execute("UPDATE tasks SET revision=? WHERE id=?", (revision, task))
                    else:
                        task = None
                else:
                    task = None
                if task is None:
                    if not values["description"]:
                        return _envelope(None, None, "needs_choice", "Which report should I find?")
                    task, revision = "t-" + uuid.uuid4().hex, 1
                    db.execute("INSERT INTO tasks(id, conversation, revision) VALUES(?,?,?)",
                               (task, conversation, revision))
                if sum(len(str(value)) + len(key) + 2 for key, value in values.items()
                       if value is not None) > 500:
                    raise ValueError("Search description is too long")
                if not db.execute("SELECT 1 FROM revisions WHERE task=? AND revision=?",
                                  (task, revision)).fetchone():
                    db.execute("INSERT INTO revisions(task, revision, inputs, request_id) VALUES(?,?,?,?)",
                               (task, revision, json.dumps(values), f"voice-{task}-r{revision}"))
                db.execute("INSERT INTO calls VALUES(?,?,?,?,?)",
                           (conversation, call_id, fingerprint, task, revision))
        return self._result(conversation, task, revision)

    def get_result(self, conversation, task, revision=None):
        try:
            if not _identifier(conversation) or not _identifier(task) or (
                revision is not None and (type(revision) is not int or revision < 1)
            ):
                raise ValueError("Invalid task")
            return self._result(conversation, task, revision)
        except (ValueError, jobs.JobToolError):
            return _envelope(None, None, "failed", reason="The requested search is unavailable.")
        except Exception as exc:
            log.error("Voice result broker failed (%s)", type(exc).__name__)
            return _envelope(None, None, "failed", reason="The search service is unavailable. Try again.")

    def _result(self, conversation, task, revision):
        with self._connect() as db:
            current = db.execute("SELECT * FROM tasks WHERE id=? AND conversation=?",
                                 (task, conversation)).fetchone()
            if not current:
                raise ValueError("Unknown task")
            revision = revision or current["revision"]
            row = db.execute("SELECT * FROM revisions WHERE task=? AND revision=?",
                             (task, revision)).fetchone()
            if not row:
                raise ValueError("Unknown revision")
            if revision != current["revision"] or current["cancelled"]:
                return _envelope(task, revision, "superseded")
            job_id = row["job_id"]
            if not job_id:
                values = json.loads(row["inputs"])
                description = " ".join(
                    [values["description"]] + [f"{key} {values[key]}" for key in ("building", "unit", "year")
                                               if values[key] is not None]
                )
                if len(description) > 500:
                    raise ValueError("Search description is too long")
                submitted = jobs.submit_call(self.state_dir, self.device, "doc_search",
                                             {"description": description, "folder": self.folder},
                                             request_id=row["request_id"])
                if not submitted.get("ok") or not submitted.get("job_id"):
                    raise jobs.JobToolError("Search could not be submitted")
                job_id = submitted["job_id"]
                db.execute("UPDATE revisions SET job_id=? WHERE task=? AND revision=?",
                           (job_id, task, revision))
            result = jobs.job_status(self.state_dir, job_id)
        with self._connect() as db:
            current = db.execute("SELECT revision, cancelled FROM tasks WHERE id=? AND conversation=?",
                                 (task, conversation)).fetchone()
            if not current or current["revision"] != revision or current["cancelled"]:
                return _envelope(task, revision, "superseded")
        state = result["state"]
        if state in ("queued", "running", "requeued", "lease_expired", "needs_input", "waiting_folder"):
            return _envelope(task, revision, "working", "I'm searching the approved folder.")
        if state not in ("completed", "partial"):
            return _envelope(task, revision, "failed", reason="The search did not complete. Please retry.")
        report = result.get("result") or {}
        outcome = report.get("outcome")
        if outcome == "ambiguous":
            return _envelope(task, revision, "needs_choice",
                             "I found several possible reports, but I can't distinguish them by voice yet.")
        if outcome == "match":
            return _envelope(task, revision, "done",
                             "I found a possible report, but the search was incomplete."
                             if state == "partial" else
                             "I found a possible report. Voice details are not available yet.")
        if outcome in ("no_match", "partial_no_match"):
            return _envelope(task, revision, "done",
                             "I didn't find a report." if outcome == "no_match" and state != "partial"
                             else "I couldn't finish searching every document.")
        return _envelope(task, revision, "failed", reason="The search returned an unrecognised result.")

    def cancel_task(self, conversation, task):
        try:
            if not _identifier(conversation) or not _identifier(task):
                raise ValueError("Invalid task")
            with self._connect() as db:
                current = db.execute("SELECT revision FROM tasks WHERE id=? AND conversation=?",
                                     (task, conversation)).fetchone()
                if not current:
                    raise ValueError("Unknown task")
                db.execute("UPDATE tasks SET cancelled=1 WHERE id=? AND conversation=?", (task, conversation))
            return _envelope(task, current["revision"], "superseded",
                             "I'll stop reporting that search.")
        except (ValueError, sqlite3.Error):
            return _envelope(None, None, "failed", reason="The requested search is unavailable.")


class BrokerHandler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(10)
        try:
            peer = self.connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
            _pid, uid, _gid = struct.unpack("3i", peer)
            if uid != self.server.voice_uid:
                raise ValueError("Unauthorized peer")
            line = self.rfile.readline(8193)
            if len(line) > 8192 or not line.endswith(b"\n"):
                raise ValueError("Invalid request")
            request = json.loads(line)
            if not isinstance(request, dict):
                raise ValueError("Invalid request")
            conversation = request.get("conversation")
            if not isinstance(conversation, str) or len(conversation) != 32:
                raise ValueError("Invalid conversation")
            if uuid.UUID(hex=conversation).hex != conversation:
                raise ValueError("Invalid conversation")
            operation = request.get("op")
            if operation == "find_report":
                allowed = {"op", "conversation", "call_id", "description", "building", "unit",
                           "year", "replaces", "separate"}
                if set(request) - allowed or "call_id" not in request:
                    raise ValueError("Invalid request")
                arguments = {key: request[key] for key in allowed - {"op", "conversation", "call_id"}
                             if key in request}
                response = self.server.broker.find_report(conversation, request["call_id"], **arguments)
            elif operation == "get_result" and set(request) == {"op", "conversation", "task"}:
                response = self.server.broker.get_result(conversation, request["task"])
            elif operation == "cancel_task" and set(request) == {"op", "conversation", "task"}:
                response = self.server.broker.cancel_task(conversation, request["task"])
            else:
                raise ValueError("Unsupported operation")
        except (ValueError, TypeError, OSError):
            response = _envelope(None, None, "failed", reason="The broker rejected the request.")
        try:
            self.wfile.write((json.dumps(response) + "\n").encode("utf-8"))
        except OSError:
            log.warning("Voice broker response could not be delivered")


class BrokerServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    address_family = getattr(socket, "AF_UNIX", None)
    daemon_threads = True

    def __init__(self, path, broker, voice_uid):
        if self.address_family is None or not hasattr(socket, "SO_PEERCRED"):
            raise RuntimeError("Unix peer credentials are unavailable")
        if type(voice_uid) is not int or voice_uid < 0:
            raise ValueError("A voice service UID is required")
        self.broker = broker
        self.voice_uid = voice_uid
        super().__init__(str(path), BrokerHandler)


class BrokerClient:
    """Trusted voice-client adapter; conversation identity is never a model argument."""

    def __init__(self, socket_path, broker_uid, conversation=None):
        if type(broker_uid) is not int or broker_uid < 0:
            raise ValueError("A broker service UID is required")
        self.socket_path = Path(socket_path)
        self.broker_uid = broker_uid
        self.conversation = conversation or uuid.uuid4().hex
        if not isinstance(self.conversation, str) or len(self.conversation) != 32:
            raise ValueError("Invalid conversation identity")
        try:
            if uuid.UUID(hex=self.conversation).hex != self.conversation:
                raise ValueError("Invalid conversation identity")
        except ValueError as exc:
            raise ValueError("Invalid conversation identity") from exc

    def _request(self, operation, **arguments):
        request = {"op": operation, "conversation": self.conversation, **arguments}
        encoded = (json.dumps(request) + "\n").encode("utf-8")
        if len(encoded) > 8192:
            return _envelope(None, None, "failed", reason="The broker request is too large.")
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.settimeout(15)
                client.connect(str(self.socket_path))
                peer = client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
                _pid, uid, _gid = struct.unpack("3i", peer)
                if uid != self.broker_uid:
                    raise ValueError("Unexpected broker peer")
                client.sendall(encoded)
                with client.makefile("rb") as stream:
                    line = stream.readline(8193)
            if len(line) > 8192 or not line.endswith(b"\n"):
                raise ValueError("Invalid response")
            result = json.loads(line)
            if not isinstance(result, dict) or set(result) != {
                "task", "revision", "status", "spoken", "choices", "reason"
            }:
                raise ValueError("Invalid response")
            return result
        except (OSError, ValueError):
            return _envelope(None, None, "failed", reason="The search service is unavailable. Try again.")

    def find_report(self, call_id, description=None, *, building=None, unit=None, year=None,
                    replaces=None, separate=False):
        return self._request("find_report", call_id=call_id, description=description,
                             building=building, unit=unit, year=year, replaces=replaces, separate=separate)

    def get_result(self, task):
        return self._request("get_result", task=task)

    def cancel_task(self, task):
        return self._request("cancel_task", task=task)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--device", required=True)
    parser.add_argument("--folder", required=True)
    parser.add_argument("--voice-uid", type=int, required=True)
    args = parser.parse_args()
    directory = args.socket.parent.stat()
    if directory.st_uid != os.getuid() or directory.st_mode & 0o007:
        raise SystemExit("Broker socket directory must belong to this user and exclude other users")
    broker = VoiceBroker(args.database, args.state_dir, args.device, args.folder)
    with BrokerServer(args.socket, broker, args.voice_uid) as server:
        os.chmod(args.socket, 0o660)
        inode = args.socket.stat().st_ino
        previous_handler = signal.getsignal(signal.SIGTERM)

        def terminate(_signal, _frame):
            raise SystemExit(0)

        signal.signal(signal.SIGTERM, terminate)
        try:
            server.serve_forever()
        finally:
            try:
                if args.socket.exists() and args.socket.stat().st_ino == inode:
                    args.socket.unlink()
            finally:
                signal.signal(signal.SIGTERM, previous_handler)


if __name__ == "__main__":
    main()
