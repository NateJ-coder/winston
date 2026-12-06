#!/usr/bin/env python3
"""Pi operator tool: submit Winston document jobs and read their status.

Standard library only. Runs as the Pi operator (never through the Windows
device key). It shares the state directory with winston_job_gate.py and uses
the gate's existing files:

  queue/<job-id>.json     the job the gate offers to the device (published here, updated by the gate)
  results/<job-id>.json   the first result the device reported (written by the gate)
  checkins/<device>.json  when the device last talked to the gate (written by the gate)

and adds two operator-only folders the gate never reads:

  devices/<device>.json   enrolled device and the approved root names it has
  requests/<hash>.json    request ID -> job ID, with a fingerprint of the payload

A new job file is written under a temporary name that the gate ignores, then
published with an exclusive hard link, so the gate never sees a half-written
request and an existing job is never overwritten.

Operations (functions and CLI):
  device-add / devices     record an enrolled device and its approved roots
  search                   queue a doc_search job; returns the job ID at once
  status                   job state, progress / question, and the recorded result
  retrieve                 queue doc_retrieve for a candidate of a finished search,
                           on the same device. The worker verifies the file on
                           Windows; the Pi receives verification metadata only.
  jobs                     list jobs

Example:
  winston_jobs.py --state-dir /var/lib/winston/jobs search --device win-abc --root work-documents \\
      --request-id genesis-coj-1 "Find the files that explain the Genesis COJ bills in 2022 and 2023."
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path

DEFAULT_STATE_DIR = "/var/lib/winston/jobs"
SEARCH_KIND = "doc_search"
RETRIEVE_KIND = "doc_retrieve"
MAX_DESCRIPTION = 500           # same limits the worker enforces (winston/jobs/documents.py)
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
TERMINAL = {"completed", "partial", "failed", "rejected"}


class JobToolError(Exception):
    """A request the operator must change (bad input, unknown device, conflicting request ID...)."""


# ---------------------------------------------------------------- files

class State:
    def __init__(self, state_dir):
        self.dir = Path(state_dir)
        for d in ("queue", "results", "checkins", "devices", "requests"):
            (self.dir / d).mkdir(parents=True, exist_ok=True)

    def path(self, folder, name):
        return self.dir / folder / f"{name}.json"

    def read(self, folder, name):
        p = self.path(folder, name)
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None

    def publish_new(self, folder, name, data) -> bool:
        """Create folder/name.json atomically. False if it already exists (never overwritten)."""
        final = self.path(folder, name)
        tmp = final.with_name(f".{name}.{uuid.uuid4().hex[:8]}.part")  # not *.json: invisible to the gate
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, indent=1))
            fh.flush()
            os.fsync(fh.fileno())
        try:
            os.link(tmp, final)
            created = True
        except FileExistsError:
            created = False
        finally:
            tmp.unlink()
        if created:
            _fsync_dir(final.parent)
        return created

    def replace(self, folder, name, data):
        """Overwrite an operator-owned file (devices/ only)."""
        final = self.path(folder, name)
        tmp = final.with_name(f".{name}.{uuid.uuid4().hex[:8]}.part")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        os.replace(tmp, final)


def _fsync_dir(d: Path):
    if os.name != "posix":
        return
    fd = os.open(d, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _name(value, what):
    if not isinstance(value, str) or not NAME_RE.match(value):
        raise JobToolError(f"Invalid {what} {value!r}: use 1-80 letters, digits, '.', '_' or '-'")
    return value


def _fingerprint(payload) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


# ---------------------------------------------------------------- devices

def add_device(state_dir, device, roots, label=""):
    """Record an enrolled device and the approved root names registered on that PC."""
    st = State(state_dir)
    _name(device, "device ID")
    roots = sorted({_name(r, "root name") for r in roots})
    if not roots:
        raise JobToolError("Give at least one approved root name (as registered on the Windows PC)")
    rec = {"device": device, "label": label, "roots": roots, "updated": time.time()}
    st.replace("devices", device, rec)
    return rec


def list_devices(state_dir):
    st = State(state_dir)
    out = []
    for f in sorted((st.dir / "devices").glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        d["last_seen"] = (st.read("checkins", d["device"]) or {}).get("seen")
        out.append(d)
    return out


def _device(st, device, root=None):
    _name(device, "device ID")
    rec = st.read("devices", device)
    if not rec:
        raise JobToolError(f"Device {device!r} is not enrolled on this Pi (add it with device-add)")
    if root is not None and root not in rec["roots"]:
        raise JobToolError(f"Root {root!r} is not approved for device {device!r} "
                           f"(approved: {', '.join(rec['roots'])})")
    return rec


# ---------------------------------------------------------------- submission

def _submit(st, request_id, device, kind, params, extra=None):
    """Create the job for request_id, or return the existing one. Returns (job_id, created)."""
    request_id = _name(request_id, "request ID") if request_id else "req-" + uuid.uuid4().hex[:16]
    payload = {"device": device, "kind": kind, "params": params}
    fp = _fingerprint(payload)
    key = hashlib.sha256(request_id.encode()).hexdigest()[:32]
    job_id = f"job-{time.strftime('%Y%m%d')}-{uuid.uuid4().hex[:10]}"
    claimed = st.publish_new("requests", key, {"request_id": request_id, "job_id": job_id, "payload_sha256": fp,
                                               "device": device, "kind": kind, "created": time.time()})
    rec = st.read("requests", key)
    if rec["request_id"] != request_id:   # practically impossible (128-bit hash prefix); refuse rather than guess
        raise JobToolError(f"Request ID {request_id!r} collides with {rec['request_id']!r}")
    if rec["payload_sha256"] != fp:
        raise JobToolError(f"Request ID {request_id!r} was already used for a different request "
                           f"(job {rec['job_id']}, {rec['kind']} on {rec['device']}). Use a new request ID.")
    job_id = rec["job_id"]
    # Publish the queue file. If an earlier attempt claimed the request but stopped before this point,
    # the retry completes it with the same job ID.
    job = {"id": job_id, "kind": kind, "params": params, "device": device, "state": "queued",
           "request_id": request_id, "submitted": time.time(), **(extra or {})}
    published = st.publish_new("queue", job_id, job)
    return {"job_id": job_id, "request_id": request_id, "created": claimed and published,
            "existing": not claimed}


def submit_search(state_dir, device, root, description, request_id=None, within=None, limit=None,
                  max_reads=None):
    """Queue a document search on one device and approved root. Returns {"job_id", "request_id", ...} at once."""
    st = State(state_dir)
    _device(st, device, root)
    if not isinstance(description, str) or not description.strip() or len(description.strip()) > MAX_DESCRIPTION:
        raise JobToolError(f"Description must be 1-{MAX_DESCRIPTION} characters")
    params = {"description": description.strip(), "folder": root}
    if within:
        if not isinstance(within, str) or len(within) > 300:
            raise JobToolError("Invalid 'within' (max 300 characters)")
        params["within"] = within
    if limit is not None:
        if not isinstance(limit, int) or not 1 <= limit <= 20:
            raise JobToolError("limit must be 1-20")
        params["limit"] = limit
    if max_reads is not None:
        if not isinstance(max_reads, int) or not 0 <= max_reads <= 1_000_000:
            raise JobToolError("max_reads must be 0-1000000")
        params["max_reads"] = max_reads
    return _submit(st, request_id, device, SEARCH_KIND, params)


def submit_retrieve(state_dir, search_job_id, pick=None, ref=None, request_id=None):
    """Queue verification of one candidate from a finished search, on the device that ran the search.

    The worker checks on Windows that the file still exists inside the approved root and still has the
    SHA-256 recorded by the search. The Pi receives that verification metadata; the file is not transferred.
    """
    st = State(state_dir)
    _name(search_job_id, "job ID")
    job = st.read("queue", search_job_id)
    if not job or job.get("kind") != SEARCH_KIND:
        raise JobToolError(f"{search_job_id} is not a document search job on this Pi")
    res = st.read("results", search_job_id)
    if not res or res.get("status") not in ("completed", "partial"):
        raise JobToolError(f"Search {search_job_id} has no usable result yet (see status)")
    candidates = (res.get("result") or {}).get("candidates") or []
    if (pick is None) == (ref is None):
        raise JobToolError("Choose exactly one of --pick N or --ref REF")
    if pick is not None:
        if not 1 <= pick <= len(candidates):
            raise JobToolError(f"--pick must be 1-{len(candidates)} for {search_job_id}")
        chosen = candidates[pick - 1]
    else:
        chosen = next((c for c in candidates if c["ref"] == ref), None)
        if not chosen:
            raise JobToolError(f"That reference is not a candidate of {search_job_id}")
    device = job["device"]
    _device(st, device)
    extra = {"source_job": search_job_id, "selected": {"path": chosen["path"], "ref": chosen["ref"]}}
    return _submit(st, request_id, device, RETRIEVE_KIND, {"ref": chosen["ref"]}, extra)


# ---------------------------------------------------------------- status

def job_status(state_dir, job_id):
    """State of one job plus, when reported, the worker's recorded result exactly as received."""
    st = State(state_dir)
    _name(job_id, "job ID")
    job = st.read("queue", job_id)
    if not job:
        raise JobToolError(f"No job {job_id} on this Pi")
    res = st.read("results", job_id)
    seen = (st.read("checkins", job.get("device") or "") or {}).get("seen")
    prog = job.get("progress") or {}
    now = time.time()
    if job["state"] == "done" and res:
        state = res.get("status") or job.get("status") or "done"
    elif job["state"] == "leased" and prog.get("status") in ("needs_input", "waiting_folder"):
        state = prog["status"]
    elif job["state"] == "leased":
        state = "running" if job.get("lease_until", 0) >= now else "lease_expired"
    elif job.get("deliveries"):
        state = "requeued"
    else:
        state = "queued"
    out = {"job_id": job_id, "kind": job["kind"], "device": job.get("device"), "state": state,
           "request_id": job.get("request_id"), "params": job["params"], "deliveries": job.get("deliveries", 0),
           "device_last_seen": seen, "progress": prog or None,
           "duplicate_reports": job.get("duplicate_reports", 0)}
    for k in ("source_job", "selected"):
        if k in job:
            out[k] = job[k]
    if res:
        out["message"] = res.get("message")
        out["result"] = res.get("result")   # unchanged: evidence, coverage, pending, ambiguity, warnings
    return out


def list_jobs(state_dir, device=None):
    st = State(state_dir)
    rows = []
    for f in sorted((st.dir / "queue").glob("*.json")):
        j = json.loads(f.read_text(encoding="utf-8"))
        if device and j.get("device") != device:
            continue
        rows.append(job_status(state_dir, j["id"]))
    rows.sort(key=lambda r: r["job_id"])
    return rows


# ---------------------------------------------------------------- text output

STATE_TEXT = {
    "queued": "Queued; the device has not collected it yet",
    "requeued": "Queued again; it will be re-offered to the device (no new work is created)",
    "running": "Collected by the device; running",
    "lease_expired": "Collected but the device has gone quiet; it will be offered again when the device reconnects",
    "needs_input": "Waiting for your answer on the PC",
    "waiting_folder": "Waiting for the approved folder to become available on the PC",
    "completed": "Completed",
    "partial": "Finished with PARTIAL coverage",
    "failed": "Failed",
    "rejected": "Rejected by the device",
}


def _ago(t):
    if not t:
        return "never"
    s = int(time.time() - t)
    return f"{s}s ago" if s < 120 else f"{s // 60} min ago" if s < 7200 else time.strftime("%Y-%m-%d %H:%M", time.localtime(t))


def render(s) -> str:
    L = [f"Job {s['job_id']}  ({s['kind']} on device {s['device']})",
         f"State: {s['state']} — {STATE_TEXT.get(s['state'], s['state'])}",
         f"Request ID: {s['request_id']}   deliveries: {s['deliveries']}   device last seen: {_ago(s['device_last_seen'])}"]
    if s.get("duplicate_reports"):
        L.append(f"Duplicate reports ignored: {s['duplicate_reports']} (first recorded result kept)")
    p = s.get("progress")
    if p and s["state"] not in TERMINAL:
        L.append(f"Last progress: {p['status']} — {p['text']} ({_ago(p['at'])})")
    if s.get("selected"):
        L.append(f"Selected from {s['source_job']}: {s['selected']['path']}")
    if s.get("message"):
        L.append(f"Worker message: {s['message']}")
    r = s.get("result")
    if not r:
        return "\n".join(L)
    if s["kind"] == SEARCH_KIND:
        L += _render_search(r)
    elif s["kind"] == RETRIEVE_KIND:
        L += _render_retrieve(r)
    else:
        L.append(json.dumps(r, indent=1))
    return "\n".join(L)


def _render_search(r):
    L = [f"Outcome: {r.get('outcome')} — {r.get('message')}"]
    c = r.get("coverage") or {}
    L.append(f"Coverage: {'COMPLETE' if c.get('complete') else 'PARTIAL'} — checked {c.get('checked')}/{c.get('eligible')}, "
             f"pending {c.get('pending')}, unreadable {c.get('unreadable')}")
    if c.get("summary"):
        L.append(f"  {c['summary']}")
    if c.get("unavailable_folders"):
        L.append(f"  Unavailable folders: {', '.join(map(str, c['unavailable_folders']))}")
    if c.get("pending"):
        L.append(f"  {c['pending']} document(s) were not read in this pass; the answer may change.")
    ws = r.get("windows_search") or {}
    if ws.get("waited_ms") is not None:
        L.append(f"Windows Search (optional, affects read order only): waited {ws['waited_ms']} ms of "
                 f"{ws.get('budget_s')} s budget; {'not used — ' + str(ws.get('state')) if ws.get('fallback') else 'used'}. "
                 f"Total search {r.get('search_ms')} ms.")
    for i, cand in enumerate(r.get("candidates") or [], 1):
        L.append(f"  [{i}] {cand['path']}  (score {cand['score']})")
        why = cand.get("why")
        for w in ([why] if isinstance(why, str) else why or []):
            L.append(f"        why: {w}")
        for cv in cand.get("caveats") or []:
            L.append(f"        caveat: {cv}")
    if r.get("distinguish"):
        L.append("Clarification needed — the top candidates differ by:")
        L += [f"  - {d}" for d in r["distinguish"]]
    for x in r.get("ruled_out") or []:
        L.append(f"  ruled out: {x.get('path', x) if isinstance(x, dict) else x}"
                 + (f" — {x.get('reason')}" if isinstance(x, dict) and x.get("reason") else ""))
    for w in r.get("warnings") or []:
        L.append(f"  warning: {w}")
    if r.get("candidates"):
        L.append("To verify one on the PC: retrieve --from-job <this job> --pick N")
    return L


def _render_retrieve(r):
    rs = r.get("retrieval_status")
    sha = r.get("sha256") or ""
    L = [f"Retrieval status: {rs} — {r.get('message')}"]
    if rs == "ok":
        L.append(f"Verified on the Windows PC: {r.get('folder')}:{r.get('path')} exists in the approved root and "
                 f"matches the searched version (sha256 {sha[:16]}…, {r.get('size')} bytes).")
    elif rs == "changed_since_search":
        L.append(f"The file on the PC has CHANGED since the search (searched sha256 {(r.get('selected_sha256') or '')[:16]}…, "
                 f"now {sha[:16]}…). Run the search again before relying on it.")
    L.append("The Pi holds verification metadata only; the file itself was not transferred.")
    return L


# ---------------------------------------------------------------- CLI

def main(argv=None):
    ap = argparse.ArgumentParser(description="Winston Pi operator: submit document jobs and read their status.")
    ap.add_argument("--state-dir", default=os.environ.get("WINSTON_STATE_DIR", DEFAULT_STATE_DIR))
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("device-add", help="record an enrolled device and its approved root names")
    a.add_argument("device")
    a.add_argument("--root", action="append", required=True, help="approved root name on that PC (repeatable)")
    a.add_argument("--label", default="")
    sub.add_parser("devices", help="list enrolled devices")

    s = sub.add_parser("search", help="queue a document search; prints the job ID")
    s.add_argument("description")
    s.add_argument("--device", required=True)
    s.add_argument("--root", required=True)
    s.add_argument("--request-id", help="reuse to retry safely; the same ID always maps to the same job")
    s.add_argument("--within")
    s.add_argument("--limit", type=int)
    s.add_argument("--max-reads", type=int)

    t = sub.add_parser("status", help="show a job's state and recorded result")
    t.add_argument("job_id")

    r = sub.add_parser("retrieve", help="verify a search candidate on the same device")
    r.add_argument("--from-job", required=True)
    g = r.add_mutually_exclusive_group(required=True)
    g.add_argument("--pick", type=int, help="candidate number shown by status")
    g.add_argument("--ref")
    r.add_argument("--request-id")

    j = sub.add_parser("jobs", help="list jobs")
    j.add_argument("--device")

    args = ap.parse_args(argv)
    sd = args.state_dir
    try:
        if args.cmd == "device-add":
            out = add_device(sd, args.device, args.root, args.label)
            text = f"Device {out['device']} approved roots: {', '.join(out['roots'])}"
        elif args.cmd == "devices":
            out = list_devices(sd)
            text = "\n".join(f"{d['device']}  roots: {', '.join(d['roots'])}  last seen: {_ago(d['last_seen'])}"
                             for d in out) or "No devices."
        elif args.cmd == "search":
            out = submit_search(sd, args.device, args.root, args.description, args.request_id, args.within,
                                args.limit, args.max_reads)
            text = _submitted(out)
        elif args.cmd == "retrieve":
            out = submit_retrieve(sd, args.from_job, args.pick, args.ref, args.request_id)
            text = _submitted(out) + "\nThe worker verifies the file on Windows; the Pi will receive metadata only."
        elif args.cmd == "status":
            out = job_status(sd, args.job_id)
            text = render(out)
        else:
            out = list_jobs(sd, args.device)
            text = "\n".join(f"{x['job_id']}  {x['kind']:<12} {x['state']:<14} {x['device']}" for x in out) or "No jobs."
    except JobToolError as e:
        if args.json:
            print(json.dumps({"ok": False, "error": str(e)}))
        else:
            print(f"error: {e}", file=sys.stderr)
        return 2
    print(json.dumps(out, indent=1) if args.json else text)
    return 0


def _submitted(out):
    how = "existing job returned (same request ID and payload)" if out["existing"] else "queued"
    return f"{out['job_id']}\n{how}; request ID {out['request_id']}"


if __name__ == "__main__":
    sys.exit(main())
