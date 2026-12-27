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
  path-search              queue a filepath_search against an approved root
  index-status             queue a file_index_status job for a device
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
PATH_SEARCH_KIND = "filepath_search"
INDEX_STATUS_KIND = "file_index_status"
OPEN_FILE_KIND = "screen_open_file"
EDIT_COPY_KIND = "file_edit_copy"
SUMMARY_NOTE_KIND = "screen_summary_note"
OCR_KIND = "file_ocr"
OBSERVE_KIND = "screen_observe"
WATCH_KIND = "screen_watch"
DESCRIBE_KIND = "screen_describe_latest"
POINT_KIND = "screen_point"
TROUBLESHOOT_KIND = "troubleshoot"
MAX_DESCRIPTION = 500           # same limits the worker enforces (winston/jobs/documents.py)
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
TERMINAL = {"completed", "partial", "failed", "rejected", "cancelled"}   # cancelled: stopped at the desk
CATALOG_VERSION = "winston-release-2026-12-24.1"
RELEASE_TOOLS = {
    "doc_search": {"kind": SEARCH_KIND, "access": "read", "approval": "none",
                   "inputs": {"description": ("text", True), "folder": ("text", True),
                              "within": ("text", False), "limit": ("number", False),
                              "max_reads": ("number", False)}},
    "doc_retrieve": {"kind": RETRIEVE_KIND, "access": "read", "approval": "none",
                     "inputs": {"from_job": ("text", True), "pick": ("number", False),
                                "ref": ("text", False)}},
    "filepath_search": {"kind": PATH_SEARCH_KIND, "access": "read", "approval": "none",
                        "inputs": {"query": ("text", True), "folder": ("text", True),
                                   "limit": ("number", False)}},
    "file_index_status": {"kind": INDEX_STATUS_KIND, "access": "read", "approval": "none",
                          "inputs": {}},
    "screen_open_file": {"kind": OPEN_FILE_KIND, "access": "create", "approval": "ask",
                         "inputs": {"ref": ("text", True), "screen": ("number", False)}},
    "file_edit_copy": {"kind": EDIT_COPY_KIND, "access": "create", "approval": "ask",
                       "inputs": {"ref": ("text", True), "name": ("text", True),
                                  "changes": ("list", True)}},
    "screen_summary_note": {"kind": SUMMARY_NOTE_KIND, "access": "create", "approval": "none",
                            "inputs": {"title": ("text", True), "body": ("text", True),
                                       "sources": ("list", False)}},
    "file_ocr": {"kind": OCR_KIND, "access": "read", "approval": "ask",
                 "inputs": {"ref": ("text", True)}},
    "screen_observe": {"kind": OBSERVE_KIND, "access": "read", "approval": "ask",
                       "inputs": {"question": ("text", True), "display": ("number", False),
                                  "foreground": ("yes/no", False)}},
    "screen_watch": {"kind": WATCH_KIND, "access": "read", "approval": "ask",
                     "inputs": {"question": ("text", True), "duration": ("number", False),
                                "interval": ("number", False)}},
    "screen_describe_latest": {"kind": DESCRIBE_KIND, "access": "read", "approval": "ask",
                               "inputs": {"question": ("text", False)}},
    "screen_point": {"kind": POINT_KIND, "access": "read", "approval": "ask",
                     "inputs": {"question": ("text", True)}},
    "troubleshoot": {"kind": TROUBLESHOOT_KIND, "access": "read", "approval": "ask",
                     "inputs": {"symptom": ("text", True), "goal": ("text", False),
                                "app": ("text", False), "service": ("text", False),
                                "bandwidth_url": ("text", False)}},
    "azores_financials_draft": {"kind": "azores_financials_draft", "access": "create", "approval": "none",
                                "inputs": {"building": ("text", True), "unit": ("text", True),
                                           "years": ("list", True), "root_id": ("text", True),
                                           "owner_register": ("text", False)}},
    "email_write": {"kind": "email_write", "access": "create", "approval": "none",
                    "inputs": {"to": ("text", True), "message": ("text", True), "subject": ("text", False)}},
}
UNAVAILABLE_TOOLS = {
    "context_create": "proposed", "find_case": "offline", "case_history": "offline",
    "case_todo": "offline", "job_correct": "offline", "document_create": "offline",
    "document_edit": "offline", "workbook_create": "offline", "workbook_edit": "offline",
    "pdf_merge": "offline", "file_job": "proposed", "filing": "proposed",
    "task_add": "offline", "task_status": "offline", "task_due": "offline",
    "task_pin": "offline", "daily_brief": "offline", "reminders": "proposed",
    "calendar": "proposed", "calendar_add": "proposed", "mail_saved": "offline",
    "contact_find": "offline", "draft_create": "offline", "draft_revise": "offline",
    "draft_approve": "offline", "draft_discard": "offline", "outlook_read": "proposed",
    "outlook_draft": "proposed", "away_mode": "proposed", "phone_calls": "idea",
    "lookup": "proposed", "pc_repair": "proposed",
    "pi_check": "proposed", "screen_select": "idea", "conversation": "proposed",
    "voice": "proposed", "setup_chat": "idea",
}
RELEASE_TOOLS["microsoft365_check_one"] = {
    "kind": "microsoft365_check_one", "access": "read", "approval": "none",
    "inputs": {"mailbox": ("text", True)},
}
RELEASE_TOOLS["browser_task"] = {
    "kind": "browser_task", "access": "change", "approval": "ask",
    "inputs": {"site": ("text", True), "task": ("text", True), "route": ("text", False), "details": ("list", False),
               "address": ("text", False)},           # a website he has not used with Winston before; always the finger itself
}
RELEASE_TOOLS["pc_check"] = {"kind": "pc_check", "access": "read", "approval": "none", "inputs": {"what": ("text", True)}}
RELEASE_TOOLS["print_file"] = {"kind": "print_file", "access": "create", "approval": "none", "inputs": {"query": ("text", True), "everything": ("yes/no", False)}}
# His yes to something a tool from the sandbox wants (winston_workshop.py). Nothing but that yes comes back.
RELEASE_TOOLS["workshop_allow"] = {
    "kind": "workshop_allow", "access": "note", "approval": "ask",
    "inputs": {"action": ("text", True), "tool": ("text", True), "does": ("text", True), "reaches": ("list", True), "reason": ("text", True), "version": ("text", True)},
}
RELEASE_TOOLS["preference_change"] = {
    "kind": "preference_change", "access": "note", "approval": "none",
    "inputs": {"request": ("text", True)},
}
RELEASE_TOOLS["outlook_confirmed_send"] = {
    "kind": "outlook_confirmed_send", "access": "contact", "approval": "ask",
    "inputs": {
        "from_job": ("text", True), "mailbox": ("text", True), "to": ("list", True),
        "cc": ("list", False), "bcc": ("list", False), "subject": ("text", True),
        "body": ("text", True), "attachments": ("list", True),
    },
}


class JobToolError(Exception):
    """A request the operator must change (bad input, unknown device, conflicting request ID...)."""


# ---------------------------------------------------------------- files

class State:
    def __init__(self, state_dir):
        self.dir = Path(state_dir)
        for d in (
            "queue", "results", "checkins", "devices", "requests", "replies",
            "audit", "approvals",
        ):
            (self.dir / d).mkdir(parents=True, exist_ok=True)

    def path(self, folder, name):
        return self.dir / folder / f"{name}.json"

    def read(self, folder, name):
        p = self.path(folder, name)
        for attempt in range(20):
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return None
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.05)

    def publish_reply(self, job_id, reply):
        folder = self.dir / "replies"
        folder.mkdir(parents=True, exist_ok=True)
        final = folder / f"{job_id}.json"
        tmp = final.with_name(f".{job_id}.{uuid.uuid4().hex[:8]}.part")
        tmp.write_text(json.dumps(reply, indent=1), encoding="utf-8")
        os.replace(tmp, final)
        _fsync_dir(folder)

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


def knowledge_module():
    # In a Pi deployment the guide and its catalog sit beside the dispatcher.
    # In a source checkout reuse the Windows companion's packaged guide directly.
    try:
        import capabilityguide
    except ModuleNotFoundError as error:
        if error.name != "capabilityguide":
            raise
        source = Path(__file__).resolve().parents[1] / "Winston" / "winston"
        if not (source / "capabilityguide.py").is_file():
            raise JobToolError("Install the capability guide and coverage.json beside winston_jobs.py.")
        sys.path.insert(0, str(source))
        import capabilityguide
    return capabilityguide


def discover_tools(state_dir, device):
    """Describe only the release capabilities callable by this enrolled worker."""
    rec = _device(State(state_dir), device)
    return {
        "catalog_version": CATALOG_VERSION,
        "target_device": device,
        "label": rec.get("label", ""),
        "roots": rec["roots"],
        "tools": [
            {
                "name": name,
                "kind": item["kind"],
                "access": item["access"],
                "approval": item["approval"],
                "inputs": {
                    key: {"type": value_type, "required": required}
                    for key, (value_type, required) in item["inputs"].items()
                },
            }
            for name, item in RELEASE_TOOLS.items()
        ],
    }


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
    identity_params = dict(params)
    permission = identity_params.get("_permission")
    if isinstance(permission, dict):
        identity_params["_permission"] = {
            key: value for key, value in permission.items()
            if key not in ("issued_at", "expires_at")
        }
    payload = {"device": device, "kind": kind, "params": identity_params}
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


def _check_call_inputs(tool_name, values):
    spec = RELEASE_TOOLS[tool_name]["inputs"]
    if not isinstance(values, dict):
        raise JobToolError("inputs must be an object")
    unknown = sorted(set(values) - set(spec))
    missing = sorted(key for key, (_, required) in spec.items() if required and key not in values)
    if unknown or missing:
        errors = []
        if unknown:
            errors.append("unknown: " + ", ".join(unknown))
        if missing:
            errors.append("missing: " + ", ".join(missing))
        raise JobToolError(f"{tool_name}: " + "; ".join(errors))
    type_map = {"text": str, "number": (int, float), "list": list, "yes/no": bool}
    for key, value in values.items():
        expected = spec[key][0]
        if not isinstance(value, type_map[expected]) or (
            expected == "number" and isinstance(value, bool)
        ):
            raise JobToolError(f"{tool_name}: '{key}' must be {expected}")
    return dict(values)


def _permission_payload(tool_name, device, inputs, *, approval_id, approval_version=1):
    scope = hashlib.sha256(json.dumps(
        {"device": device, "tool": tool_name, "inputs": inputs},
        sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")).hexdigest()
    now = time.time()
    lifetime = 60 if tool_name in QUICK else 600       # from his yes to the PC starting on it
    return {
        "rule": RELEASE_TOOLS[tool_name]["approval"],
        "approved": True,
        "version": approval_version,
        "approval_id": approval_id,
        "scope_sha256": scope,
        "source": "trusted_local_operator",
        "issued_at": now,
        "expires_at": now + lifetime,
    }


QUICK = {"screen_open_file", "screen_observe", "screen_watch", "screen_describe_latest", "screen_point", "file_ocr"}


def submit_email(state_dir, device, words, channel, at, *, to="", subject="", message="", from_job="", request_id=None):
    """An email he asked for himself. `words` are exactly what he said, newest first, and travel with the job: his "send" is
    the only thing that lets the PC send it, and the PC reads them again itself. Only two callers may use this, both of which know
    it is him: the job gate for his own PC, and the WhatsApp gateway after checking the sender. submit_call can only ever draft."""
    st = State(state_dir)
    _device(st, device)
    if from_job:
        if not st.read("queue", _name(from_job, "job ID")):
            raise JobToolError("I can't find that draft any more. Please ask me to write it again.")
        params = {"from_job": from_job}
    else:
        params = {key: value.strip() for key, value in (("to", to), ("subject", subject), ("message", message)) if value.strip()}
        if set(params) < {"to", "message"} or len(message) > 5000 or len(to) > 500 or len(subject) > 200:
            raise JobToolError("Say who the email is for and what it should say")
    params["_consent"] = {"channel": channel, "words": [str(w)[:4000] for w in words], "at": at}
    return _submit(st, request_id, device, "email_write", params, {"catalog_version": CATALOG_VERSION, "tool": "email_write", "approval_version": 0})


def submit_call(state_dir, device, tool_name, inputs, *, request_id=None,
                approved=False, approval_version=1):
    """Submit one registered capability through the controlled, model-facing entry point."""
    if tool_name in UNAVAILABLE_TOOLS:
        return {
            "ok": False, "state": "unavailable", "tool": tool_name,
            "catalog_status": UNAVAILABLE_TOOLS[tool_name],
            "message": f"{tool_name} is registered but not enabled in this release candidate",
        }
    if tool_name not in RELEASE_TOOLS:
        return {
            "ok": False, "state": "unavailable", "tool": tool_name,
            "catalog_status": "unregistered",
            "message": "This capability is not registered",
        }
    st = State(state_dir)
    _device(st, device)
    values = _check_call_inputs(tool_name, inputs)
    spec = RELEASE_TOOLS[tool_name]
    if approved:
        raise JobToolError(
            "A caller cannot grant permission. Submit the proposal, then confirm it "
            "from Winston's authenticated local UI."
        )
    if spec["approval"] == "ask" and approval_version != 1:
        raise JobToolError("Approval version 1 is required for this candidate")

    if tool_name == "doc_search":
        params = {"description": values["description"], "folder": values["folder"]}
        for key in ("within", "limit", "max_reads"):
            if key in values:
                params[key] = values[key]
    elif tool_name == "doc_retrieve":
        if (("pick" in values) == ("ref" in values)):
            raise JobToolError("doc_retrieve needs exactly one of pick or ref")
        job = submit_retrieve(
            state_dir, values["from_job"], values.get("pick"), values.get("ref"), request_id
        )
        return job | {"ok": True, "tool": tool_name, "catalog_version": CATALOG_VERSION}
    elif tool_name == "filepath_search":
        params = {"query": values["query"], "folder": values["folder"]}
        if "limit" in values:
            params["limit"] = values["limit"]
    elif tool_name in ("file_edit_copy", "screen_summary_note"):
        params = dict(values)
        if tool_name == "screen_summary_note":
            params["sources"] = values.get("sources", [])
    elif tool_name == "screen_observe":
        params = dict(values)
        params.setdefault("display", 0)
        params.setdefault("foreground", False)
    elif tool_name == "screen_watch":
        params = dict(values)
        params.setdefault("duration", 10)
        params.setdefault("interval", 1)
    elif tool_name == "screen_describe_latest":
        params = dict(values)
    elif tool_name == "troubleshoot":
        params = {"symptom": values["symptom"], "device": device}
        params.update({key: values[key] for key in ("goal", "app", "service", "bandwidth_url")
                       if key in values})
    elif tool_name == "file_index_status":
        params = {}
    elif tool_name == "email_write":
        params = dict(values)
        if not values["to"].strip() or not values["message"].strip() or len(values["message"]) > 5000 or len(values["to"]) > 500:
            raise JobToolError("Say who the email is for and what it should say")
    elif tool_name == "azores_financials_draft":
        params = dict(values)
        root = values["root_id"]
        _device(st, device, root)
        if not values["years"] or any(
            not isinstance(year, int) or isinstance(year, bool) for year in values["years"]
        ):
            raise JobToolError("azores_financials_draft: 'years' must contain integer years")
    else:
        params = dict(values)
    root = params.get("folder") or params.get("root_id")
    if root is not None:
        _device(st, device, root)
    if spec["approval"] == "ask":
        request_id = _name(request_id, "request ID") if request_id else "req-" + uuid.uuid4().hex[:16]
        key = hashlib.sha256(request_id.encode()).hexdigest()[:32]
        approval_id = "approval-" + key[:16]
        scope = hashlib.sha256(json.dumps(
            {"device": device, "tool": tool_name, "inputs": params},
            sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")).hexdigest()
        proposal = {
            "id": approval_id, "request_id": request_id, "device": device,
            "tool": tool_name, "kind": spec["kind"], "params": params,
            "scope_sha256": scope, "state": "pending", "created": time.time(),
            "catalog_version": CATALOG_VERSION,
            "expires_at": time.time() + (60 if tool_name in QUICK else 600),
        }
        created = st.publish_new("approvals", approval_id, proposal)
        existing = st.read("approvals", approval_id)
        immutable = ("request_id", "device", "tool", "kind", "params", "scope_sha256")
        if not created and any(existing.get(k) != proposal.get(k) for k in immutable):
            raise JobToolError(
                f"Request ID {request_id!r} was already proposed with different inputs"
            )
        if existing.get("state") == "approved" and existing.get("job_id"):
            submitted = st.read("queue", existing["job_id"])
            return {
                "ok": True,
                "state": "approved",
                "job_id": existing["job_id"],
                "request_id": existing["request_id"],
                "approval_id": existing["id"],
                "device": existing["device"],
                "tool": existing["tool"],
                "created": False,
                "existing": True,
                "catalog_version": CATALOG_VERSION,
                "message": "Exact action was already approved and queued.",
                **({"queue_state": submitted.get("state")} if submitted else {}),
            }
        return {
            "ok": True,
            "state": existing["state"],
            "approval_id": approval_id,
            "request_id": request_id,
            "device": device,
            "tool": tool_name,
            "scope_sha256": scope,
            "action": {"kind": spec["kind"], "inputs": params},
            "existing": not created,
            "message": "Exact action proposed. Open Winston's local approval prompt.",
        }
    submitted = _submit(
        st, request_id, device, spec["kind"], params,
        {"catalog_version": CATALOG_VERSION, "tool": tool_name, "approval_version": 0},
    )
    return submitted | {
        "ok": True, "tool": tool_name, "catalog_version": CATALOG_VERSION,
        "approval": {"rule": "none", "version": 0},
    }


def apply_trusted_approval(state_dir, approval_id, device, phone=None):
    """Release one pending proposal only from the restricted gate's trusted UI path, or from his phone.

    `phone` is the signature his fingerprint made when he opened the phone page. The PC checks it again by itself."""
    st = State(state_dir)
    approval_id = _name(approval_id, "approval ID")
    proposal = st.read("approvals", approval_id)
    if not proposal:
        raise JobToolError("Unknown pending approval")
    if proposal.get("device") != device:
        raise JobToolError("This approval belongs to another device")
    if proposal.get("state") in ("approved", "offered"):
        if proposal.get("state") == "offered":
            proposal["state"] = "pending"
    if proposal.get("state") == "approved":
        return proposal | {"existing": True, "ok": True}
    if proposal.get("state") != "pending":
        raise JobToolError(f"Approval is {proposal.get('state')}")
    expires_at = float(proposal.get("expires_at") or proposal.get("created", 0))
    if expires_at <= time.time():
        proposal.update(state="expired", expired=time.time())
        st.replace("approvals", approval_id, proposal)
        raise JobToolError("This approval proposal expired; submit the exact request again")
    permission = _permission_payload(
        proposal["tool"], device, proposal["params"],
        approval_id=approval_id, approval_version=1,
    )
    if permission["scope_sha256"] != proposal["scope_sha256"]:
        raise JobToolError("The proposed inputs changed before confirmation")
    if phone:
        permission["phone"] = phone
    params = dict(proposal["params"])
    params["_permission"] = permission
    submitted = _submit(
        st, proposal["request_id"], device, proposal["kind"], params,
        {
            "catalog_version": proposal.get("catalog_version", CATALOG_VERSION),
            "tool": proposal["tool"], "approval_version": 1,
            "approval_id": approval_id,
        },
    )
    proposal.update(
        state="approved", approved=time.time(), job_id=submitted["job_id"],
        expires_at=permission["expires_at"],
    )
    st.replace("approvals", approval_id, proposal)
    return submitted | {
        "ok": True, "approval_id": approval_id, "existing": False,
        "state": "approved",
    }


def decide_approval(state_dir, approval_id, device, decision):
    st = State(state_dir)
    approval_id = _name(approval_id, "approval ID")
    if decision not in ("declined", "withdrawn"):
        raise JobToolError("Approval decision must be declined or withdrawn")
    proposal = st.read("approvals", approval_id)
    if not proposal or proposal.get("device") != device:
        raise JobToolError("Unknown approval for this device")
    if proposal.get("state") == "approved":
        return {"ok": True, "existing": True, "state": "approved",
                "approval_id": approval_id}
    if proposal.get("state") in ("declined", "withdrawn", "expired"):
        return {"ok": True, "existing": True, "state": proposal["state"],
                "approval_id": approval_id}
    proposal.update(state=decision, decided_at=time.time())
    st.replace("approvals", approval_id, proposal)
    return {"ok": True, "state": decision, "approval_id": approval_id}


def approval_status(state_dir, approval_id, device):
    st = State(state_dir)
    approval_id = _name(approval_id, "approval ID")
    proposal = st.read("approvals", approval_id)
    if not proposal or proposal.get("device") != device:
        raise JobToolError("Unknown approval for this device")
    return {
        "ok": True, "approval_id": approval_id, "state": proposal["state"],
        "job_id": proposal.get("job_id"),
    }


def respond(state_dir, job_id, *, reply=None, action=None, reply_id=None):
    """Resume or cancel one interactive job using its immutable reply stream."""
    return answer_troubleshoot(
        state_dir, job_id, reply=reply, action=action, reply_id=reply_id
    )


def link_audit(state_dir, job_id, case_id, *, action_id="", record_id=""):
    """Attach one immutable job-to-case/audit link without copying case facts."""
    st = State(state_dir)
    _name(job_id, "job ID")
    if not st.read("queue", job_id):
        raise JobToolError(f"No job {job_id} on this Pi")
    if not isinstance(case_id, str) or not case_id.strip() or len(case_id) > 200:
        raise JobToolError("Give a case ID of at most 200 characters")
    for label, value in (("action ID", action_id), ("audit record ID", record_id)):
        if value and (not isinstance(value, str) or len(value) > 200):
            raise JobToolError(f"Invalid {label}")
    link = {
        "job_id": job_id,
        "case_id": case_id.strip(),
        "action_id": action_id or None,
        "audit_record_id": record_id or None,
        "linked_at": time.time(),
    }
    created = st.publish_new("audit", job_id, link)
    existing = st.read("audit", job_id)
    immutable = ("job_id", "case_id", "action_id", "audit_record_id")
    if created is False and any(existing.get(key) != link.get(key) for key in immutable):
        raise JobToolError(f"Job {job_id} is already linked to different case/audit records")
    return existing | {"existing": not created}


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


def submit_path_search(state_dir, device, root, query, request_id=None, limit=None):
    """Queue a search of the device's approved-root file catalog."""
    st = State(state_dir)
    _device(st, device, root)
    if not isinstance(query, str) or not query.strip() or len(query.strip()) > 500:
        raise JobToolError("Give a non-empty file question of at most 500 characters")
    params = {"query": query.strip(), "folder": root}
    if limit is not None:
        if not isinstance(limit, int) or not 1 <= limit <= 100:
            raise JobToolError("limit must be 1-100")
        params["limit"] = limit
    return _submit(st, request_id, device, PATH_SEARCH_KIND, params)


def submit_index_status(state_dir, device, request_id=None):
    """Queue an approved-root file catalog status summary."""
    st = State(state_dir)
    _device(st, device)
    return _submit(st, request_id, device, INDEX_STATUS_KIND, {})


def submit_open_file(state_dir, device, ref, request_id=None, screen=None):
    st = State(state_dir)
    _device(st, device)
    if not isinstance(ref, str) or not ref.strip():
        raise JobToolError("Give a verified file reference")
    if screen is not None and (not isinstance(screen, int) or not 1 <= screen <= 16):
        raise JobToolError("screen must be display 1-16")
    params = {"ref": ref.strip()}
    if screen is not None:
        params["screen"] = screen
    return _submit(st, request_id, device, OPEN_FILE_KIND, params)


def submit_edit_copy(state_dir, device, ref, name, changes, request_id=None):
    st = State(state_dir)
    _device(st, device)
    if not isinstance(ref, str) or not isinstance(name, str) or not isinstance(changes, list):
        raise JobToolError("Expected ref, name and a changes list")
    return _submit(st, request_id, device, EDIT_COPY_KIND,
                   {"ref": ref, "name": name, "changes": changes})


def submit_summary_note(state_dir, device, title, body, sources=None, request_id=None):
    st = State(state_dir)
    _device(st, device)
    if not isinstance(title, str) or not title.strip() or not isinstance(body, str) or not body.strip():
        raise JobToolError("Give a title and summary body")
    if sources is None:
        sources = []
    if not isinstance(sources, list) or any(not isinstance(x, str) for x in sources):
        raise JobToolError("sources must be a list of verified references")
    return _submit(st, request_id, device, SUMMARY_NOTE_KIND,
                   {"title": title.strip(), "body": body.strip(), "sources": sources})


def submit_ocr(state_dir, device, ref, request_id=None):
    st = State(state_dir)
    _device(st, device)
    if not isinstance(ref, str) or not ref.strip():
        raise JobToolError("Give a verified file reference")
    return _submit(st, request_id, device, OCR_KIND, {"ref": ref.strip()})


def submit_observe(state_dir, device, question, display=0, request_id=None, foreground=False):
    st = State(state_dir)
    _device(st, device)
    if not isinstance(question, str) or not question.strip():
        raise JobToolError("Give a screen question")
    if not isinstance(display, int) or not 0 <= display <= 16:
        raise JobToolError("Display must be 0-16")
    return _submit(st, request_id, device, OBSERVE_KIND,
                   {"question": question.strip(), "display": display, "foreground": bool(foreground)})


def submit_watch(state_dir, device, question, duration=10, interval=1, request_id=None):
    st = State(state_dir)
    _device(st, device)
    if not isinstance(question, str) or not question.strip():
        raise JobToolError("Give the interaction to watch")
    if not isinstance(duration, (int, float)) or not 1 <= duration <= 30:
        raise JobToolError("duration must be 1-30 seconds")
    if not isinstance(interval, (int, float)) or not 0.5 <= interval <= 5:
        raise JobToolError("interval must be 0.5-5 seconds")
    return _submit(st, request_id, device, WATCH_KIND,
                   {"question": question.strip(), "duration": duration, "interval": interval})


def submit_describe_latest(state_dir, device, question=None, request_id=None):
    st = State(state_dir)
    _device(st, device)
    params = {}
    if question is not None:
        if not isinstance(question, str) or not question.strip():
            raise JobToolError("Give a screen question")
        params["question"] = question.strip()
    return _submit(st, request_id, device, DESCRIBE_KIND, params)


def submit_troubleshoot(state_dir, device, symptom, *, goal="", app="", service="",
                        bandwidth_url="", request_id=None):
    st = State(state_dir)
    rec = _device(st, device)
    if not isinstance(symptom, str) or not symptom.strip() or len(symptom) > 1000:
        raise JobToolError("Give a symptom of 1-1000 characters")
    params = {"symptom": symptom.strip(), "device": device}
    for name, value in (
        ("goal", goal), ("app", app), ("service", service),
        ("bandwidth_url", bandwidth_url),
    ):
        if value:
            if not isinstance(value, str) or len(value) > 500:
                raise JobToolError(f"Invalid {name}")
            params[name] = value.strip()
    submitted = _submit(st, request_id, device, TROUBLESHOOT_KIND, params)
    seen = (st.read("checkins", device) or {}).get("seen")
    submitted["device_last_seen"] = seen
    submitted["pc_offline"] = not seen or time.time() - seen > 75
    if submitted["pc_offline"]:
        submitted["pi_can_establish"] = (
            "The Pi operator can record the request and its own health, but cannot inspect "
            "the Windows PC while its worker is disconnected."
        )
    return submitted


def answer_troubleshoot(state_dir, job_id, reply=None, action=None, reply_id=None):
    st = State(state_dir)
    _name(job_id, "job ID")
    job = st.read("queue", job_id)
    if not job or job.get("kind") != TROUBLESHOOT_KIND:
        raise JobToolError("That is not a troubleshooting job")
    if job.get("state") == "done":
        raise JobToolError("This troubleshooting job has already finished")
    if (reply is None) == (action is None):
        raise JobToolError("Choose exactly one reply or action")
    reply_id = _name(reply_id, "reply ID") if reply_id else "reply-" + uuid.uuid4().hex[:16]
    existing = st.read("replies", job_id)
    if existing and existing.get("id") == reply_id:
        return {"job_id": job_id, "reply_id": reply_id, "existing": True}
    if existing and job.get("acknowledged_reply_id") != existing.get("id"):
        raise JobToolError(
            f"Reply {existing.get('id')} is still pending delivery. Check job status before sending another reply."
        )
    payload = {
        "id": reply_id, "job_id": job_id, "device": job.get("device"),
        "reply": reply.strip() if isinstance(reply, str) else None,
        "action": action.strip() if isinstance(action, str) else None,
        "created": time.time(),
    }
    st.publish_reply(job_id, payload)
    return {"job_id": job_id, "reply_id": reply_id, "existing": False}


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
    if job["state"] == "done":
        state = (res or {}).get("status") or job.get("status") or "done"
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
           "duplicate_reports": job.get("duplicate_reports", 0),
           "catalog_version": job.get("catalog_version"), "tool": job.get("tool"),
           "approval_version": job.get("approval_version", 0)}
    audit = st.read("audit", job_id)
    if audit:
        out["case_audit"] = audit
    for k in ("source_job", "selected", "stop_requested"):
        if k in job:
            out[k] = job[k]
    if res:
        out["message"] = res.get("message")
        out["result"] = res.get("result")   # unchanged: evidence, coverage, pending, ambiguity, warnings
    return out


def withdraw_job(state_dir, job_id) -> bool:
    """Drop a job the PC has never collected. False when the PC already has it, or it is finished."""
    st = State(state_dir)
    job = st.read("queue", _name(job_id, "job ID"))
    if not job or job.get("state") != "queued" or job.get("deliveries"):
        return False
    st.replace("queue", job_id, job | {"state": "done", "status": "cancelled", "withdrawn": time.time()})
    return (st.read("queue", job_id) or {}).get("state") == "done"     # the PC may have taken it just then


def request_stop(state_dir, job_id, how: str = "whatsapp") -> str:
    """Stop a job from away from the desk. "withdrawn": it never reached the PC. "asked": the PC has it; the
    request is written on the job, so the gate answers the job's next progress report with stop (as it does for
    a head tap), and a job the PC would be handed again (after sleep, or when a reply arrives) is cancelled
    instead. "finished": nothing to stop. "unknown": no such job."""
    st = State(state_dir)
    job = st.read("queue", _name(job_id, "job ID"))
    if not job:
        return "unknown"
    if job.get("state") == "done":
        return "finished"
    if withdraw_job(state_dir, job_id):
        return "withdrawn"
    job = st.read("queue", job_id) or job                      # the gate may have leased it just now
    st.replace("queue", job_id, job | {"stop_requested": how, "stop_asked_at": time.time()})
    return "asked"


def device_last_seen(state_dir, device):
    """When the PC last spoke to this Pi, or None."""
    return (State(state_dir).read("checkins", _name(device, "device ID")) or {}).get("seen")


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
    "cancelled": "Stopped at the desk",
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
    elif s["kind"] == TROUBLESHOOT_KIND:
        L += _render_troubleshoot(r)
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


def _render_troubleshoot(r):
    lines = [
        f"Troubleshooting: {r.get('status')} — {r.get('outcome') or 'in progress'}",
        f"Original task: {r.get('goal') or '(not supplied)'}",
        f"Symptom: {r.get('symptom') or '(not supplied)'}",
    ]
    observed = r.get("observed") or []
    if observed:
        lines.append("Findings:")
        for item in observed[-8:]:
            if "finding" in item:
                lines.append(f"  - {item['finding']}")
            elif item.get("visible_text"):
                lines.append(f"  - Observed on screen: {item['visible_text'][:180]}")
            elif item.get("unavailable"):
                lines.append(f"  - Unavailable: {item['unavailable']} — {item.get('reason')}")
    possible = r.get("possible_explanations") or []
    if possible:
        lines.append("Possible explanation(s), not established faults:")
        for item in possible:
            lines.append(f"  - {item.get('explanation')} (based on {item.get('basis')})")
    attempts = r.get("checks_attempted") or []
    if attempts:
        lines.append("Checks attempted: " + ", ".join(
            str(item.get("check", "check")) for item in attempts
        ))
    needed = r.get("evidence_needed") or []
    if needed:
        lines.append("Still needed: " + "; ".join(needed))
    return lines


# ---------------------------------------------------------------- CLI

def main(argv=None):
    ap = argparse.ArgumentParser(description="Winston Pi operator: submit document jobs and read their status.")
    ap.add_argument("--state-dir", default=os.environ.get("WINSTON_STATE_DIR", DEFAULT_STATE_DIR))
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    sub = ap.add_subparsers(dest="cmd", required=True)

    discover = sub.add_parser("discover", help="list enabled release tools for one enrolled worker")
    discover.add_argument("--device", required=True)
    guide = sub.add_parser("guide", help="read capability knowledge without running a job")
    guide.add_argument("--device", required=True)
    guide.add_argument("question", nargs="?")

    call = sub.add_parser("call", help="submit one typed registered release capability")
    call.add_argument("tool")
    call.add_argument("--device", required=True)
    call.add_argument("--inputs-json", required=True)
    call.add_argument("--request-id")

    respond_job = sub.add_parser("respond", help="resume or cancel an interactive job")
    respond_job.add_argument("job_id")
    response = respond_job.add_mutually_exclusive_group(required=True)
    response.add_argument("--reply")
    response.add_argument("--cancel", action="store_true")
    respond_job.add_argument("--reply-id")

    audit_link = sub.add_parser("audit-link", help="link one job to existing case and audit records")
    audit_link.add_argument("job_id")
    audit_link.add_argument("--case-id", required=True)
    audit_link.add_argument("--action-id", default="")
    audit_link.add_argument("--record-id", default="")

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

    ps = sub.add_parser("path-search", help="search one worker's approved file catalog")
    ps.add_argument("query")
    ps.add_argument("--device", required=True)
    ps.add_argument("--root", required=True)
    ps.add_argument("--request-id")
    ps.add_argument("--limit", type=int)

    ins = sub.add_parser("index-status", help="read one worker's file catalog status")
    ins.add_argument("--device", required=True)
    ins.add_argument("--request-id")

    op = sub.add_parser("open-file", help="open one verified file in the signed-in desktop")
    op.add_argument("ref")
    op.add_argument("--device", required=True)
    op.add_argument("--screen", type=int)
    op.add_argument("--request-id")

    ed = sub.add_parser("edit-copy", help="create and open an exact edited copy")
    ed.add_argument("ref")
    ed.add_argument("--device", required=True)
    ed.add_argument("--name", required=True)
    ed.add_argument("--changes-json", required=True)
    ed.add_argument("--request-id")

    note = sub.add_parser("summary-note", help="write and open a sourced summary in Notepad")
    note.add_argument("--device", required=True)
    note.add_argument("--title", required=True)
    note.add_argument("--body", required=True)
    note.add_argument("--source", action="append", default=[])
    note.add_argument("--request-id")

    ocr_job = sub.add_parser("ocr-file", help="privately OCR a verified local file")
    ocr_job.add_argument("ref")
    ocr_job.add_argument("--device", required=True)
    ocr_job.add_argument("--request-id")

    observe = sub.add_parser("observe-screen", help="capture and locally analyse a signed-in display")
    observe.add_argument("question")
    observe.add_argument("--device", required=True)
    observe.add_argument("--display", type=int, default=0)
    observe.add_argument("--foreground", action="store_true")
    observe.add_argument("--request-id")

    watch = sub.add_parser("watch-screen", help="watch a bounded screen interaction")
    watch.add_argument("question")
    watch.add_argument("--device", required=True)
    watch.add_argument("--duration", type=float, default=10)
    watch.add_argument("--interval", type=float, default=1)
    watch.add_argument("--request-id")

    describe = sub.add_parser("describe-selection", help="describe the latest double-tap selection")
    describe.add_argument("--question")
    describe.add_argument("--device", required=True)
    describe.add_argument("--request-id")

    troubleshoot = sub.add_parser("troubleshoot", help="start an interactive troubleshooting session")
    troubleshoot.add_argument("symptom")
    troubleshoot.add_argument("--device", required=True)
    troubleshoot.add_argument("--goal", default="")
    troubleshoot.add_argument("--app", default="")
    troubleshoot.add_argument("--service", default="")
    troubleshoot.add_argument("--bandwidth-url", default="")
    troubleshoot.add_argument("--request-id")

    answer = sub.add_parser("troubleshoot-answer", help="answer the current troubleshooting question")
    answer.add_argument("job_id")
    group = answer.add_mutually_exclusive_group(required=True)
    group.add_argument("--reply")
    group.add_argument("--action")
    answer.add_argument("--reply-id")

    j = sub.add_parser("jobs", help="list jobs")
    j.add_argument("--device")

    args = ap.parse_args(argv)
    sd = args.state_dir
    try:
        if args.cmd == "guide":
            names = [row["name"] for row in discover_tools(sd, args.device)["tools"]]
            guide = knowledge_module()
            if args.question:
                out = guide.explain(args.question, names)
                text = out["answer"]
            else:
                out = {"capabilities": list(guide.capability_index(names).values())}
                text = "\n".join(f"{row['name']}: {row['state']}" for row in out["capabilities"])
        elif args.cmd == "discover":
            out = discover_tools(sd, args.device)
            text = "\n".join(
                f"{item['name']:<24} {item['access']:<6} approval={item['approval']}"
                for item in out["tools"]
            )
        elif args.cmd == "call":
            try:
                inputs = json.loads(args.inputs_json)
            except ValueError:
                raise JobToolError("--inputs-json must contain valid JSON")
            out = submit_call(
                sd, args.device, args.tool, inputs, request_id=args.request_id,
            )
            if not out.get("ok"):
                text = f"{out['state']}: {out['message']}"
            elif out.get("state") == "pending" and "approval_id" in out:
                text = (
                    f"{out['state']}\nrequest ID {out['request_id']}; "
                    f"approval ID {out['approval_id']}; {out['message']}"
                )
            else:
                text = _submitted(out) + f"\nTool: {out['tool']} ({out['catalog_version']})"
        elif args.cmd == "respond":
            out = respond(
                sd, args.job_id, reply=args.reply,
                action="cancel" if args.cancel else None, reply_id=args.reply_id,
            )
            text = f"{out['job_id']}\nreply queued; reply ID {out['reply_id']}"
        elif args.cmd == "audit-link":
            out = link_audit(
                sd, args.job_id, args.case_id, action_id=args.action_id,
                record_id=args.record_id,
            )
            text = (
                f"{out['job_id']} linked to case {out['case_id']}; "
                f"{'existing link' if out['existing'] else 'new link'}"
            )
        elif args.cmd == "device-add":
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
        elif args.cmd == "path-search":
            out = submit_path_search(sd, args.device, args.root, args.query, args.request_id, args.limit)
            text = _submitted(out)
        elif args.cmd == "index-status":
            out = submit_index_status(sd, args.device, args.request_id)
            text = _submitted(out)
        elif args.cmd == "open-file":
            out = submit_call(sd, args.device, "screen_open_file", _given(ref=args.ref, screen=args.screen), request_id=args.request_id)
            text = _proposed(out)
        elif args.cmd == "edit-copy":
            try:
                changes = json.loads(args.changes_json)
            except ValueError:
                raise JobToolError("--changes-json must contain valid JSON")
            out = submit_call(sd, args.device, "file_edit_copy", _given(ref=args.ref, name=args.name, changes=changes), request_id=args.request_id)
            text = _proposed(out)
        elif args.cmd == "summary-note":
            out = submit_summary_note(sd, args.device, args.title, args.body, args.source, args.request_id)
            text = _submitted(out)
        elif args.cmd == "ocr-file":
            out = submit_call(sd, args.device, "file_ocr", _given(ref=args.ref), request_id=args.request_id)
            text = _proposed(out)
        elif args.cmd == "observe-screen":
            out = submit_call(
                sd, args.device, "screen_observe",
                _given(question=args.question, display=args.display, foreground=args.foreground),
                request_id=args.request_id,
            )
            text = _proposed(out)
        elif args.cmd == "watch-screen":
            out = submit_call(
                sd, args.device, "screen_watch",
                _given(question=args.question, duration=args.duration, interval=args.interval),
                request_id=args.request_id,
            )
            text = _proposed(out)
        elif args.cmd == "describe-selection":
            out = submit_call(sd, args.device, "screen_describe_latest", _given(question=args.question), request_id=args.request_id)
            text = _proposed(out)
        elif args.cmd == "troubleshoot":
            out = submit_call(
                sd, args.device, "troubleshoot",
                _given(symptom=args.symptom, goal=args.goal, app=args.app, service=args.service,
                       bandwidth_url=args.bandwidth_url),
                request_id=args.request_id,
            )
            text = _proposed(out)
            seen = device_last_seen(sd, args.device)
            if not seen or time.time() - seen > 75:
                text += "\nThe PC looks offline, so nobody sees the question until it is back."
        elif args.cmd == "troubleshoot-answer":
            out = answer_troubleshoot(
                sd, args.job_id, args.reply, args.action, args.reply_id
            )
            text = (
                f"{out['job_id']}\\n"
                f"{'existing reply returned' if out['existing'] else 'reply queued'}; "
                f"reply ID {out['reply_id']}"
            )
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


def _given(**values):
    """Only what was filled in on the command line."""
    return {key: value for key, value in values.items() if value not in (None, "")}


def _proposed(out):
    """These tools need Craige's yes on the PC, so a command only puts the question to him."""
    if out.get("job_id"):
        return _submitted(out)
    return f"{out['state']}\nrequest ID {out['request_id']}; approval ID {out['approval_id']}; {out['message']}"


def _submitted(out):
    how = "existing job returned (same request ID and payload)" if out["existing"] else "queued"
    return f"{out['job_id']}\n{how}; request ID {out['request_id']}"


if __name__ == "__main__":
    sys.exit(main())
