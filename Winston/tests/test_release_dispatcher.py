"""Contract checks for the controlled Pi release dispatcher."""
from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "Winston"), str(ROOT / "pi"), str(ROOT / "core")]

import winston_jobs as jobs  # noqa: E402
import winston_job_gate as gate_module  # noqa: E402
from winston_core import toollibrary  # noqa: E402
import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston import hello  # noqa: E402
from winston.worker import _permission_error  # noqa: E402
from winston.server import App  # noqa: E402
from winston.worker import Worker  # noqa: E402
from winston.store import Store  # noqa: E402
from winston.jobs import microsoft  # noqa: E402


RESULTS = []


def check(name, condition, detail=""):
    RESULTS.append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'} {name}" + (f" - {detail}" if detail else ""))


def main():
    state = Path(tempfile.mkdtemp(prefix="winston-release-dispatch-"))
    device = "win-nathan-sandbox"
    jobs.add_device(state, device, ["work-documents"], "Nathan's laptop")
    catalog = jobs.discover_tools(state, device)
    check(
        "discovery exposes only the registered release tools",
        len(catalog["tools"]) == 26
        and {item["name"] for item in catalog["tools"]}
        == {tool.name for tool in toollibrary.TOOLS if tool.status == "live"}
        and {item["name"] for item in catalog["tools"]}.issuperset(
            {"doc_search", "file_edit_copy", "troubleshoot"}
        ),
        catalog["catalog_version"],
    )
    unavailable = jobs.submit_call(
        state, device, "outlook_draft", {"reply_to": "message", "body": "hello"}
    )
    check(
        "a proposed tool returns an explicit unavailable result",
        unavailable["state"] == "unavailable" and not unavailable["ok"],
        json.dumps(unavailable, sort_keys=True),
    )
    try:
        jobs.submit_call(
            state, device, "file_ocr", {"ref": "sample:scan.pdf#sha256=00"},
            approved=True, request_id="caller-approval",
        )
        refused = False
    except jobs.JobToolError as exc:
        refused = "cannot grant permission" in str(exc)
    check("a caller-supplied approval flag cannot grant permission", refused)

    values = {
        "description": "Find the final 2022 property statement",
        "folder": "work-documents",
    }
    submitted = jobs.submit_call(
        state, device, "doc_search", values, request_id="release-discovery-1"
    )
    queued = jobs.job_status(state, submitted["job_id"])
    check(
        "a call has a stable request ID, target device, catalog and job record",
        queued["request_id"] == "release-discovery-1"
        and queued["device"] == device
        and queued["catalog_version"] == jobs.CATALOG_VERSION,
        submitted["job_id"],
    )
    duplicate = jobs.submit_call(
        state, device, "doc_search", values, request_id="release-discovery-1"
    )
    check("replaying a typed call deduplicates to the same job", duplicate["existing"]
          and duplicate["job_id"] == submitted["job_id"])
    linked = jobs.link_audit(
        state, submitted["job_id"], "azores-3", action_id="send-statements",
        record_id="job-audit-001",
    )
    relinked = jobs.link_audit(
        state, submitted["job_id"], "azores-3", action_id="send-statements",
        record_id="job-audit-001",
    )
    traced = jobs.job_status(state, submitted["job_id"])
    check("Pi job state links immutably to case and audit records",
          linked["case_id"] == "azores-3" and relinked["existing"]
          and traced["case_audit"]["audit_record_id"] == "job-audit-001")

    proposed = jobs.submit_call(
        state,
        device,
        "screen_observe",
        {"question": "Inspect the synthetic figure", "display": 2},
        request_id="release-screen-1",
    )
    check("ask actions are proposals, not executable jobs",
          proposed["state"] == "pending"
          and not (state / "queue" / "approval-.json").exists())
    gate = gate_module.Gate(state, device)
    first_offer = gate.handle({"op": "poll", "wait": 0})["approvals"]
    second_offer = gate.handle({"op": "poll", "wait": 0})["approvals"]
    check("pending proposals do not turn the long poll into a tight loop",
          any(x["id"] == proposed["approval_id"] for x in first_offer)
          and not any(x["id"] == proposed["approval_id"] for x in second_offer))
    stale_ids = []
    for number in range(9):
        proposal = jobs.submit_call(
            state, device, "screen_open_file",
            {"ref": f"work-documents:old-{number}.pdf#sha256=" + str(number) * 64},
            request_id=f"stale-{number}",
        )
        stale_path = state / "approvals" / f"{proposal['approval_id']}.json"
        stale_record = json.loads(stale_path.read_text(encoding="utf-8"))
        stale_record.update(state="offered", offered_at=time.time() - 60)
        stale_path.write_text(json.dumps(stale_record), encoding="utf-8")
        stale_ids.append(proposal["approval_id"])
    newest_offer = jobs.submit_call(
        state, device, "screen_open_file",
        {"ref": "work-documents:newest.pdf#sha256=" + "e" * 64},
        request_id="newest-approval",
    )
    visible = gate.handle({"op": "poll", "wait": 0})["approvals"]
    check("newer proposals are offered before stale backlog can hide them",
          any(item["id"] == newest_offer["approval_id"] for item in visible))
    approved = jobs.apply_trusted_approval(
        state, proposed["approval_id"], device
    )
    path = state / "queue" / f"{approved['job_id']}.json"
    delivery = json.loads(path.read_text(encoding="utf-8"))
    approved_store = Store(Path(tempfile.mkdtemp(prefix="winston-approval-")) / "state.db")
    approved_store.receive_approval_request(pending_for_store := {
        "id": proposed["approval_id"],
        "device": device,
        "request_id": proposed["request_id"],
        "tool": proposed["tool"],
        "scope_sha256": proposed["scope_sha256"],
        "action": proposed["action"],
    })
    approved_store.approve_request(pending_for_store["id"])
    approved_store.finish_approval_request(pending_for_store["id"], "released")
    check("the Windows worker accepts the exact approved scope",
          _permission_error(delivery, device, approved_store) == "")
    delivery["params"]["display"] = 1
    check("the Windows worker rejects changed inputs after approval",
          "does not match" in _permission_error(delivery, device, approved_store))
    stale = json.loads(path.read_text(encoding="utf-8"))
    stale["params"]["_permission"]["expires_at"] = stale["params"]["_permission"]["issued_at"] - 1
    check("the Windows worker rejects an expired approval",
          "expired" in _permission_error(stale, device, approved_store))

    interactive_proposal = jobs.submit_call(
        state, device, "troubleshoot", {"symptom": "Synthetic app error"},
        request_id="release-interactive-1",
    )
    queued_interactive = jobs.apply_trusted_approval(
        state, interactive_proposal["approval_id"], device
    )
    resumed = jobs.respond(
        state, queued_interactive["job_id"], reply="The same error is still visible.",
        reply_id="release-reply-1",
    )
    replayed = jobs.respond(
        state, queued_interactive["job_id"], reply="The same error is still visible.",
        reply_id="release-reply-1",
    )
    check("interactive resume is durable and replay-safe",
          resumed["reply_id"] == replayed["reply_id"] and replayed["existing"])
    cancel_proposal = jobs.submit_call(
        state, device, "troubleshoot", {"symptom": "Synthetic cancellation"},
        request_id="release-cancel-1",
    )
    cancelled = jobs.apply_trusted_approval(
        state, cancel_proposal["approval_id"], device
    )
    cancel_reply = jobs.respond(state, cancelled["job_id"], action="cancel",
                                reply_id="release-cancel-reply-1")
    check("interactive cancellation uses a durable reply", bool(cancel_reply["reply_id"]))

    ui_state = Path(tempfile.mkdtemp(prefix="winston-ui-approval-"))
    jobs.add_device(ui_state, "win-ui", ["work-documents"], "UI worker")
    ui_proposal = jobs.submit_call(
        ui_state, "win-ui", "screen_open_file",
        {"ref": "work-documents:sensitive.pdf#sha256=" + "a" * 64},
        request_id="ui-open-1",
    )
    gate = gate_module.Gate(ui_state, "win-ui")
    pending = gate.handle({"op": "poll", "wait": 0})["approvals"][0]
    local_store = Store(Path(tempfile.mkdtemp(prefix="winston-ui-store-")) / "state.db")
    local_worker = Worker(type("Cfg", (), {
        "get": lambda self, key, default=None: {
            "device_id": "win-ui", "mode": "demo", "paused": False
        }.get(key, default),
        "set": lambda self, *_args: None,
    })())
    local_worker.store = local_store
    local_worker.state["code"] = "connected"
    local_worker.transport = type("TrustedGateTransport", (), {
        "request": lambda self, message, timeout=15: gate.handle(message),
    })()
    local_worker._on_approval_request(pending)
    app = App(type("Cfg", (), {
        "get": lambda self, key, default=None: default,
        "snapshot": lambda self: {},
    })(), local_worker)
    app.hello = hello.Hello(ready=lambda: False)     # never a real fingerprint question from a test
    check("a forced face-style match does not open the sensitive document",
          [r["kind"] for r in local_store.desktop_requests()] in ([], ["desktop_notification"])  # only the notice that he's needed
          and local_store.approval_requests()[0]["status"] == "pending")
    confirmed = app.action("approval-confirm", {
        "approval_id": pending["id"],
    })
    queued_ui = jobs.job_status(ui_state, confirmed["job_id"])
    check("normal authenticated UI confirmation releases exactly the pending action",
          confirmed["ok"] and queued_ui["request_id"] == "ui-open-1"
          and queued_ui["kind"] == "screen_open_file")

    disconnect_proposal = jobs.submit_call(
        ui_state, "win-ui", "screen_open_file",
        {"ref": "work-documents:disconnect.pdf#sha256=" + "d" * 64},
        request_id="ui-disconnect-1",
    )
    disconnected_pending = gate.handle({
        "op": "poll", "wait": 0,
    })["approvals"]
    disconnect_offer = next(
        item for item in disconnected_pending
        if item["id"] == disconnect_proposal["approval_id"]
    )
    local_worker._on_approval_request(disconnect_offer)
    saved_transport = local_worker.transport
    local_worker.transport = None
    unknown = app.action("approval-confirm", {
        "approval_id": disconnect_proposal["approval_id"],
    })
    local_worker.transport = saved_transport
    check("disconnect confirmation stays visibly unresolved, not approved",
          unknown["state"] == "unresolved"
          and local_store.approval_requests_by_status("unresolved"))

    decline_proposal = jobs.submit_call(
        ui_state, "win-ui", "file_edit_copy",
        {
            "ref": "work-documents:report.xlsx#sha256=" + "b" * 64,
            "name": "declined.xlsx", "changes": [],
        },
        request_id="ui-decline-1",
    )
    declined = gate_module.Gate(ui_state, "win-ui").handle({
        "op": "approval_decide", "id": decline_proposal["approval_id"],
        "decision": "declined",
    })
    check("a UI decline reaches and persists on the Pi",
          declined["state"] == "declined"
          and gate_module.Gate(ui_state, "win-ui").handle({
              "op": "approval_status", "id": decline_proposal["approval_id"],
          })["state"] == "declined")
    other_proposal = jobs.submit_call(
        ui_state, "win-ui", "screen_open_file",
        {"ref": "work-documents:other.pdf#sha256=" + "f" * 64},
        request_id="ui-other-1",
    )
    late = gate_module.Gate(ui_state, "win-ui").handle({
        "op": "approval_confirm", "id": decline_proposal["approval_id"],
    })
    check("a late confirmation cannot release another proposal",
          not late.get("ok")
          and gate_module.Gate(ui_state, "win-ui").handle({
              "op": "approval_status", "id": other_proposal["approval_id"],
          })["state"] in ("pending", "offered"))
    withdrawn = gate_module.Gate(ui_state, "win-ui").handle({
        "op": "approval_decide", "id": other_proposal["approval_id"],
        "decision": "withdrawn",
    })
    check("a correction can withdraw a pending proposal on the Pi",
          withdrawn["state"] == "withdrawn")

    old_proposal = jobs.submit_call(
        ui_state, "win-ui", "screen_open_file",
        {"ref": "work-documents:old.pdf#sha256=" + "c" * 64},
        request_id="old-expiry",
    )
    approval_path = ui_state / "approvals" / f"{old_proposal['approval_id']}.json"
    expired_record = json.loads(approval_path.read_text(encoding="utf-8"))
    expired_record["expires_at"] = time.time() - 1
    approval_path.write_text(json.dumps(expired_record), encoding="utf-8")
    expired = gate_module.Gate(ui_state, "win-ui").handle({
        "op": "approval_confirm", "id": old_proposal["approval_id"],
    })
    check("an old proposal expires and cannot release later",
          not expired["ok"] and "expired" in expired["error"].lower())

    class M365:
        def check_one(self, mailbox):
            return {"indexed": 0, "result": "Inbox is empty", "mailbox": mailbox}

    class M365Context:
        def __init__(self):
            self.w = type("W", (), {"m365": M365()})()

        def step(self, _text):
            pass

    sampled = microsoft.run("m365-job", {
        "mailbox": "craig@sectionalts.co",
    }, M365Context())
    check("Pi M365 tool executes through the intended Windows mailbox component",
          sampled["summary"]["execution_component"] == "windows_worker"
          and sampled["summary"]["mailbox"] == "craig@sectionalts.co")

    print(f"RESULTS: {sum(RESULTS)}/{len(RESULTS)}")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
