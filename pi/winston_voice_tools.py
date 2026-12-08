#!/usr/bin/env python3
"""Restricted ElevenLabs client-tool handlers backed by the local voice broker."""
from __future__ import annotations

import json
import logging

log = logging.getLogger(__name__)


def _failure():
    return {"task": None, "revision": None, "status": "failed", "spoken": "",
            "choices": [], "reason": "The requested search is unavailable."}


def register_client_tools(tools, broker):
    """Register only read-only search tools on a conversation-specific ClientTools object."""
    def safe(handler, allowed, required):
        def invoke(parameters):
            try:
                if not isinstance(parameters, dict) or set(parameters) - allowed or not required <= set(parameters):
                    return json.dumps(_failure())
                result = handler(parameters)
                return json.dumps(result)
            except Exception as exc:
                log.error("Voice client tool failed (%s)", type(exc).__name__)
                return json.dumps(_failure())
        return invoke

    def find(parameters):
        values = {key: parameters[key] for key in
                  ("description", "building", "unit", "year", "replaces", "separate")
                  if key in parameters}
        return broker.find_report(parameters["tool_call_id"], **values)

    tools.register("find_report", safe(
        find,
        {"tool_call_id", "description", "building", "unit", "year", "replaces", "separate"},
        {"tool_call_id"},
    ))
    tools.register("get_result", safe(
        lambda parameters: broker.get_result(parameters["task"]),
        {"tool_call_id", "task"}, {"tool_call_id", "task"},
    ))
    tools.register("cancel_task", safe(
        lambda parameters: broker.cancel_task(parameters["task"]),
        {"tool_call_id", "task"}, {"tool_call_id", "task"},
    ))
