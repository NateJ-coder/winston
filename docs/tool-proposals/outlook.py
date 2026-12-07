"""PROPOSAL, not wired in. Target: core/winston_core/outlook.py

Outlook email and calendar through Microsoft Graph, so it works with classic and new Outlook alike.
There is no send function, and no way to invite other people.

`graph(method, path, body=None, headers=None) -> dict` is supplied by the caller. It owns the sign-in and
keeps the token in the Windows or Pi credential store. Sign in once, in his default browser.
"""
from __future__ import annotations

import base64
from datetime import datetime, timedelta
from urllib.parse import quote, urlencode

from winston_core.casememory import LOCAL_TZ

SMALL_FILE = 3 * 1024 * 1024          # Graph needs an upload session from this size
# IDs that survive when he moves a message to another folder.
STABLE = {"Prefer": 'IdType="ImmutableId"'}
LOCAL = {"Prefer": 'IdType="ImmutableId", outlook.timezone="South Africa Standard Time"'}


class OutlookProblem(ValueError):
    """The message is written to be spoken."""


class Outlook:
    def __init__(self, graph, mailbox: str | None = None, signature: str = ""):
        self.graph = graph
        self.base = f"/users/{quote(mailbox)}" if mailbox else "/me"       # a shared mailbox needs its own permission
        self.signature = signature

    # -------------------------------------------------------------- reading
    def recent(self, search: str | None = None, limit: int = 10) -> dict:
        """Newest first. Reading this way leaves unread email unread."""
        query = {"$top": limit, "$select": "id,conversationId,subject,from,receivedDateTime,isRead,bodyPreview,hasAttachments"}
        if search:
            query["$search"] = '"' + search.replace("\\", " ").replace('"', " ") + '"'      # cannot be combined with $orderby
        else:
            query["$orderby"] = "receivedDateTime desc"
        found = self.graph("GET", f"{self.base}/messages?{urlencode(query)}", headers=STABLE)
        items = sorted(found["value"], key=lambda m: m["receivedDateTime"], reverse=True)
        return {"messages": items, "more": "@odata.nextLink" in found}

    # -------------------------------------------------------------- drafts
    def draft_reply(self, message: dict, body: str, attachments=(), again: bool = False) -> dict:
        """Put a reply in his Drafts folder, inside the same conversation."""
        files = [(f["name"], f["data"]) for f in attachments]
        big = [name for name, data in files if len(data) >= SMALL_FILE]
        if big:
            raise OutlookProblem(f"{big[0]} is too big for me to attach yet.")
        if not again:
            # Covers a retry after a lost connection, and a reply he has already started himself.
            conversation = message["conversationId"].replace("'", "''")
            query = urlencode({"$filter": f"conversationId eq '{conversation}'", "$select": "id,subject"})
            existing = self.graph("GET", f"{self.base}/mailFolders/drafts/messages?{query}", headers=STABLE)["value"]
            if existing:
                return {"outcome": "needs_input", "draft_id": existing[0]["id"],
                        "say": "There's already a draft reply to that. Shall I make a separate one?"}
        # Do not count on Graph adding his Outlook signature: it comes from settings.
        text = body.rstrip() + (f"\n\n{self.signature}" if self.signature else "")
        draft = self.graph("POST", f"{self.base}/messages/{quote(message['id'])}/createReply", {"comment": text}, STABLE)
        for name, data in files:
            self.graph("POST", f"{self.base}/messages/{quote(draft['id'])}/attachments", {
                "@odata.type": "#microsoft.graph.fileAttachment", "name": name,
                "contentBytes": base64.b64encode(data).decode()}, STABLE)
        # Read it back: report what Outlook has, not what was asked for.
        query = urlencode({"$select": "id,subject,toRecipients,isDraft,webLink", "$expand": "attachments($select=name,size)"})
        saved = self.graph("GET", f"{self.base}/messages/{quote(draft['id'])}?{query}", headers=STABLE)
        if not saved["isDraft"] or sorted(a["name"] for a in saved["attachments"]) != sorted(n for n, _ in files):
            raise OutlookProblem("The draft didn't save properly. Please check it in Outlook before using it.")
        people = [r["emailAddress"].get("name") or r["emailAddress"]["address"] for r in saved["toRecipients"]]
        count = len(files)
        extra = f", with {count} attachment{'s' if count > 1 else ''}" if count else ""
        return {"outcome": "completed", "draft_id": saved["id"], "link": saved["webLink"],
                "say": f"It's in your Drafts, to {' and '.join(people)}{extra}. Have a look and press Send when you're happy."}

    # -------------------------------------------------------------- calendar
    def events(self, start: datetime, end: datetime) -> list[dict]:
        query = urlencode({"startDateTime": _aware(start).isoformat(), "endDateTime": _aware(end).isoformat(), "$top": 100,
                           "$orderby": "start/dateTime", "$select": "id,subject,start,end,showAs,isAllDay,isCancelled,location"})
        path, found = f"{self.base}/calendarView?{query}", []
        while path:                             # nextLink is a full address; `graph` must accept only its own host
            page = self.graph("GET", path, headers=LOCAL)
            found += page["value"]
            path = page.get("@odata.nextLink")
        return [e for e in found if not e["isCancelled"]]

    def free_times(self, start: datetime, end: datetime, minutes: int = 60, hours=(8, 17), count: int = 2) -> list[datetime]:
        """The first few gaps in working hours, on weekdays, starting on the hour or half hour."""
        busy = [(_graph_time(e["start"]), _graph_time(e["end"])) for e in self.events(start, end) if e["showAs"] != "free"]
        at, need, out = _aware(start), timedelta(minutes=minutes), []
        if at.minute % 30 or at.second or at.microsecond:
            at = at.replace(second=0, microsecond=0) + timedelta(minutes=30 - at.minute % 30)
        while at + need <= _aware(end) and len(out) < count:
            close = at.replace(hour=hours[1], minute=0)
            clash = any(b[0] < at + need and b[1] > at for b in busy)
            if at.weekday() < 5 and at.hour >= hours[0] and at + need <= close and not clash:
                out.append(at)
                at += need
            else:
                at += timedelta(minutes=30)
        return out

    def add_event(self, request_id: str, subject: str, start: datetime, end: datetime) -> dict:
        """His own calendar only. Adding attendees makes Outlook email them at once, so that is not possible here."""
        clash = [e["subject"] for e in self.events(start, end) if e["showAs"] != "free" and e["subject"] != subject]
        event = self.graph("POST", f"{self.base}/events", {
            "subject": subject, "transactionId": request_id,               # lets Outlook drop a repeated request
            "start": {"dateTime": _aware(start).replace(tzinfo=None).isoformat(), "timeZone": "South Africa Standard Time"},
            "end": {"dateTime": _aware(end).replace(tzinfo=None).isoformat(), "timeZone": "South Africa Standard Time"}}, LOCAL)
        when = _aware(start).strftime("%A at %H:%M")
        return {"outcome": "completed", "event_id": event["id"], "clashes": clash,
                "say": f"{subject} is in your calendar for {when}." + (f" It overlaps with {clash[0]}." if clash else "")}


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=LOCAL_TZ) if value.tzinfo is None else value.astimezone(LOCAL_TZ)


def _graph_time(value: dict) -> datetime:
    return datetime.fromisoformat(value["dateTime"][:19]).replace(tzinfo=LOCAL_TZ)
