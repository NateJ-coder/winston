"""What Winston asks before he does something, in plain words. Used by his PC, and by the page on his phone."""
from __future__ import annotations

import json
import re

QUICK = {"screen_open_file", "screen_point", "screen_observe", "screen_watch", "screen_describe_latest", "file_ocr"}   # the Pi gives these a minute
LABELS = {
    "site": "Website", "task": "Task", "mailbox": "From", "to": "To", "cc": "Copy to", "bcc": "Hidden copy to", "subject": "Subject",
    "body": "Message", "attachments": "Attached", "ref": "File", "name": "New name", "changes": "Changes", "screen": "Screen",
    "display": "Screen", "question": "Question", "duration": "Seconds", "interval": "Seconds between looks", "foreground": "Only the window in front",
    "symptom": "Problem", "goal": "You were trying to", "app": "App", "service": "Service", "bandwidth_url": "Speed test address",
    "action": "What it is", "tool": "Tool", "does": "It would", "reaches": "It would use", "reason": "Why", "version": "Exact version",
    "route": "Saved way of doing it", "from_job": "Prepared in", "folder": "Folder",
}
ASKS = {
    "browser_task": ("{task}", "I'll do this on {site} in my own window. I stop before anything is paid, approved, sent or deleted."),
    "outlook_confirmed_send": ("Send this email?", "It goes to these people exactly as it’s shown here."),
    "screen_open_file": ("Open {file}?", "It opens on your screen."),
    "file_edit_copy": ("Make a changed copy of {file}?", "Your original stays as it is."),
    "file_ocr": ("Read the scan {file}?", "I read it here on this PC."),
    "screen_observe": ("Look at your screen once?", "I take one picture of the screen to answer the question."),
    "screen_watch": ("Watch your screen for a short while?", "I stop by myself when the time is up."),
    "screen_point": ("Show you where to click?", "I look at the window in front once, then dim the screen and put a box around the right spot. I don't click anything."),
    "workshop_allow": ("{tool}: may I?", "A small tool I made myself wants this. It runs sealed off from your files, and your yes covers only what is listed here."),
    "screen_describe_latest": ("Look at the part of the screen you chose?", "I only look at the part you selected."),
    "troubleshoot": ("Look into this problem?", "I only check things. I don't change anything."),
}


def _plain(value) -> str:
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, list):
        return "\n".join(_plain(v) for v in value)
    if isinstance(value, dict):
        if "find" in value and "replace" in value:
            return f"“{value['find']}” becomes “{value['replace']}”"
        if set(value) >= {"name", "value"}:
            return f"{value['name']}: {value['value']}"
        return ", ".join(f"{k.replace('_', ' ')}: {_plain(v)}" for k, v in value.items())
    text = str(value)
    return text.split("#sha256=")[0]


def _file(ref) -> str:
    return re.split(r"[/\\:]", _plain(ref))[-1] or "this file"


def approval_view(row: dict, now: float, sends: bool = False) -> dict:
    """One request. Every detail he is agreeing to is listed, including any this file has no words for."""
    tool, inputs = row["tool"], (row.get("action") or {}).get("inputs") or {}
    title, about = ASKS.get(tool, (tool.replace("_", " ").capitalize() + "?", ""))
    words = {"task": _plain(inputs.get("task", "")), "site": _plain(inputs.get("site", "the website")), "file": _file(inputs.get("ref", "")), "tool": _plain(inputs.get("tool", ""))}
    if tool == "browser_task" and inputs.get("address"):
        about = "I haven't used {site} for you before. Check that the name is right. I'll do this in my own window, you sign in yourself, and I stop before anything is paid, approved, sent or deleted."
    if tool == "workshop_allow" and inputs.get("action") == "walk_through":
        title, about = "Shall I walk you through this: {tool}?", "Say yes only if you asked me yourself just now. I'll give you one step at a time."
    elif tool == "workshop_allow":
        keeps = inputs.get("action") == "tool_keep"
        title = "Keep the “{tool}” tool?" if keeps else "Let my “{tool}” tool use " + ", ".join(re.sub(r"[{}]", "", p) for p in map(str, inputs.get("reaches") or []))[:160] + "?"
        about = "I'd use it again without asking, for exactly this." if keeps else about
    if sends and tool in ("screen_observe", "screen_watch", "screen_describe_latest", "screen_point"):
        about += " The picture is sent to Claude to work out the answer."
    rows = []
    for key, value in inputs.items():
        if value in (None, "", []) or key == "device" or (tool == "browser_task" and key in ("task", "site")) or (tool == "outlook_confirmed_send" and key == "from_job"):
            continue
        if key == "details" and isinstance(value, list) and all(isinstance(v, dict) and {"name", "value"} <= set(v) for v in value):
            rows += [[str(v["name"]).replace("_", " ").capitalize(), _plain(v["value"])] for v in value]
        else:
            rows.append([LABELS.get(key, key.replace("_", " ").capitalize()), _plain(value)])
    status = row["status"]
    if status == "pending" and now - row["created"] > (60 if tool in QUICK else 600):
        status = "expired"
    return {"id": row["id"], "title": title.format(**words), "about": about.format(**words), "rows": rows, "state": status,
            "yes": "Send it" if tool == "outlook_confirmed_send" else "", "no": "Don't send it" if tool == "outlook_confirmed_send" else "",
            "at": row["created"], "exact": json.dumps(row.get("action"), indent=2, ensure_ascii=False), "request": row.get("request_id", "")}
