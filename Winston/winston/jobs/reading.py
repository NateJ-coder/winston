"""Reading his email and his calendar for him. Nothing here sends, changes or deletes anything.

What other people wrote is untrusted: it goes back to the desk unit to be read to him once and is kept nowhere on this PC.
The job's own record holds only who each email is from, its subject and its date.
"""
from __future__ import annotations

import re
import webbrowser
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from .. import mailbox as other
from .. import mailtext
from ..outlook import ConnectionProblem, SignInRequired
from .azores import JobError

MAIL_KIND, CALENDAR_KIND = "outlook_read", "calendar"
LOCAL = timezone(timedelta(hours=2), "SAST")          # Johannesburg; South Africa has no daylight saving
TICK_MAIL = ("Reading your email isn’t switched on yet. On your PC, open Winston’s Settings, then “Email and calendar”, then "
             "“Choose exactly what I may use”. Tick “Read your emails” and press Connect Microsoft 365. "
             "Say or type “open that setting” at your PC and I’ll open it.")
TICK_CALENDAR = ("Your calendar isn’t connected yet. On your PC, open Winston’s Settings, then “Email and calendar”, and press "
                 "Connect Microsoft 365 with “See your appointments” ticked.")
SIGN_IN = "You’re not signed in to Microsoft on your PC. Open Winston’s Settings, then “Email and calendar”, and press Connect Microsoft 365."
MEETING_HOSTS = ("zoom.us", "teams.microsoft.com", "teams.live.com", "meet.google.com")


def _said(job_id, kind, said, status="partial", **more):
    return {"job_id": job_id, "kind": kind, "job_status": status, "headline": said, "summary": {"action": kind, "headline": said, **more}}


def _text(params, key, most=120):
    value = params.get(key, "")
    if not isinstance(value, str) or len(value) > most:
        raise JobError("Tell me which emails you mean in a few words.")
    value = value.strip()
    return "" if value.casefold() in ("any", "anyone", "anything", "all", "none", "no", "-") else value


def window(when: str, now: datetime):
    """From and until, for the few plain ways he says when. (None, None) is any time."""
    when, midnight = when.casefold().strip(), now.replace(hour=0, minute=0, second=0, microsecond=0)
    if "morning" in when:
        return midnight, midnight + timedelta(hours=12)
    if "afternoon" in when:
        return midnight + timedelta(hours=12), midnight + timedelta(hours=18)
    if "yesterday" in when:
        return midnight - timedelta(days=1), midnight
    if "tomorrow" in when:
        return midnight + timedelta(days=1), midnight + timedelta(days=2)
    if "next week" in when:
        start = midnight + timedelta(days=7 - now.weekday())
        return start, start + timedelta(days=7)
    if "week" in when:
        return midnight - timedelta(days=now.weekday()), midnight + timedelta(days=7 - now.weekday())
    if "today" in when or "now" in when:
        return midnight, midnight + timedelta(days=1)
    return None, None


def _mailbox(ctx, *capabilities):
    connector = getattr(ctx.w, "m365", None)
    if connector is None or not connector.signed_in():
        return connector, None, SIGN_IN
    return connector, connector.account_for(*capabilities), ""


def run_mail(job_id, params, ctx):
    sender, subject, when = _text(params, "sender"), _text(params, "subject"), _text(params, "when", 40)
    unread, want = str(params.get("unread", "")).casefold() in ("yes", "true", "unread"), str(params.get("want", "latest")).casefold()
    since, until = window(when, datetime.now(LOCAL))
    wanted = _text(params, "mailbox", 80) if "mailbox" in params else ""
    if other.named(wanted) or (wanted and other.here(ctx.w.cfg).find(wanted)):
        return _other(job_id, ctx, wanted, since, until, unread, sender, subject, want, when)
    connector, mailbox, problem = _mailbox(ctx, "outlook_read")
    if problem or not mailbox:
        return _said(job_id, MAIL_KIND, problem or TICK_MAIL)
    thread = "thread" in want or "conversation" in want
    ctx.step("Looking in your inbox")
    try:
        found = connector.read_mail(mailbox, since=since, until=until, unread=unread, sender=sender, subject=subject,
                                    most=1 if want.startswith("latest") or want == "one" else mailtext.MOST, thread=thread)
    except SignInRequired:                 # ticked, but Microsoft hasn't been asked yet: connecting again asks it
        return _said(job_id, MAIL_KIND, TICK_MAIL)
    except ConnectionProblem as exc:
        raise JobError(str(exc)) from None
    return _read(job_id, found, "your inbox", unread, sender, subject, when, thread)


def _other(job_id, ctx, wanted, since, until, unread, sender, subject, want, when):
    """One of his other mailboxes (fuzio.co.za, or Proton through the Bridge), read the same way and under the same rule:
    what other people wrote is read to him once and kept nowhere."""
    boxes = other.here(ctx.w.cfg)
    box = boxes.find(wanted)
    if box is None:
        from .. import settingshelp
        try:                                   # so that "open that setting" opens the card where a mailbox is added
            ctx.w.store.enqueue_desktop_request("mailbox-card:" + job_id, "blocked_setting", {"card": settingshelp.SETTINGS["mailbox"][2]})
        except AttributeError:
            pass
        return _said(job_id, MAIL_KIND, settingshelp.mailbox_guide(other.named(wanted) if hasattr(other, "named") else ""))
    ctx.step("Looking in " + box["address"])
    try:
        found = boxes.read(box, since=since, until=until, unread=unread, sender=sender, subject=subject,
                           most=1 if want.startswith("latest") or want == "one" else mailtext.MOST)
    except other.Problem as exc:
        return _said(job_id, MAIL_KIND, str(exc))
    return _read(job_id, found, box["address"], unread, sender, subject, when, False)


def _read(job_id, found, where, unread, sender, subject, when, thread):
    emails = mailtext.shorten(found)
    for item in emails:                    # a time he can read, in his own time zone
        try:
            item["at"] = datetime.fromisoformat(item["at"].replace("Z", "+00:00")).astimezone(LOCAL).strftime("%a %d %b %H:%M")
        except ValueError:
            pass
    listed = [{key: item[key] for key in ("from", "at", "subject")} for item in emails]       # all that is kept
    if not emails:
        asked = " ".join(filter(None, ["unread" if unread else "", f"from {sender}" if sender else "", f"about {subject}" if subject else "", when]))
        return _said(job_id, MAIL_KIND, f"I found no emails {asked}".rstrip() + f" in {where}.", "completed", count=0, emails=[])
    count = len(emails)
    answer = _said(job_id, MAIL_KIND, f"Read {count} email{'' if count == 1 else 's'} from {where}.", "completed", count=count, emails=listed,
                   thread=thread)
    answer["_carry"] = {"emails": emails}          # their words: sent to the desk unit once, never stored (worker._execute)
    return answer


# ------------------------------------------------------------------ calendar
def link(event: dict) -> str:
    """The address to join the meeting, when it is plainly one of the meeting services. Anything else is left out."""
    place = event.get("location") or {}
    for value in ((event.get("onlineMeeting") or {}).get("joinUrl"), event.get("onlineMeetingUrl"), place.get("locationUri"),
                  *re.findall(r"https://[^\s<>\"')\]]+", str(place.get("displayName") or ""))):
        if isinstance(value, str) and safe_link(value):
            return value.strip()
    return ""


def safe_link(value: str) -> bool:
    try:
        parts = urlparse(value.strip())
    except ValueError:
        return False
    host = (parts.hostname or "").casefold()
    return (parts.scheme == "https" and not parts.username and len(value) < 600 and not re.search(r"[\s\"'<>\\^`{|}]", value.strip())
            and any(host == known or host.endswith("." + known) for known in MEETING_HOSTS))


def events(connector, mailbox, start, end):
    out = []
    for event in connector.agenda(mailbox, start, end):
        if event.get("isCancelled"):
            continue
        whole = bool(event.get("isAllDay"))
        begins = datetime.fromisoformat(event["start"]["dateTime"][:19])
        finishes = datetime.fromisoformat(event["end"]["dateTime"][:19])
        if not whole:                              # Microsoft sends UTC unless asked otherwise
            begins, finishes = (moment.replace(tzinfo=timezone.utc).astimezone(LOCAL) for moment in (begins, finishes))
        else:
            begins, finishes = begins.replace(tzinfo=LOCAL), finishes.replace(tzinfo=LOCAL)
        join = link(event)
        place = mailtext.clean((event.get("location") or {}).get("displayName"), 80)
        out.append({"day": begins.strftime("%A %d %B"), "date": begins.date().isoformat(), "at": "" if whole else begins.strftime("%H:%M"),
                    "until": "" if whole else finishes.strftime("%H:%M"), "starts": begins.timestamp(), "ends": finishes.timestamp(),
                    "subject": mailtext.clean(event.get("subject"), 120) or "Appointment",
                    "where": "" if "https://" in place else place, "link": join,
                    "service": "Zoom" if "zoom.us" in join else "Teams" if "teams." in join else "Google Meet" if join else ""})
    return sorted(out, key=lambda item: item["starts"])


def run_calendar(job_id, params, ctx):
    when, want = _text(params, "when", 40), str(params.get("want", "list")).casefold()
    which = _text(params, "which") if "which" in params else ""
    connector, mailbox, problem = _mailbox(ctx, "calendar_read", "calendar_write")
    if problem or not mailbox:
        return _said(job_id, CALENDAR_KIND, problem or TICK_CALENDAR)
    now = datetime.now(LOCAL)
    start, end = window(when or ("today" if want == "list" else ""), now)
    if want in ("next", "join") or start is None:
        start, end = now - timedelta(minutes=30 if want == "join" else 0), now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=8)
    ctx.step("Looking at your calendar")
    try:
        found = events(connector, mailbox, start, end)
    except SignInRequired:
        return _said(job_id, CALENDAR_KIND, TICK_CALENDAR)
    except ConnectionProblem as exc:
        raise JobError(str(exc)) from None
    if want in ("next", "join"):
        found = [e for e in found if e["ends"] > now.timestamp() and e["at"]]
    if want == "join":
        words = [w for w in re.findall(r"\w+", which.casefold()) if w not in ("next", "the", "my", "meeting", "link", "zoom", "teams", "call", "one")]
        found = [e for e in found if e["link"] and all(w in e["subject"].casefold() for w in words)][:1]
        if not found:
            return _said(job_id, CALENDAR_KIND, "I can’t find a meeting with a link to join in the coming week.", "completed", events=[])
        ctx.step("Opening the meeting")
        if ctx.simulated:
            return _said(job_id, CALENDAR_KIND, "This is practice, so nothing opens.", "completed", events=found)
        if not safe_link(found[0]["link"]) or not webbrowser.open(found[0]["link"]):
            raise JobError("I couldn’t open the meeting link on your PC.")
        return _said(job_id, CALENDAR_KIND, f"I’ve opened the {found[0]['service']} link for “{found[0]['subject']}” on your PC.", "completed",
                     events=found, opened=True)
    if want == "next":
        found = found[:1]
    count = len(found)
    return _said(job_id, CALENDAR_KIND, f"{count} appointment{'' if count == 1 else 's'} found.", "completed", events=found[:20], want=want, when=when)
