# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp>=1.20,<2"]
# ///
"""Local Claude MCP adapter for Winston's one-message Outlook acceptance check."""
import json
import os
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener

from mcp.server.fastmcp import FastMCP

server = FastMCP("Winston Outlook")


@server.tool()
def index_one_inbox_email(mailbox: str = "craig@sectionalts.co") -> dict:
    """Check Winston's connected work inbox and locally index one message's metadata."""
    home = Path(os.environ.get("WINSTON_HOME") or Path(os.environ["LOCALAPPDATA"]) / "Winston" / "Companion")
    try:
        info = json.loads((home / "instance.json").read_text(encoding="utf-8"))
        url = f"http://127.0.0.1:{int(info['port'])}/api/outlook-check-one"
        req = Request(
            url,
            data=json.dumps({"mailbox": mailbox}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Winston-Token": info["token"]},
        )
        with build_opener(ProxyHandler({})).open(req, timeout=60) as response:
            result = json.load(response)
    except (OSError, ValueError, KeyError, URLError):
        return {"error": "Open the current Winston Windows app and check the selected profile."}
    if result.get("error"):
        return {"error": result["error"]}
    return {key: result[key] for key in ("mailbox", "indexed", "result")}


if __name__ == "__main__":
    server.run(transport="stdio")
