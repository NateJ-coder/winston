"""Synthetic and mocked interactive troubleshooting scenarios."""
from __future__ import annotations

import json
import sys
import tempfile
import time
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT.parent / "pi")]

import winston_jobs as jobs  # noqa: E402
import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston.jobs import azores, troubleshoot  # noqa: E402
from winston.store import Store  # noqa: E402


RESULTS = []
TRANSCRIPT = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" — {detail}" if detail else ""), flush=True)


class Config:
    def __init__(self, screen=True):
        self.screen = screen

    def get(self, key, default=None):
        if key == "screen_analysis_enabled":
            return self.screen
        return default


class Context:
    def __init__(self, store, screen=True):
        self.w = type("Worker", (), {
            "store": store,
            "cfg": Config(screen),
        })()
        self.job = {"id": ""}
        self.logs = []
        self.desktop = []
        self.progresses = []

    def step(self, name):
        self.logs.append(name)

    def log(self, text):
        self.logs.append(text)

    def progress(self, status, text):
        self.progresses.append((status, text))

    def desktop_request(self, request_id, kind, payload, timeout=35):
        self.desktop.append((request_id, kind, payload))
        return {"status": "done"}


def turn(job_id, params, ctx):
    ctx.job = {"id": job_id}
    if params.get("reply") is not None:
        TRANSCRIPT.append(("Craig", params["reply"]))
    elif params.get("symptom"):
        TRANSCRIPT.append(("Craig", params["symptom"]))
    try:
        result = troubleshoot.run(job_id, params, ctx)
        TRANSCRIPT.append(("Winston", result["headline"]))
        return "completed", result
    except azores.NeedsInput as exc:
        TRANSCRIPT.append(("Winston", str(exc)))
        return "needs_input", ctx.w.store.troubleshooting_session(job_id)


def ok(check_name):
    return {"check": check_name, "available": True, "ok": True}


def app_waiting_for_watch(store, job_id, ctx):
    with patch.object(troubleshoot.screenvision, "inspect_screen", return_value={
        "text": "Attach failed", "width": 1920, "height": 1080,
        "window_title": "Mail", "ocr": {"available": True},
    }) as capture:
        state, session = turn(job_id, {
            "symptom": "Mail isn't working", "app": "Mail",
            "goal": "Click Attach and choose the report", "device": "Craig PC",
        }, ctx)
        turn(job_id, {"reply": "Attach failed", "reply_id": f"{job_id}-1"}, ctx)
        state, session = turn(job_id, {"reply": "yes", "reply_id": f"{job_id}-2"}, ctx)
    assert state == "needs_input" and session["step"] == "watch_consent"
    return session, capture


def main():
    temp = Path(tempfile.mkdtemp(prefix="winston-troubleshoot-"))
    store = Store(temp / "state.sqlite")
    ctx = Context(store)

    with patch.multiple(
        troubleshoot.diagnostics,
        wifi_link=lambda: ok("wifi_link") | {"connected": True, "ssid": "test", "signal": "80%"},
        gateway_reachability=lambda: ok("gateway") | {"reachable": True, "host": "192.0.2.1"},
        dns_resolve=lambda host: {
            "check": "dns", "available": True, "ok": False, "resolved": False,
            "host": host, "error": "NXDOMAIN",
        },
    ):
        state, result = turn("job-dns", {
            "symptom": "The internet isn't working",
            "goal": "Open payroll.example",
            "device": "Craig PC",
            "service": "payroll.example",
        }, ctx)
    check("DNS failure is distinguished from gateway/Wi-Fi and becomes a finding",
          state == "completed" and result["summary"]["status"] == "handoff"
          and any(c["check"] == "wifi_link" for c in result["summary"]["checks_attempted"])
          and any(c["check"] == "dns" and not c["ok"] for c in result["summary"]["checks_attempted"])
          and "DNS" in result["summary"]["outcome"])

    TRANSCRIPT.clear()
    with patch.multiple(
        troubleshoot.diagnostics,
        wifi_link=lambda: ok("wifi_link") | {"connected": True},
        gateway_reachability=lambda: ok("gateway") | {"reachable": True},
        dns_resolve=lambda host: ok("dns") | {"resolved": True, "host": host},
        service_reachability=lambda host, port=443: ok("service_reachability") | {
            "reachable": True, "host": host, "port": port,
        },
        bandwidth_test=lambda url: ok("bandwidth") | {
            "ran": True, "bytes": 1_000_000, "seconds": 1, "mbps": 8,
        },
    ):
        state, session = turn("job-slow", {
            "symptom": "The internet is very slow — this isn't working",
            "goal": "Open the finance portal",
            "device": "Craig PC",
            "service": "finance.example",
        }, ctx)
        check("slow internet with no measurement asks before bandwidth use",
              state == "needs_input" and "bandwidth test" in session["question"]
              and not any(c["check"] == "bandwidth" for c in session["checks_attempted"]))
        state, session = turn("job-slow", {"reply": "no", "reply_id": "slow-1"}, ctx)
        check("declined bandwidth records absence instead of claiming speed",
              state == "needs_input" and "Did it succeed completely" in session["question"]
              and any("No bandwidth measurement" in x.get("finding", "") for x in session["observed"]))
        state, result = turn("job-slow", {"reply": "yes, that worked", "reply_id": "slow-2"}, ctx)
    check("original task confirmation is required for resolution",
          state == "completed" and result["summary"]["resolved"] and result["summary"]["goal"] == "Open the finance portal")
    transcript = TRANSCRIPT[:]

    app_ctx = Context(store)
    with patch.object(troubleshoot.screenvision, "inspect_screen", return_value={
        "text": "Upload failed: file too large",
        "width": 1920, "height": 1080, "window_title": "Mail",
        "ocr": {"available": True}, "sha256": "a" * 64,
    }), patch.object(troubleshoot.screenbundle, "latest", return_value={
        "kind": "screen_watch", "frames": [{"sequence": 1, "path": "frame.png"}],
        "preload": {"items": [{"view": "frame_1", "text": "Upload failed: file too large"}]},
    }):
        state, session = turn("job-app", {
            "symptom": "This app isn't working", "app": "Mail",
            "goal": "Click Attach and choose the report", "device": "Craig PC",
        }, app_ctx)
        assert state == "needs_input" and session["step"] == "ask_visible"
        state, session = turn("job-app", {
            "reply": "It says upload failed", "reply_id": "app-1",
        }, app_ctx)
        assert state == "needs_input" and session["step"] == "screen_consent"
        state, session = turn("job-app", {"reply": "yes", "reply_id": "app-2"}, app_ctx)
        assert state == "needs_input" and session["step"] == "watch_consent"
        state, session = turn("job-app", {"reply": "yes", "reply_id": "app-3"}, app_ctx)
    check("visible app error is observed before an action is suggested",
          state == "needs_input"
          and any("Upload failed: file too large" in x.get("visible_text", "") for x in session["observed"])
          and any(c.get("check") == "screen_watch" for c in session["checks_attempted"])
          and "Watching is finished" in session["question"])

    deferred_watch = Context(store)
    with patch.object(troubleshoot.screenvision, "inspect_screen", return_value={
        "text": "Attach failed", "width": 1920, "height": 1080,
        "window_title": "Mail",
    }):
        app_waiting_for_watch(store, "job-watch-defer", deferred_watch)
        state, session = turn("job-watch-defer", {
            "reply": "Okay, don't watch yet", "reply_id": "watch-defer-1",
        }, deferred_watch)
    check("deferred watch remains unstarted and explains why",
          state == "needs_input" and not deferred_watch.desktop
          and any(x.get("watch_started") is False for x in session["observed"]))

    capture_defer = Context(store)
    with patch.object(troubleshoot.screenvision, "inspect_screen") as capture:
        turn("job-capture-defer", {
            "symptom": "Mail has an error", "app": "Mail",
            "goal": "Open attachment", "device": "Craig PC",
        }, capture_defer)
        turn("job-capture-defer", {
            "reply": "Access denied message", "reply_id": "capture-defer-1",
        }, capture_defer)
        state, session = turn("job-capture-defer", {
            "reply": "Okay, don't capture yet", "reply_id": "capture-defer-2",
        }, capture_defer)
    check("deferred screenshot remains unstarted",
          state == "needs_input" and capture.call_count == 0
          and any(x.get("capture_started") is False for x in session["observed"]))

    capture_positive = Context(store)
    with patch.object(troubleshoot.screenvision, "inspect_screen", return_value={
        "text": "Access denied", "width": 1920, "height": 1080,
        "window_title": "Mail",
    }) as capture:
        turn("job-capture-positive", {
            "symptom": "Mail has an error", "app": "Mail",
            "goal": "Open attachment", "device": "Craig PC",
        }, capture_positive)
        turn("job-capture-positive", {
            "reply": "Access denied message", "reply_id": "capture-positive-1",
        }, capture_positive)
        state, session = turn("job-capture-positive", {
            "reply": "yes, capture the screenshot", "reply_id": "capture-positive-2",
        }, capture_positive)
    check("clear screenshot consent starts exactly one capture",
          state == "needs_input" and capture.call_count == 1
          and any(c.get("check") == "screen_observe" for c in session["checks_attempted"]))

    wait_watch = Context(store)
    with patch.object(troubleshoot.screenvision, "inspect_screen", return_value={
        "text": "Attach failed", "width": 1920, "height": 1080,
        "window_title": "Mail",
    }):
        app_waiting_for_watch(store, "job-watch-wait", wait_watch)
        state, session = turn("job-watch-wait", {
            "reply": "Yes, but wait until I close this email", "reply_id": "watch-wait-1",
        }, wait_watch)
    check("qualified affirmative is deferral, not watch consent",
          state == "needs_input" and not wait_watch.desktop
          and "exact error" in session["question"].casefold())

    positive_watch = Context(store)
    with patch.object(troubleshoot.screenvision, "inspect_screen", return_value={
        "text": "Attach failed", "width": 1920, "height": 1080,
        "window_title": "Mail",
    }), patch.object(troubleshoot.screenbundle, "latest", return_value={
        "kind": "screen_watch", "frames": [{"sequence": 1, "path": "frame.png"}],
        "preload": {"items": [{"view": "frame_1", "text": "Attach failed"}]},
    }):
        app_waiting_for_watch(store, "job-watch-positive", positive_watch)
        state, session = turn("job-watch-positive", {
            "reply": "yes, start watching", "reply_id": "watch-positive-1",
        }, positive_watch)
    check("clear watch consent starts exactly one bounded watch",
          state == "needs_input" and len(positive_watch.desktop) == 1
          and positive_watch.desktop[0][1] == "watch_screen"
          and positive_watch.desktop[0][2]["duration"] == 15)

    bandwidth_calls = []
    bandwidth_ctx = Context(store)
    with patch.multiple(
        troubleshoot.diagnostics,
        wifi_link=lambda: ok("wifi_link") | {"connected": True},
        gateway_reachability=lambda: ok("gateway") | {"reachable": True},
        dns_resolve=lambda host: ok("dns") | {"resolved": True},
        service_reachability=lambda host, port=443: ok("service_reachability") | {"reachable": True},
        bandwidth_test=lambda url: bandwidth_calls.append(url) or ok("bandwidth"),
    ):
        turn("job-bandwidth-defer", {
            "symptom": "The internet is slow", "goal": "Open portal",
            "device": "Craig PC", "service": "portal.example",
            "bandwidth_url": "https://example.invalid/test.bin",
        }, bandwidth_ctx)
        state, session = turn("job-bandwidth-defer", {
            "reply": "Okay, don't test yet", "reply_id": "bandwidth-defer-1",
        }, bandwidth_ctx)
    check("deferred bandwidth permission makes no request",
          state == "needs_input" and not bandwidth_calls
          and any("No bandwidth measurement" in x.get("finding", "") for x in session["observed"]))

    bandwidth_positive_calls = []
    with patch.multiple(
        troubleshoot.diagnostics,
        wifi_link=lambda: ok("wifi_link") | {"connected": True},
        gateway_reachability=lambda: ok("gateway") | {"reachable": True},
        dns_resolve=lambda host: ok("dns") | {"resolved": True},
        service_reachability=lambda host, port=443: ok("service_reachability") | {"reachable": True},
        bandwidth_test=lambda url: bandwidth_positive_calls.append(url) or ok("bandwidth") | {
            "ran": True, "mbps": 12,
        },
    ):
        turn("job-bandwidth-positive", {
            "symptom": "The internet is slow", "goal": "Open portal",
            "device": "Craig PC", "service": "portal.example",
            "bandwidth_url": "https://example.invalid/test.bin",
        }, Context(store))
        state, session = turn("job-bandwidth-positive", {
            "reply": "yes, run the bandwidth test", "reply_id": "bandwidth-positive-1",
        }, Context(store))
    check("clear bandwidth consent runs exactly one bounded test",
          state == "needs_input" and len(bandwidth_positive_calls) == 1
          and any(c.get("check") == "bandwidth" for c in session["checks_attempted"]))

    recent_ctx = Context(store)
    with patch.object(troubleshoot.screenbundle, "latest", return_value={
        "kind": "screen_selection", "expires": time.time() + 300,
        "preload": {"items": [
            {"view": "whole_screen", "text": "Mail window"},
            {"view": "selection", "text": "Send failed"},
        ]},
    }):
        state, session = turn("job-recent", {
            "symptom": "Mail shows an error", "app": "Mail",
            "goal": "Open the inbox", "device": "Craig PC",
        }, recent_ctx)
        state, session = turn("job-recent", {
            "reply": "Send failed", "reply_id": "recent-1",
        }, recent_ctx)
        check("fresh screen selection is offered before another capture",
              state == "needs_input" and session["step"] == "ask_recent_selection"
              and "recent screen selection" in session["question"])
        state, session = turn("job-recent", {
            "reply": "yes", "reply_id": "recent-2",
        }, recent_ctx)
    check("approved recent selection is reused without restarting capture",
          state == "needs_input"
          and any(c.get("reused_existing") for c in session["checks_attempted"]))

    delivery_base = {
        "status": "needs_input", "step": "ask_duplicate_status",
        "category": "app", "observed": [], "reported": [],
        "checks_attempted": [], "possible_explanations": [],
        "unhelpful_checks": 0, "symptom": "send failed", "goal": "Send the attachment",
        "attempts": 0,
        "device": "Craig PC", "app": "Mail", "last_reply_id": None,
        "created": time.time(), "updated": time.time(),
    }
    not_sent = deepcopy(delivery_base)
    troubleshoot._reply(not_sent, "It hasn't been sent", "")
    uncertain = deepcopy(delivery_base)
    troubleshoot._reply(uncertain, "It says sent but the recipient hasn't received it", "")
    successful = deepcopy(delivery_base)
    troubleshoot._reply(successful, "yes, it sent successfully", "")
    check("not-sent status permits one guarded attempt but not closure",
          not_sent["step"] == "verify_issue" and not_sent["status"] == "needs_input"
          and not_sent["observed"][-1]["delivery_status"] == "not_sent"
          and "Perform the original send action once" in not_sent["question"])
    check("sent but not received stays unresolved and blocks duplicate retry",
          uncertain["status"] == "handoff"
          and uncertain["observed"][-1]["delivery_status"] == "uncertain_delivery"
          and "will not retry" in uncertain["outcome"])
    check("explicit successful delivery closes the original task",
          successful["status"] == "resolved")

    outcome_same = deepcopy(delivery_base)
    outcome_same.update(step="outcome_reply")
    troubleshoot._reply(outcome_same, "Okay, same error", "")
    check("continued failure is not treated as outcome consent",
          outcome_same["status"] in ("handoff", "needs_input")
          and outcome_same["status"] != "resolved")
    outcome_success = deepcopy(delivery_base)
    outcome_success.update(step="outcome_reply")
    troubleshoot._reply(outcome_success, "yes, it sent successfully", "")
    check("explicit original-task success still closes",
          outcome_success["status"] == "resolved"
          and "confirmed" in outcome_success["outcome"].casefold())
    acknowledgment = deepcopy(delivery_base)
    acknowledgment.update(step="outcome_reply")
    troubleshoot._reply(acknowledgment, "Okay", "")
    check("acknowledgment is distinct from success and asks for the outcome",
          acknowledgment["status"] != "resolved"
          and acknowledgment["step"] == "outcome_reply"
          and "original task itself succeed" in acknowledgment["question"])

    denied = Context(store, screen=False)
    state, session = turn("job-denied", {
        "symptom": "I see an error in Mail", "app": "Mail",
        "goal": "Open the attachment", "device": "Craig PC",
    }, denied)
    state, session = turn("job-denied", {
        "reply": "Access denied", "reply_id": "deny-1",
    }, denied)
    state, session = turn("job-denied", {
        "reply": "yes", "reply_id": "deny-2",
    }, denied)
    check("denied screen access is unavailable evidence, not a diagnosed fault",
          state == "needs_input" and session["step"] == "ask_exact_error"
          and any("disabled" in x.get("reason", "").casefold() for x in session["observed"]))

    permission_ctx = Context(store)
    with patch.multiple(
        troubleshoot.diagnostics,
        process_status=lambda name: {
            "check": "process_status", "available": False, "ok": None,
            "reason": "ACCESS_DENIED",
        },
        resource_pressure=lambda: ok("resource_pressure") | {
            "disk_free_percent": 42, "disk_free_bytes": 20_000_000_000,
            "disk_total_bytes": 50_000_000_000,
        },
        recent_errors=lambda source: ok("recent_errors") | {"errors": []},
    ):
        state, session = turn("job-permission", {
            "symptom": "A background process seems stuck", "app": "Mail.exe",
            "goal": "Complete the background sync", "device": "Craig PC",
        }, permission_ctx)
        while state == "needs_input" and session["step"] == "ask_visible":
            state, session = turn("job-permission", {
                "reply": "The window is frozen", "reply_id": "perm-visible",
            }, permission_ctx)
    check("blocked process inspection remains explicitly unavailable",
          any(c.get("check") == "process_status" and not c["available"]
              for c in session["checks_attempted"]))

    pi = temp / "pi"
    jobs.add_device(pi, "win-offline", ["work-documents"])
    queued = jobs.submit_troubleshoot(
        pi, "win-offline", "The PC cannot connect",
        goal="Send the attachment", app="Mail", service="mail.example",
        request_id="offline-1",
    )
    check("offline PC with online Pi reports the actual knowledge boundary",
          queued["pc_offline"] and "cannot inspect" in queued["pi_can_establish"].casefold()
          and (pi / "queue" / f"{queued['job_id']}.json").exists())

    reply = jobs.answer_troubleshoot(
        pi, queued["job_id"], reply="same error", reply_id="offline-reply-1"
    )
    duplicate = jobs.answer_troubleshoot(
        pi, queued["job_id"], reply="same error", reply_id="offline-reply-1"
    )
    check("duplicate troubleshooting replies reuse the same durable reply",
          reply["existing"] is False and duplicate["existing"] is True
          and duplicate["reply_id"] == reply["reply_id"])

    cancel_ctx = Context(store)
    state, session = turn("job-cancel", {
        "symptom": "Internet is unavailable", "goal": "Open a site",
    }, cancel_ctx)
    state, result = turn("job-cancel", {
        "action": "cancel", "reply": None, "reply_id": "cancel-1",
    }, cancel_ctx)
    check("cancellation finishes without running another diagnostic",
          state == "completed" and result["summary"]["status"] == "cancelled")

    session = store.troubleshooting_session("job-timeout")
    state, session = turn("job-timeout", {
        "symptom": "Internet is unavailable", "goal": "Open a site",
    }, Context(store))
    session["updated"] = time.time() - troubleshoot.REPLY_TTL - 1
    store.save_troubleshooting_session("job-timeout", session)
    state, result = turn("job-timeout", {"reply": "yes", "reply_id": "late-1"}, Context(store))
    check("a late reply becomes an explicit timed-out handoff",
          state == "completed" and result["summary"]["status"] == "timed_out")

    wifi_calls = []
    duplicate_ctx = Context(store)
    with patch.object(
        troubleshoot.diagnostics, "wifi_link",
        side_effect=lambda: wifi_calls.append(1) or ok("wifi_link") | {"connected": True},
    ), patch.object(
        troubleshoot.diagnostics, "gateway_reachability",
        side_effect=lambda: ok("gateway") | {"reachable": True},
    ), patch.object(
        troubleshoot.diagnostics, "dns_resolve",
        side_effect=lambda host: ok("dns") | {"resolved": True},
    ), patch.object(
        troubleshoot.diagnostics, "service_reachability",
        side_effect=lambda host, port=443: ok("service_reachability") | {"reachable": True},
    ):
        turn("job-worker-duplicate", {
            "symptom": "Internet is slow", "goal": "Open a site",
            "device": "Craig PC", "service": "site.example",
        }, duplicate_ctx)
        turn("job-worker-duplicate", {"reply": "no", "reply_id": "dup-worker-1"}, duplicate_ctx)
        calls_after = len(wifi_calls)
        turn("job-worker-duplicate", {"reply": "no", "reply_id": "dup-worker-1"}, duplicate_ctx)
    check("duplicate worker reply does not repeat a diagnostic step",
          len(wifi_calls) == calls_after)

    print("\nCOMPLETE INTERACTION (exact prompts and replies)")
    for speaker, text in transcript:
        print(f"{speaker}: {text}")

    passed = sum(okay for _, okay, _ in RESULTS)
    print(f"RESULTS: {passed}/{len(RESULTS)} PASS")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
