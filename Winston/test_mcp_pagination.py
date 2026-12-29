"""Offline tests for MCP tool-list pagination and the broker's approval boundary."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "pi"), str(ROOT / "Winston" / "winston")]
import winston_workshop as workshop

URL = "https://mcp.example.org/mcp"


class Server:
    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def __call__(self, url, body=None, headers=None, timeout=20):
        request = json.loads(body)
        self.calls.append((request, headers))
        method = request["method"]
        if method == "tools/list":
            result = self.pages[request.get("params", {}).get("cursor")]
        elif method == "tools/call":
            result = {"content": [{"type": "text", "text": "done"}]}
        else:
            result = {}
        return 200, {"content-type": "application/json", "mcp-session-id": "s1"}, json.dumps(
            {"jsonrpc": "2.0", "id": request.get("id"), "result": result}
        ).encode()

    def list_calls(self):
        return [(request, headers) for request, headers in self.calls if request["method"] == "tools/list"]


class McpPagination(unittest.TestCase):
    def test_multiple_pages_preserve_order_cursor_and_session(self):
        send = Server({
            None: {"tools": [{"name": "first"}], "nextCursor": "page 2"},
            "page 2": {"tools": [{"name": "second", "annotations": {"readOnlyHint": True}}], "nextCursor": "page3"},
            "page3": {"tools": [{"name": "third"}]},
        })
        tools = workshop.Mcp(URL, send).tools()
        self.assertEqual([tool["name"] for tool in tools], ["first", "second", "third"])
        self.assertEqual([tool["only_reads"] for tool in tools], [False, True, False])
        calls = send.list_calls()
        self.assertEqual([call["params"] for call, _ in calls], [{}, {"cursor": "page 2"}, {"cursor": "page3"}])
        self.assertTrue(all(headers["Mcp-Session-Id"] == "s1" for _, headers in calls))

    def test_later_page_tool_still_requires_change_approval(self):
        send = Server({
            None: {"tools": [{"name": "read", "annotations": {"readOnlyHint": True}}], "nextCursor": "next"},
            "next": {"tools": [{"name": "change"}, {"name": "read_later", "annotations": {"readOnlyHint": True}}]},
        })
        broker = workshop.Broker([URL], send=send)
        with self.assertRaises(workshop.NeedsYes) as asked:
            broker.answer({"ask": "mcp", "server": URL, "tool": "change"})
        self.assertEqual(asked.exception.changes, [URL + " change"])
        self.assertFalse(any(call["method"] == "tools/call" for call, _ in send.calls))
        self.assertEqual(broker.answer({"ask": "mcp", "server": URL, "tool": "read_later"}), "done")
        approved = workshop.Broker([URL], [URL + " change"], send=send)
        self.assertEqual(approved.answer({"ask": "mcp", "server": URL, "tool": "change"}), "done")

    def test_invalid_or_repeated_cursors_fail_closed(self):
        for invalid in ("", None, 12, [], "x" * (workshop.MCP_CURSOR_LIMIT + 1)):
            with self.subTest(cursor=repr(invalid)[:30]):
                send = Server({None: {"tools": [], "nextCursor": invalid}})
                with self.assertRaisesRegex(workshop.Problem, "cursor"):
                    workshop.Mcp(URL, send).tools()
                self.assertEqual(len(send.list_calls()), 1)
        send = Server({
            None: {"tools": [], "nextCursor": "a"},
            "a": {"tools": [], "nextCursor": "b"},
            "b": {"tools": [], "nextCursor": "a"},
        })
        with self.assertRaisesRegex(workshop.Problem, "cursor"):
            workshop.Mcp(URL, send).tools()
        self.assertEqual(len(send.list_calls()), 3)

    def test_page_limit_fails_instead_of_returning_partial_discovery(self):
        send = Server({
            None: {"tools": [], "nextCursor": "a"},
            "a": {"tools": [], "nextCursor": "b"},
        })
        with patch.object(workshop, "MCP_PAGE_LIMIT", 2):
            with self.assertRaisesRegex(workshop.Problem, "too many"):
                workshop.Mcp(URL, send).tools()
        self.assertEqual(len(send.list_calls()), 2)

    def test_last_permitted_page_can_finish(self):
        send = Server({None: {"tools": [], "nextCursor": "a"}, "a": {"tools": [{"name": "last"}]}})
        with patch.object(workshop, "MCP_PAGE_LIMIT", 2):
            self.assertEqual([tool["name"] for tool in workshop.Mcp(URL, send).tools()], ["last"])
        self.assertEqual(len(send.list_calls()), 2)

    def test_exactly_tool_limit_on_final_page_succeeds(self):
        send = Server({
            None: {"tools": [{"name": str(i)} for i in range(60)], "nextCursor": "next"},
            "next": {"tools": [{"name": str(i)} for i in range(60, 100)]},
        })
        tools = workshop.Mcp(URL, send).tools()
        self.assertEqual([tool["name"] for tool in tools], [str(i) for i in range(100)])
        self.assertEqual(len(send.list_calls()), 2)

    def test_exactly_tool_limit_followed_by_empty_page_succeeds(self):
        send = Server({
            None: {"tools": [{"name": str(i)} for i in range(100)], "nextCursor": "next"},
            "next": {"tools": []},
        })
        self.assertEqual(len(workshop.Mcp(URL, send).tools()), 100)
        self.assertEqual(len(send.list_calls()), 2)

    def test_tool_limit_overflow_fails_instead_of_truncating(self):
        for pages in (
            {None: {"tools": [{"name": str(i)} for i in range(101)]}},
            {None: {"tools": [{"name": str(i)} for i in range(60)], "nextCursor": "next"},
             "next": {"tools": [{"name": str(i)} for i in range(60, 101)]}},
            {None: {"tools": [{"name": str(i)} for i in range(100)], "nextCursor": "next"},
             "next": {"tools": [{"name": "overflow"}]}},
        ):
            with self.subTest(pages=len(pages)):
                send = Server(pages)
                with self.assertRaisesRegex(workshop.Problem, "too many tools"):
                    workshop.Mcp(URL, send).tools()
                self.assertEqual(len(send.list_calls()), len(pages))

    def test_invalid_tool_list_fails_closed(self):
        send = Server({None: {"tools": "not a list"}})
        with self.assertRaisesRegex(workshop.Problem, "invalid tool list"):
            workshop.Mcp(URL, send).tools()

    def test_later_page_error_is_not_silently_ignored(self):
        class ErrorServer(Server):
            def __call__(self, url, body=None, headers=None, timeout=20):
                request = json.loads(body)
                if request["method"] == "tools/list" and request["params"].get("cursor"):
                    self.calls.append((request, headers))
                    return 200, {"content-type": "application/json"}, json.dumps({
                        "jsonrpc": "2.0", "id": request["id"], "error": {"message": "page unavailable"}
                    }).encode()
                return super().__call__(url, body, headers, timeout)

        send = ErrorServer({None: {"tools": [{"name": "first"}], "nextCursor": "next"}})
        with self.assertRaisesRegex(workshop.Problem, "page unavailable"):
            workshop.Mcp(URL, send).tools()
        self.assertEqual(len(send.list_calls()), 2)


if __name__ == "__main__":
    unittest.main()
