"""Local control API for the window. Bound to 127.0.0.1 with a per-run token."""
from __future__ import annotations

import json
import logging
import mimetypes
import os
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import APP_VERSION, paths, sshtools, winutil
from .fixtures import create_sample_folder
from .jobs import azores

log = logging.getLogger("winston")

DEMO_REQUEST = {"building": "Azores", "unit": "3", "years": [2021, 2022], "root_id": "sample",
                "owner_register": "Owners register.csv"}


class App:
    """Glue between the HTTP API, the worker and the tray."""

    def __init__(self, cfg, worker):
        self.cfg, self.worker = cfg, worker
        self.token = secrets.token_urlsafe(24)
        self.window_seen = 0.0
        self.quit_requested = threading.Event()
        self.tray = None
        self.server = None
        self._scan = {}

    # ---------------------------------------------------------------- window
    def url(self):
        return f"http://127.0.0.1:{self.server.server_address[1]}/#t={self.token}"

    def show_window(self):
        if time.time() - self.window_seen < 4:
            hwnds = winutil.find_windows()
            if hwnds:
                winutil.focus_window(hwnds[0])
                self.worker.event("Window already open — brought it to the front")
                return "focused"
        winutil.launch_window(self.url())
        self.worker.event("Window opened")
        return "opened"

    # ---------------------------------------------------------------- status
    def status(self):
        self.window_seen = time.time()
        cfg = self.cfg.snapshot()
        w = self.worker
        roots = {}
        for rid, r in cfg["roots"].items():
            roots[rid] = {"label": r["label"], "path": r["path"], "available": Path(r["path"]).is_dir()}
        pi = cfg["pi"]
        jobs = w.store.list(8, source=cfg["mode"])
        return {
            "version": APP_VERSION,
            "worker": w.status(),
            "user": os.environ.get("USERNAME", ""),
            "pid": os.getpid(),
            "mode": cfg["mode"],
            "setup_complete": cfg["setup_complete"],
            "start_at_sign_in": bool(winutil.get_start_at_sign_in()),
            "roots": roots,
            "drafts_dir": cfg["drafts_dir"],
            "sender": cfg["sender"],
            "pi": {k: pi[k] for k in ("host", "port", "user", "host_key_fingerprint", "enrolled", "identity_changed")},
            "jobs": [_job_view(j) for j in jobs],
            "events": list(w.events)[-40:],
            "demo": {"link_up": w.sim.link_up, "identity_changed": w.sim.identity_changed,
                     "jobs": list(w.sim.jobs.values())} if cfg["mode"] == "demo" else None,
        }

    # --------------------------------------------------------------- actions
    def action(self, name, body):
        w, cfg = self.worker, self.cfg
        if name == "pause":
            w.pause()
        elif name == "resume":
            w.resume()
        elif name == "retry":
            w.retry_now()
        elif name == "quit":
            self.quit_requested.set()
        elif name == "show":
            return {"result": self.show_window()}
        elif name == "choose-folder":
            current = cfg.get("roots").get("sample")
            initial = str(Path(current["path"]).parent) if current else None
            p = body.get("path") if body.get("path") and os.environ.get("WINSTON_TEST_API") else \
                winutil.choose_folder("Choose the documents folder Winston may read", initial)
            if not p:
                return {"cancelled": True}
            if not Path(p).is_dir():
                return {"error": "That folder does not exist"}
            cfg.set_root("sample", Path(p).name, p)
            w.event(f"Documents folder set to “{Path(p).name}”")
            w.wake.set()
        elif name == "create-sample":
            parent = body.get("path") if body.get("path") and os.environ.get("WINSTON_TEST_API") else \
                winutil.choose_folder("Where should Winston create the synthetic sample folder?")
            if not parent:
                return {"cancelled": True}
            root = create_sample_folder(Path(parent))
            cfg.set_root("sample", root.name, str(root))
            w.event(f"Created synthetic sample folder “{root.name}” and selected it")
            w.wake.set()
        elif name == "start-at-sign-in":
            winutil.set_start_at_sign_in(bool(body.get("enabled")))
            cfg.set("start_at_sign_in", bool(body.get("enabled")))
            w.event("Start at sign-in " + ("turned on" if body.get("enabled") else "turned off"))
        elif name == "finish-setup":
            cfg.set("setup_complete", True)
        elif name == "open-drafts":
            d = Path(cfg.get("drafts_dir"))
            d.mkdir(parents=True, exist_ok=True)
            os.startfile(str(d))
        elif name == "open-result":
            job = w.store.get(body.get("job_id", ""))
            if not job or not job["result"]:
                return {"error": "No result for that job"}
            if "draft_file" not in job["result"]:
                return {"error": "This job has no draft file"}
            target = Path(job["result"]["draft_file"])
            if body.get("which") == "draft":
                os.startfile(str(target))
            else:
                winutil.reveal_in_explorer(target)
        # ------------------------------------------------ Pi enrollment (real)
        elif name == "enroll-scan":
            host, port, user = body.get("host", "").strip(), int(body.get("port") or 22), body.get("user", "").strip()
            if not host or not user:
                return {"error": "Enter the Pi address and the worker account name"}
            pub = sshtools.ensure_device_key(f"winston-device-{cfg.get('device_id')}")
            keys, err = sshtools.scan_host_keys(host, port)
            if not keys:
                return {"error": f"Could not reach the Pi to read its identity ({err or 'no answer'})",
                        "device_public_key": pub}
            self._scan = {"host": host, "port": port, "user": user, "keys": keys}
            restrict = ('restrict,command="/usr/local/lib/winston/winston-job-gate --device '
                        + cfg.get("device_id") + '" ')
            return {"fingerprints": [{"type": t, "fingerprint": f} for t, _, f in keys],
                    "device_public_key": pub, "authorized_keys_line": restrict + pub}
        elif name == "enroll-confirm":
            expected = sshtools.normalise_fingerprint(body.get("fingerprint", ""))
            s = self._scan
            if not s:
                return {"error": "Read the Pi identity first"}
            keys, _ = sshtools.scan_host_keys(s["host"], s["port"])
            match = [k for k in keys if k[2] == expected]
            if not match:
                w.event("Enrollment refused: the fingerprint you entered does not match the Pi", "warn")
                return {"error": "The fingerprint does not match what the Pi presented. Do not continue — "
                                 "check the fingerprint shown on the Pi itself."}
            t, blob, fp = match[0]
            sshtools.pin_host_key(s["host"], s["port"], t, blob)
            cfg.update_pi(host=s["host"], port=s["port"], user=s["user"], host_key_fingerprint=fp,
                          enrolled=True, identity_changed=False)
            cfg.set("mode", "pi")
            w.event(f"Enrolled Pi {s['host']} with verified host key {fp}")
            w.wake.set()
        elif name == "use-demo":
            cfg.set("mode", "demo")
            w.event("Switched to LOCAL DEMO mode (simulated Pi)")
            w.wake.set()
        # ------------------------------------------------------- demo controls
        elif name == "demo-submit":
            if cfg.get("mode") != "demo":
                return {"error": "Demo jobs are only available in demo mode"}
            jid, new = w.sim.submit("azores-unit3-2021-2022", azores.KIND, DEMO_REQUEST)
            w.event(f"[SIMULATED] Pi queued request as {jid}" if new else
                    f"[SIMULATED] Duplicate request — Pi already has it as {jid}; nothing new queued")
            w.wake.set()
            return {"job_id": jid, "new": new}
        elif name == "demo-submit-job":
            # Simulated Pi request for any registered job kind (used by the test harness).
            if cfg.get("mode") != "demo":
                return {"error": "Demo jobs are only available in demo mode"}
            from .worker import JOB_KINDS
            if body.get("kind") not in JOB_KINDS:
                return {"error": "Unknown job kind"}
            jid, new = w.sim.submit(str(body.get("request_key") or time.time()), body["kind"], body.get("params") or {})
            w.event(f"[SIMULATED] Pi queued {body['kind']} request as {jid}" if new else
                    f"[SIMULATED] Duplicate request — Pi already has it as {jid}")
            w.wake.set()
            return {"job_id": jid, "new": new}
        elif name == "demo-link":
            w.sim.link_up = bool(body.get("up"))
            w.event("[SIMULATED] Network link " + ("restored" if w.sim.link_up else "dropped"),
                    "info" if w.sim.link_up else "warn")
            if w.sim.link_up:
                w.wake.set()
        elif name == "demo-identity":
            w.sim.identity_changed = bool(body.get("changed"))
            w.event("[SIMULATED] Pi host key changed" if w.sim.identity_changed
                    else "[SIMULATED] Demo device re-enrolled with the new Pi identity")
            w.wake.set()
        elif name == "demo-redeliver":
            w.sim.redeliver(body.get("job_id", ""))
            w.event(f"[SIMULATED] Pi re-sent job {body.get('job_id')} (as if it missed the result)")
            w.wake.set()
        elif name == "demo-reset":
            w.sim.reset()
            w.store.delete_source("demo")
            w.event("[SIMULATED] Demo queue cleared (existing drafts on disk are kept)")
        else:
            return {"error": "unknown action"}
        return {"ok": True}

    # ------------------------------------------------------------------ http
    def serve(self, port=0):
        app = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _host_ok(self):
                host = self.headers.get("Host", "")
                return host in (f"127.0.0.1:{self.server.server_address[1]}", f"localhost:{self.server.server_address[1]}")

            def _send(self, code, body, ctype="application/json"):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy",
                                 "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'")
                self.end_headers()
                self.wfile.write(data)

            def _authed(self):
                return self._host_ok() and secrets.compare_digest(self.headers.get("X-Winston-Token", ""), app.token)

            def do_GET(self):
                if not self._host_ok():
                    return self._send(403, {"error": "forbidden"})
                if self.path.startswith("/api/status"):
                    if not self._authed():
                        return self._send(401, {"error": "unauthorised"})
                    return self._send(200, app.status())
                name = self.path.split("?")[0].lstrip("/") or "index.html"
                f = (paths.ui_dir() / name).resolve()
                if paths.ui_dir().resolve() not in f.parents or not f.is_file():
                    return self._send(404, {"error": "not found"})
                ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
                return self._send(200, f.read_bytes(), ctype)

            def do_POST(self):
                if not self._authed():
                    return self._send(401, {"error": "unauthorised"})
                n = int(self.headers.get("Content-Length") or 0)
                try:
                    body = json.loads(self.rfile.read(n) or b"{}")
                except ValueError:
                    body = {}
                name = self.path.split("?")[0].removeprefix("/api/")
                try:
                    return self._send(200, app.action(name, body))
                except Exception as e:
                    log.exception("action %s failed", name)
                    return self._send(500, {"error": str(e)})

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        threading.Thread(target=self.server.serve_forever, name="winston-ui-api", daemon=True).start()
        return self.server.server_address[1]


def _job_view(j):
    r = j["result"] or {}
    return {"id": j["id"], "kind": j["kind"], "status": j["status"], "step": j["step"], "message": j["message"],
            "deliveries": j["deliveries"], "reported": bool(j["reported"]), "updated": j["updated"],
            "result": {k: r.get(k) for k in ("draft_file", "combined_pdf", "recipient", "sending_mailbox", "owner",
                                             "sources_in_order", "documents_considered", "attachment", "subject",
                                             "reused_existing_output", "summary", "headline")} if r else None}
