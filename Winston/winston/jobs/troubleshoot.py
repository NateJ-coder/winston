"""Durable, one-step-at-a-time troubleshooting session."""
from __future__ import annotations

import re
import time

from .. import diagnostics, screenbundle, screenvision
from .azores import JobError, NeedsInput

KIND = "troubleshoot"
REPLY_TTL = 20 * 60
CANCEL = re.compile(r"^(cancel|stop|nevermind|never mind)$", re.I)


def run(job_id, params, ctx):
    session = ctx.w.store.troubleshooting_session(job_id)
    if session and params.get("reply_id") == session.get("last_reply_id"):
        return _wait(session, ctx, session.get("question") or "What changed?")
    if session:
        if time.time() - session["updated"] > REPLY_TTL and params.get("reply_id"):
            session = _complete(
                session, "timed_out",
                "The troubleshooting reply expired. Start a new session if the problem still exists."
            )
            _save(job_id, session, ctx)
            return _result(job_id, session)
    else:
        session = _new(params)

    action = str(params.get("action") or "").strip().casefold()
    reply = str(params.get("reply") or "").strip()
    if action == "cancel" or CANCEL.fullmatch(reply):
        session = _complete(session, "cancelled", "Troubleshooting stopped by request.")
        _save(job_id, session, ctx)
        return _result(job_id, session)
    if reply or action:
        session["last_reply_id"] = params.get("reply_id")
        _reply(session, reply, action)
        if session["status"] == "needs_input":
            session["status"] = "active"

    while True:
        step = session["step"]
        if step == "choose_path":
            _advance_from_symptom(session)
            continue
        if step.startswith("ask_"):
            question = _ask(session, step)
            session["question"] = question
            session["status"] = "needs_input"
            _save(job_id, session, ctx)
            _wait(session, ctx, question)
        if step.startswith("check_"):
            _run_check(session, step)
            if session.get("status") == "needs_input":
                question = session["question"] or "What changed?"
                _save(job_id, session, ctx)
                _wait(session, ctx, question)
            continue
        if step == "screen_permission":
            session["question"] = (
                "May I take one screenshot of the foreground app to read the exact visible error? "
                "No other display will be captured."
            )
            session["status"] = "needs_input"
            session["step"] = "screen_consent"
            _save(job_id, session, ctx)
            _wait(session, ctx, session["question"])
        if step == "screen_capture":
            _capture_screen(session, ctx)
            continue
        if step == "watch_permission":
            session["question"] = (
                "May I watch one short sequence on this app for up to 15 seconds? "
                f"When you reply yes, I will start immediately. {_watch_instruction(session)} "
                "I will tell you when watching ends."
            )
            session["status"] = "needs_input"
            session["step"] = "watch_consent"
            _save(job_id, session, ctx)
            _wait(session, ctx, session["question"])
        if step == "watch_screen":
            _watch_screen(session, ctx)
            continue
        if step == "verify_outcome":
            session["question"] = (
                f"Please try the original task again now: {session['goal']}. "
                "Did it succeed completely?"
            )
            session["status"] = "needs_input"
            session["step"] = "outcome_reply"
            _save(job_id, session, ctx)
            _wait(session, ctx, session["question"])
        if step == "verify_issue":
            session["status"] = "needs_input"
            session["question"] = session.get("question") or (
                "Try one action that addresses the finding above, then tell me what changed."
            )
            _save(job_id, session, ctx)
            _wait(session, ctx, session["question"])
        if step in ("resolved", "handoff"):
            _save(job_id, session, ctx)
            return _result(job_id, session)
        raise JobError(f"Invalid troubleshooting state: {step}")


def _new(params):
    symptom = _required(params, "symptom")
    return {
        "job_kind": KIND,
        "status": "active",
        "step": "choose_path",
        "category": None,
        "symptom": symptom,
        "device": _text(params.get("device")),
        "app": _text(params.get("app")),
        "goal": _text(params.get("goal")),
        "service": _text(params.get("service")),
        "service_port": params.get("service_port") or 443,
        "bandwidth_url": _text(params.get("bandwidth_url")),
        "reported": [],
        "observed": [],
        "possible_explanations": [],
        "checks_attempted": [],
        "attempts": 0,
        "unhelpful_checks": 0,
        "question": None,
        "last_reply_id": None,
        "screen_offer": None,
        "created": time.time(),
        "updated": time.time(),
    }


def _advance_from_symptom(session):
    text = " ".join([session["symptom"], session["app"], session["goal"]]).casefold()
    if any(x in text for x in ("wifi", "internet", "network", "connection", "slow", "offline")):
        session["category"] = "connectivity"
        session["step"] = "ask_device" if not session["device"] else (
            "ask_service" if not session["service"] else "check_wifi"
        )
    elif any(x in text for x in ("crash", "app", "button", "attach", "error", "screen", "interface")):
        session["category"] = "app"
        session["step"] = "ask_app" if not session["app"] else (
            "ask_action" if not session["goal"] else "ask_visible"
        )
    else:
        session["category"] = "system"
        session["step"] = "ask_app" if not session["app"] else (
            "ask_action" if not session["goal"] else "check_process"
        )


def _ask(session, step):
    questions = {
        "ask_device": "Which device is affected?",
        "ask_service": "Which website, cloud service, or address is not working?",
        "ask_app": "Which app is affected?",
        "ask_action": "What were you trying to do when it failed?",
        "ask_visible": "What exact message or visible change did you see?",
        "ask_bandwidth": (
            "Connectivity works, but your report is about speed. May I run a bounded bandwidth "
            "test? It will use a small amount of the connection and download no more than 8 MB."
        ),
        "ask_exact_error": "Please give me the exact error message, or say 'select' if you want to select it on screen.",
        "ask_recent_selection": (
            "A recent screen selection is still available. May I use that selection instead of "
            "taking another screenshot?"
        ),
        "ask_duplicate_status": (
            "Before retrying, check the destination's Sent, Pending, Outbox or completed status. "
            "What does it currently show?"
        ),
    }
    return questions[step]


def _reply(session, reply, action):
    step = session["step"]
    normal = " ".join(reply.casefold().split())
    session["reported"].append({"reply": reply, "action": action, "at": time.time()})
    session["attempts"] += 1

    if step == "ask_device":
        session["device"] = reply
        session["step"] = "ask_service" if not session["service"] else "check_wifi"
    elif step == "ask_service":
        session["service"] = reply
        session["step"] = "check_wifi"
    elif step == "ask_app":
        session["app"] = reply
        session["step"] = "ask_action" if not session["goal"] else "ask_visible"
    elif step == "ask_action":
        session["goal"] = reply
        session["step"] = "ask_visible"
    elif step == "ask_visible":
        session["reported"].append({"visible": reply, "at": time.time()})
        recent = screenbundle.latest()
        session["step"] = (
            "ask_recent_selection"
            if recent and recent.get("kind") == "screen_selection"
            else "screen_permission"
        )
    elif step == "ask_recent_selection":
        decision = _consent_decision(normal, "reuse selection")
        if decision == "affirmative":
            recent = screenbundle.latest()
            if recent and recent.get("kind") == "screen_selection":
                session["checks_attempted"].append({
                    "check": "screen_describe_latest", "available": True,
                    "reused_existing": True, "bundle_expires": recent.get("expires"),
                })
                texts = [
                    item.get("text", "")
                    for item in (recent.get("preload") or {}).get("items", [])
                    if item.get("text")
                ]
                session["observed"].append({
                    "source": "screen_describe_latest",
                    "visible_text": "\n".join(texts)[:1500],
                })
                session["step"] = "watch_permission" if "click" in session["goal"].casefold() else "verify_issue"
            else:
                session["observed"].append({
                    "unavailable": "recent selection", "reason": "The prior selection expired."
                })
                session["step"] = "screen_permission"
        elif decision in ("negative", "deferred"):
            session["step"] = "screen_permission"
        else:
            session["question"] = "May I reuse the recent selection now? Reply 'yes, reuse it' or 'no'."
            session["step"] = "ask_recent_selection"
    elif step == "screen_consent":
        decision = _consent_decision(normal, "capture screenshot")
        if decision == "affirmative" and action != "deny_screen":
            session["step"] = "screen_capture"
        elif decision == "ambiguous":
            session["question"] = "I have not captured anything. May I take one screenshot now? Reply 'yes, capture it' or 'no'."
            session["step"] = "screen_consent"
        else:
            session["observed"].append({
                "capture_started": False,
                "result": "Screen capture was not started; permission was denied or deferred.",
            })
            session["step"] = "ask_exact_error"
    elif step == "watch_consent":
        decision = _consent_decision(normal, "start watching")
        if decision == "affirmative" and action != "deny_screen":
            session["step"] = "watch_screen"
        elif decision == "ambiguous":
            session["question"] = "Watching has not started. Do you want me to start watching now? Reply 'yes, start watching' or 'no'."
            session["step"] = "watch_consent"
        else:
            session["observed"].append({
                "watch_started": False,
                "result": "Screen watching was not started; permission was denied or deferred.",
            })
            session["step"] = "ask_exact_error"
    elif step == "ask_bandwidth":
        decision = _consent_decision(normal, "run bandwidth test")
        if decision == "affirmative" and action != "deny_bandwidth":
            session["step"] = "check_bandwidth"
        elif decision == "ambiguous":
            session["question"] = "No bandwidth test has started. May I run it now? Reply 'yes, run the test' or 'no'."
            session["step"] = "ask_bandwidth"
        else:
            session["observed"].append({
                "finding": "No bandwidth measurement was taken.",
                "why": "Permission not given or no bounded test URL was supplied.",
            })
            session["step"] = "verify_outcome"
    elif step == "ask_exact_error":
        session["reported"].append({"exact_error": reply, "at": time.time()})
        session["step"] = "watch_permission" if normal in ("watch", "sequence") else "verify_outcome"
    elif step == "ask_duplicate_status":
        decision = _delivery_decision(normal)
        if decision == "completed":
            _complete(session, "resolved", "The existing action completed; no duplicate retry was needed.")
        elif decision == "not_sent":
            session["observed"].append({"delivery_status": "not_sent"})
            session["question"] = (
                "It has not been sent. Perform the original send action once now, "
                "then tell me what the status shows."
            )
            session["step"] = "verify_issue"
        elif decision == "pending":
            session["observed"].append({"delivery_status": "pending"})
            _complete(session, "handoff", "The action is still pending; another retry was correctly withheld.")
        elif decision == "uncertain_delivery":
            session["observed"].append({"delivery_status": "uncertain_delivery"})
            _complete(
                session, "handoff",
                "The system reports sent, but delivery to the recipient is not confirmed; "
                "Winston will not retry and risk a duplicate.",
            )
        else:
            session["question"] = (
                "Please give the exact delivery status: sent, not sent, pending, "
                "or sent but not received."
            )
            session["step"] = "ask_duplicate_status"
    elif step == "outcome_reply":
        decision = _outcome_decision(normal)
        if decision == "success":
            _complete(session, "resolved", "Craig confirmed the original task succeeded.")
        elif decision == "continued_failure":
            session["unhelpful_checks"] += 1
            session["step"] = "screen_permission" if session["category"] == "app" and session["unhelpful_checks"] == 1 \
                else "handoff"
            if session["step"] == "handoff":
                _complete(session, "handoff", "No useful automated check remains.")
        elif decision == "uncertain_delivery":
            session["observed"].append({"outcome": "uncertain_delivery"})
            _complete(
                session, "handoff",
                "Success was not confirmed at the destination; another send could create a duplicate.",
            )
        else:
            session["question"] = (
                "Did the original task itself succeed? Reply 'yes, it succeeded' "
                "or 'no, the same error occurred'."
            )
            session["step"] = "outcome_reply"
    elif step == "verify_issue":
        decision = _action_result_decision(normal)
        if decision == "changed":
            if _could_duplicate(session):
                session["step"] = "ask_duplicate_status"
            else:
                session["step"] = "verify_outcome"
        elif decision == "unchanged":
            session["step"] = "handoff"
            _complete(session, "handoff", "The proposed action did not resolve the original symptom.")
        else:
            session["question"] = "What changed after that action? Reply 'it changed' or 'same error'."
            session["step"] = "verify_issue"
    else:
        session["step"] = "handoff"
        _complete(session, "handoff", "The reply did not match the current question.")


def _run_check(session, step):
    if step == "check_wifi":
        result = diagnostics.wifi_link()
        _record_check(session, result)
        if not result["available"]:
            session["step"] = "check_gateway"
        elif not result.get("connected"):
            session["step"] = "verify_issue"
            session["question"] = "Reconnect Wi-Fi, wait until it shows connected, then tell me when it is connected."
            _needs_manual(session)
        else:
            session["step"] = "check_gateway"
    elif step == "check_gateway":
        result = diagnostics.gateway_reachability()
        _record_check(session, result)
        session["step"] = "verify_issue" if result["available"] and not result["ok"] else "check_dns"
        if session["step"] == "verify_issue":
            session["question"] = "Check the router or wired connection, then tell me if the local gateway becomes reachable."
            _needs_manual(session)
    elif step == "check_dns":
        result = diagnostics.dns_resolve(_service_host(session))
        _record_check(session, result)
        if not result["available"]:
            session["step"] = "check_service"
        elif not result["ok"]:
            session["step"] = "handoff"
            _complete(
                session, "handoff",
                f"DNS did not resolve {_service_host(session)}; a successful ping would not establish bandwidth."
            )
        else:
            session["step"] = "check_service"
    elif step == "check_service":
        result = diagnostics.service_reachability(_service_host(session), int(session.get("service_port") or 443))
        _record_check(session, result)
        if result["available"] and not result["ok"]:
            session["step"] = "verify_issue"
            session["question"] = "The service endpoint is not currently reachable. Retry the original task once; if the status is uncertain, check before retrying."
            _needs_manual(session)
        elif "slow" in session["symptom"].casefold():
            session["step"] = "ask_bandwidth"
        else:
            session["step"] = "verify_outcome"
    elif step == "check_bandwidth":
        url = _text(session.get("bandwidth_url"))
        result = diagnostics.bandwidth_test(url)
        _record_check(session, result)
        session["step"] = "verify_outcome"
    elif step in ("check_process", "check_service_process"):
        name = session["app"]
        result = (
            diagnostics.process_status(name)
            if step == "check_process"
            else diagnostics.service_status(name)
        )
        _record_check(session, result)
        if not result["available"]:
            session["step"] = "check_resources"
        elif step == "check_process" and not result["running"]:
            session["step"] = "verify_issue"
            session["question"] = f"{name} is not running. Open it normally, then tell me if the original task works."
            _needs_manual(session)
        else:
            session["step"] = "check_resources"
    elif step == "check_resources":
        result = diagnostics.resource_pressure()
        _record_check(session, result)
        if result["available"] and result["disk_free_percent"] < 5:
            session["step"] = "handoff"
            _complete(session, "handoff", "Disk space is critically low; freeing space needs an explicit change action.")
        else:
            session["step"] = "check_errors"
    elif step == "check_errors":
        result = diagnostics.recent_errors(session["app"])
        _record_check(session, result)
        session["step"] = "screen_permission"
    else:
        raise JobError(f"Unknown diagnostic check: {step}")


def _capture_screen(session, ctx):
    if not ctx.w.cfg.get("screen_analysis_enabled"):
        session["observed"].append({
            "unavailable": "screen_observe",
            "reason": "Screen analysis permission is disabled; this does not establish a software fault.",
        })
        session["step"] = "ask_exact_error"
        return
    try:
        capture = screenvision.inspect_screen(
            foreground=True, question="Read the visible error and describe the current app state."
        )
    except screenvision.ScreenAnalysisError as exc:
        session["observed"].append({"unavailable": "screen_observe", "reason": str(exc)})
        session["step"] = "ask_exact_error"
        return
    text = str(capture.get("text") or "").strip()
    session["checks_attempted"].append({
        "check": "screen_observe", "available": True,
        "foreground": True, "width": capture["width"], "height": capture["height"],
    })
    if text:
        session["observed"].append({
            "source": "screen_observe", "visible_text": text[:1000],
            "window_title": capture.get("window_title", ""),
        })
        session["step"] = "watch_permission" if "click" in session["goal"].casefold() else "verify_issue"
        if session["step"] == "verify_issue":
            session["question"] = (
                f"I saw: {text[:240]}. Try the single next action that addresses that message, "
                "then tell me what changed."
            )
            session["status"] = "needs_input"
    else:
        session["observed"].append({
            "source": "screen_observe", "result": "OCR unclear or no useful text captured."
        })
        session["step"] = "ask_exact_error"


def _watch_screen(session, ctx):
    instruction = _watch_instruction(session)
    if not instruction:
        instruction = "Perform the failing action once, then stop when the result or error appears."
    ctx.log(f"Watching starts now for 15 seconds. {instruction}")
    try:
        ctx.desktop_request(
            f"troubleshoot-watch:{session.get('last_reply_id')}", "watch_screen",
            {"duration": 15, "interval": 1}, timeout=20,
        )
    except JobError as exc:
        session["observed"].append({"unavailable": "screen_watch", "reason": str(exc)})
        session["step"] = "ask_exact_error"
        return
    bundle = screenbundle.latest()
    if not bundle or bundle.get("kind") != "screen_watch":
        session["observed"].append({"unavailable": "screen_watch", "reason": "No fresh watch bundle was produced"})
        session["step"] = "ask_exact_error"
        return
    ocr_text = "\n".join(item.get("text", "") for item in (bundle.get("preload") or {}).get("items", []))
    session["checks_attempted"].append({
        "check": "screen_watch", "available": True, "frames": len(bundle.get("frames", [])),
        "instruction": instruction,
    })
    if ocr_text.strip():
        session["observed"].append({"source": "screen_watch", "visible_text": ocr_text[:2000]})
        session["step"] = "verify_issue"
        session["question"] = (
            f"Watching is finished. I saw: {ocr_text[:300]}. "
            "What did the app do immediately after the final click?"
        )
        _needs_manual(session)
    else:
        session["observed"].append({"source": "screen_watch", "result": "No readable error was captured."})
        session["step"] = "ask_exact_error"


def _record_check(session, result):
    session["checks_attempted"].append(result)
    if result.get("available"):
        if result.get("ok") is True:
            session["observed"].append({"finding": f"{result['check']} succeeded", "details": result})
        elif result.get("ok") is False:
            session["observed"].append({"finding": f"{result['check']} did not succeed", "details": result})
            explanations = {
                "wifi_link": "The PC may not currently have an active Wi-Fi link.",
                "gateway": "The local route or router may be unavailable.",
                "dns": "The DNS resolver or configured DNS service may be failing.",
                "service_reachability": "The service, an outbound restriction, or an upstream provider may be unavailable.",
                "process_status": "The expected process may not be running.",
                "service_status": "The named Windows service may be stopped.",
                "bandwidth": "The endpoint or connection may not sustain the expected throughput.",
            }
            if result["check"] in explanations:
                session["possible_explanations"].append({
                    "explanation": explanations[result["check"]],
                    "basis": result["check"],
                })
    else:
        session["observed"].append({
            "unavailable": result["check"], "reason": result.get("reason", "Check unavailable"),
        })
        session["unhelpful_checks"] += 1


def _needs_manual(session):
    session["status"] = "needs_input"


def _wait(session, ctx, question):
    ctx.progress("needs_input", question)
    _save(None, session, ctx)  # updated persisted again by caller below when job_id is absent
    raise NeedsInput(question)


def _save(job_id, session, ctx):
    session["updated"] = time.time()
    ctx.w.store.save_troubleshooting_session(job_id or ctx.job["id"], session)


def _complete(session, status, message):
    session["status"] = status
    session["outcome"] = message
    session["step"] = "resolved" if status == "resolved" else "handoff"
    session["question"] = None
    return session


def _result(job_id, session):
    resolved = session["status"] == "resolved"
    status = "completed" if resolved or session["status"] in ("cancelled", "timed_out") else "partial"
    return {
        "job_id": job_id,
        "kind": KIND,
        "job_status": status,
        "headline": session.get("outcome") or "Troubleshooting handoff prepared.",
        "summary": {
            "action": "troubleshoot",
            "status": session["status"],
            "resolved": resolved,
            "category": session["category"],
            "symptom": session["symptom"],
            "goal": session["goal"],
            "device": session["device"],
            "app": session["app"],
            "reported": session["reported"],
            "observed": session["observed"],
            "possible_explanations": session["possible_explanations"],
            "checks_attempted": session["checks_attempted"],
            "attempts": session["attempts"],
            "outcome": session.get("outcome"),
            "evidence_needed": _evidence_needed(session),
        },
    }


def _evidence_needed(session):
    if session["status"] == "resolved":
        return []
    if session["category"] == "app":
        return ["exact visible message", "selected region or one short watched sequence"]
    if session["category"] == "connectivity":
        return ["service/address being used", "whether a bounded throughput test is approved"]
    return ["exact process/service name", "permission to read the requested diagnostic source"]


def _service_host(session):
    value = session.get("service") or ""
    if "://" in value:
        value = re.sub(r"^\w+://", "", value).split("/")[0]
    return value.split(":")[0].strip()


def _watch_instruction(session):
    goal = session["goal"].casefold()
    if "attach" in goal:
        return "Click Attach, choose the file, and stop when the message appears."
    if "send" in goal or "submit" in goal:
        return "Perform the send action once, then stop at the status message. Do not retry it."
    if "open" in goal:
        return "Open the item once, then stop when the application changes or an error appears."
    return "Perform the failing action once, then stop when the result or error appears."


def _could_duplicate(session):
    goal = session["goal"].casefold()
    return any(word in goal for word in ("send", "submit", "pay", "publish", "order", "email"))


def _consent_decision(text: str, request: str) -> str:
    """Question-specific affirmative decision; qualifiers cannot grant consent."""
    normal = " ".join(text.casefold().replace(",", " ").split())
    if any(token in normal for token in (
        "don't", "do not", "not now", "wait", "later", "until", "after ",
        "but ", "hold on", "not yet", "same error",
    )):
        return "deferred"
    if re.fullmatch(r"(yes|yeah|yep|sure|ok|okay)", normal):
        return "affirmative"
    allowed = {
        "capture screenshot": r"(yes|yeah|yep|ok|okay|sure).*(capture|take|screenshot).*",
        "start watching": r"(yes|yeah|yep|ok|okay|sure).*(start|watch|begin).*",
        "run bandwidth test": r"(yes|yeah|yep|ok|okay|sure).*(run|test|bandwidth).*",
        "reuse selection": r"(yes|yeah|yep|ok|okay|sure).*(reuse|selection|use it).*",
    }
    pattern = allowed.get(request)
    if pattern and re.fullmatch(pattern, normal):
        return "affirmative"
    if re.fullmatch(r"(no|nope|not allowed|don.t)", normal):
        return "negative"
    return "ambiguous"


def _outcome_decision(text: str) -> str:
    normal = " ".join(text.casefold().replace(",", " ").split())
    if any(phrase in normal for phrase in (
        "hasn't been received", "has not been received", "not received",
        "uncertain", "not sure", "don't know", "do not know",
        "says sent but", "sent but",
    )):
        return "uncertain_delivery"
    if any(phrase in normal for phrase in (
        "same error", "still error", "still broken", "didn't work",
        "did not work", "failed", "not yet", "no it", "no,",
    )):
        return "continued_failure"
    if re.fullmatch(
        r"(yes|yes it (worked|succeeded|sent successfully)|yes that worked|"
        r"it (worked|succeeded|sent successfully)|sent successfully|successfully sent|"
        r"the (task|send) (worked|succeeded)|resolved)",
        normal,
    ):
        return "success"
    if "yes" in normal and any(word in normal for word in (
        "worked", "succeeded", "successful", "successfully", "sent",
    )):
        return "success"
    return "ambiguous"


def _delivery_decision(text: str) -> str:
    normal = " ".join(text.casefold().replace(",", " ").split())
    if any(phrase in normal for phrase in (
        "sent but not received", "sent but the recipient", "hasn't been received",
        "has not been received", "not received", "says sent but",
    )):
        return "uncertain_delivery"
    if any(phrase in normal for phrase in (
        "hasn't been sent", "has not been sent", "not sent", "failed to send",
    )):
        return "not_sent"
    if any(word in normal for word in ("pending", "processing", "queued", "outbox")):
        return "pending"
    if re.fullmatch(
        r"(yes[, ]+)?(sent|it (says )?sent|it sent successfully|sent successfully|"
        r"successfully sent|completed|delivered)",
        normal,
    ):
        return "completed"
    return "ambiguous"


def _action_result_decision(text: str) -> str:
    normal = " ".join(text.casefold().replace(",", " ").split())
    if any(phrase in normal for phrase in (
        "same error", "same problem", "nothing changed", "unchanged",
        "still broken", "didn't work", "did not work", "no change",
    )):
        return "unchanged"
    if re.fullmatch(
        r"(it changed|changed|yes it changed|now it works|that worked|it worked|resolved)",
        normal,
    ):
        return "changed"
    return "ambiguous"


def _required(params, name):
    value = _text(params.get(name))
    if not value:
        raise JobError(f"Missing '{name}'")
    return value


def _text(value):
    return value.strip() if isinstance(value, str) else ""
