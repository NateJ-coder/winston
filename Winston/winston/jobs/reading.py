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
from .. import calendars, mailtext
from ..outlook import ConnectionProblem, SignInRequired
from .azores import JobError

MAIL_KIND, CALENDAR_KIND = "outlook_read", "calendar"
LOCAL = timezone(timedelta(hours=2), "SAST")          # Johannesburg; South Africa has no daylight saving
TICK_MAIL = ("Reading your email isn’t switched on yet. On your PC, open Winston’s Settings, then “Email and calendar”, then "
             "“Choose exactly what I may use”. Tick “Read your emails” and press Connect Microsoft 365. "
             "Say or type “open that setting” at your PC and I’ll open it.")
TICK_CALENDAR = ("Your calendar isn’t connected yet. On your PC, open Winston’s Settings, then “Email and calendar”, and press "
                 "Connect Microsoft 365 with “See your appointments” ticked.")
TICK_SHARED = ("I can’t look in calendars other people share with you yet. On your PC, open Winston’s Settings, then “Email and calendar”, then "
               "“Choose exactly what I may use”. Tick “Shared calendars” and press “Update what I may use for this mailbox”. "
               "Microsoft then asks you. Say or type “open that setting” at your PC and I’ll open it.")
ASKED_SHARED = ("Microsoft hasn’t agreed yet that I look in shared calendars. In Settings, under “Email and calendar”, press the button that says "
                "“Update what I may use for this mailbox” and finish the Microsoft page. If it asks for an administrator, tell Nate.")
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
    day = midnight + timedelta(days=1 if "tomorrow" in when else -1 if "yesterday" in when else 0)
    if "morning" in when:
        return day, day + timedelta(hours=12)
    if "afternoon" in when:
        return day + timedelta(hours=12), day + timedelta(hours=18)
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
    return _read(job_id, found, "your inbox", unread, sender, subject, when, thread, f"the inbox of {mailbox}")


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


def _read(job_id, found, where, unread, sender, subject, when, thread, looked_in=""):
    looked_in = looked_in or f"the inbox of {where}"                 # kept with the answer, for "which mailbox was that?"
    emails = mailtext.shorten(found)
    for item in emails:                    # a time he can read, in his own time zone
        try:
            item["at"] = datetime.fromisoformat(item["at"].replace("Z", "+00:00")).astimezone(LOCAL).strftime("%a %d %b %H:%M")
        except ValueError:
            pass
    listed = [{key: item[key] for key in ("from", "at", "subject")} for item in emails]       # all that is kept
    if not emails:
        asked = " ".join(filter(None, ["unread" if unread else "", f"from {sender}" if sender else "", f"about {subject}" if subject else "", when]))
        return _said(job_id, MAIL_KIND, f"I found no emails {asked}".rstrip() + f" in {where}.", "completed", count=0, emails=[], looked_in=looked_in)
    count = len(emails)
    answer = _said(job_id, MAIL_KIND, f"Read {count} email{'' if count == 1 else 's'} from {where}.", "completed", count=count, emails=listed, looked_in=looked_in,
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


def events(found):
    """What calendars.gather() brought, as he hears it: his own time, and only a link that is plainly a meeting's."""
    out = []
    for event in found:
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
                    "calendar": event["calendar"], "own": event["own"],
                    "service": "Zoom" if "zoom.us" in join else "Teams" if "teams." in join else "Google Meet" if join else ""})
    return sorted(out, key=lambda item: item["starts"])


def period(when, start) -> str:
    """The time he asked about, for the end of a sentence."""
    part = next((word for word in ("morning", "afternoon") if word in when), "")
    for day in ("tomorrow", "yesterday"):
        if day in when:
            return f"{day} {part}".strip()
    if part:
        return "this " + part
    if start is not None and "week" in when:
        return "next week" if "next" in when else "this week"
    return "today" if "today" in when or "now" in when else "the coming week"


def _together(names) -> str:
    names = list(dict.fromkeys(names))
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1] if names else ""


def _where(rows) -> str:
    """The calendars this answer is about, short enough to be said each time: "your Section Alts calendar and the 2 shared ones"."""
    mains = [calendars.called(row) for row in rows if row["main"]]
    rest = [row for row in rows if not row["main"] and not row.get("unlisted")]
    if not mains or not rest:
        return _together(mains or [calendars.called(row) for row in rest[:4]])
    if len(rest) == 1:
        return _together([*mains, calendars.called(rest[0])])
    return _together([*mains, f"the {len(rest)} {'shared' if all(row['shared'] for row in rest) else 'other'} ones"])


def _unconnected(said) -> str:
    """A calendar that isn't in his Outlook at all, in the word he used for it."""
    if name := other.named(said):
        return {"fuzio": "fuzio.co.za", "proton": "Proton"}[name]
    found = re.search(r"\b(google|gmail|icloud|apple|yahoo)\b", said, re.I)
    return {"google": "Google", "gmail": "Google", "icloud": "iCloud", "apple": "Apple", "yahoo": "Yahoo"}[found[1].casefold()] if found else ""


def _pick(connector, said, ctx):
    """The calendars he means, or what to tell him instead. A calendar he named is never quietly swapped for his own."""
    if not said:
        rows = [row for row in calendars.listed(connector) if row["on"]]
        return rows, "" if rows else "All your calendars are switched off for me. You can switch them on in Settings, under “Email and calendar”."
    rows = calendars.everything(connector)
    can = _together([calendars.called(row) for row in rows if row["on"] and not row.get("unlisted")][:6])
    found = calendars.find(rows, said)
    if not found:
        unlisted = any(row.get("unlisted") for row in rows)
        if elsewhere := _unconnected(said):
            return [], f"Your {elsewhere} calendar isn’t connected to me, so I haven’t looked there. I can look in {can}." if can else f"Your {elsewhere} calendar isn’t connected to me."
        if unlisted:
            return [], "I couldn’t get the list of your calendars from Microsoft just now, so I haven’t looked in that one. Please ask me again in a minute."
        said = re.sub(r"(?i)^(?:my|the)\s+|\s*calendars?$", "", mailtext.clean(said, 60)).strip()
        more = "" if any(connector.may_read_shared(box) for box in connector.calendar_accounts()) else " If somebody shares it with you: " + _tick_shared(connector, ctx)
        return [], f"I don’t see a calendar called “{said}” in your Outlook. " + (f"I can look in {can}." if can else "") + more
    if any(row["on"] for row in found):
        return [row for row in found if row["on"]], ""
    row = found[0]
    if row["shared"] and not connector.may_read_shared(row["mailbox"]):
        return [], _tick_shared(connector, ctx)
    name = calendars.called(row)
    return [], f"{name[0].upper() + name[1:]} is switched off for me. You can switch it on in Settings, under “Email and calendar”."


def _tick_shared(connector, ctx) -> str:
    try:                                       # so that "open that setting" opens the right card
        ctx.w.store.enqueue_desktop_request(f"shared-calendars:{datetime.now():%Y%m%d%H%M%S%f}", "blocked_setting", {"card": "microsoft"})
    except AttributeError:
        pass
    return ASKED_SHARED if connector.standing("calendar_shared") in ("asking", "refused") else TICK_SHARED


def run_calendar(job_id, params, ctx):
    when, want = _text(params, "when", 40).casefold(), str(params.get("want", "list")).casefold()
    which = _text(params, "which") if "which" in params else ""
    named = _text(params, "calendar", 80) if "calendar" in params else ""
    connector, mailbox, problem = _mailbox(ctx, "calendar_read", "calendar_write")
    if problem or not mailbox:
        return _said(job_id, CALENDAR_KIND, problem or TICK_CALENDAR)
    now = datetime.now(LOCAL)
    when = when or ("today" if want == "list" else "")
    start, end = window(when, now)
    if want in ("next", "join") or start is None:
        start, end = now - timedelta(minutes=30 if want == "join" else 0), now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=8)
        when = ""
    words = [w for w in re.findall(r"\w+", which.casefold()) if w not in ("next", "the", "my", "meeting", "link", "zoom", "teams", "call", "one")]
    ctx.step("Looking at your calendar")
    rows, instead = _pick(connector, named, ctx)
    if instead:
        return _said(job_id, CALENDAR_KIND, instead, events=[])
    if not named and (want == "next" or (want == "join" and not words)):
        rows = [row for row in rows if not row["shared"]] or rows          # "my next meeting" is his, not somebody else's
    got = calendars.gather(connector, rows, start, end)
    if got.events is None:
        if isinstance(got.problem, SignInRequired):
            return _said(job_id, CALENDAR_KIND, ASKED_SHARED if all(row["shared"] for row in rows) else TICK_CALENDAR)
        # Said as it is. A failed job is only told as "ended failed", and would trouble Nate with a hiccup of Microsoft's.
        return _said(job_id, CALENDAR_KIND, f"I couldn’t read {_together([calendars.called(row) for row in got.failed][:4])}, so I can’t say what is on. {got.problem}", events=[])
    found = events(got.events)
    read = [row for row in rows if row not in got.failed]
    where, time_ = _where(read), period(when, start)
    but = f"I couldn’t read {_together([calendars.called(row) for row in got.failed][:4])} just now, so there may be more." if got.failed else ""
    # Kept with the answer, for "which calendar did you get that from?": what was really read, and what wasn't.
    looked_in = (_together([calendars.called(row) + (f" ({row['address']})" if row["main"] else "") for row in read])
                 + (f"; not {_together([calendars.called(row) for row in got.failed][:4])}, which couldn’t be read" if got.failed else ""))[:200]
    if want in ("next", "join"):
        found = [e for e in found if e["ends"] > now.timestamp() and e["at"]]
    if want == "join":
        found = sorted((e for e in found if e["link"] and all(w in e["subject"].casefold() for w in words)), key=lambda e: not e["own"])[:1]
        if not found:
            return _said(job_id, CALENDAR_KIND, " ".join(filter(None, [f"I can’t find a meeting with a link to join in {where} in the coming week.", but])), "completed", events=[], looked_in=looked_in)
        ctx.step("Opening the meeting")
        if ctx.simulated:
            return _said(job_id, CALENDAR_KIND, "This is practice, so nothing opens.", "completed", events=found)
        if not safe_link(found[0]["link"]) or not webbrowser.open(found[0]["link"]):
            raise JobError("I couldn’t open the meeting link on your PC.")
        return _said(job_id, CALENDAR_KIND, f"I’ve opened the {found[0]['service']} link for “{found[0]['subject']}” on your PC.", "completed",
                     events=found, opened=True, looked_in=looked_in)
    if want == "next":
        found = found[:1]
    if len(rows) == 1:
        found = [e | {"calendar": ""} for e in found]            # the answer already begins with its name
    count = len(found)
    if not count and got.failed:
        said = f"I found nothing in {where} for {time_}, but {but}"
    elif not count:
        said = f"There’s nothing in {where} for {time_}."
    else:
        said = f"{count} appointment{'' if count == 1 else 's'} in {where} for {time_}." + (" " + but if but else "")
    return _said(job_id, CALENDAR_KIND, said, "completed", events=found[:20], want=want, when=when, but=but, count=count, looked_in=looked_in,
                 lead=f"In {where}" + ("" if want == "next" else ", in the coming week" if time_ == "the coming week" else f", {time_}"))
