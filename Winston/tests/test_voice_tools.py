"""Client-tool registration without a provider connection or physical audio."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pi"))
import winston_voice_tools as voice_tools


class Registry:
    def __init__(self):
        self.handlers = {}

    def register(self, name, handler):
        self.handlers[name] = handler


class VoiceToolTests(unittest.TestCase):
    def setUp(self):
        self.registry = Registry()
        self.broker = Mock()
        self.broker.find_report.return_value = {"status": "working"}
        self.broker.get_result.return_value = {"status": "done"}
        self.broker.cancel_task.return_value = {"status": "superseded"}
        voice_tools.register_client_tools(self.registry, self.broker)

    def test_only_read_only_handlers_and_call_id_are_forwarded(self):
        self.assertEqual(set(self.registry.handlers), {"find_report", "get_result", "cancel_task"})
        response = self.registry.handlers["find_report"]({
            "tool_call_id": "id-1", "description": "Azores", "unit": "3", "year": 2022,
        })
        self.assertEqual(json.loads(response)["status"], "working")
        self.broker.find_report.assert_called_once_with("id-1", description="Azores", unit="3", year=2022)
        self.registry.handlers["get_result"]({"tool_call_id": "id-2", "task": "t-1"})
        self.broker.get_result.assert_called_once_with("t-1")

    def test_unexpected_fields_and_missing_ids_never_reach_broker(self):
        for request in ({"description": "Report"},
                        {"tool_call_id": "id", "description": "Report", "approved": True},
                        {"tool_call_id": "id", "description": "Report", "conversation": "another"}):
            self.assertEqual(json.loads(self.registry.handlers["find_report"](request))["status"], "failed")
        self.broker.find_report.assert_not_called()

    def test_exception_message_never_reaches_provider(self):
        self.broker.find_report.side_effect = RuntimeError("private path and contents")
        response = self.registry.handlers["find_report"]({"tool_call_id": "id", "description": "Report"})
        self.assertEqual(json.loads(response)["status"], "failed")
        self.assertNotIn("private", response)


if __name__ == "__main__":
    unittest.main()
