"""Which calendar he looked in, his own and the shared ones, from his words at the desk to the sentence he hears.

REAL:   the gateway, the job gate as its own program, the PC's worker, the calendar job, the switches in Settings.
PLAYED: Microsoft (it answers only what it was asked for with the right permission), and Claude's choice of tool.
"""
from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import unquote

import test_signin as desk                      # the same desk, desk unit and PC (its own tests are not run here)
from winston import calendars, outlook  # noqa: E402
from winston.jobs import reading  # noqa: E402

ME = outlook.MAILBOX
TODAY = datetime.now(reading.LOCAL).replace(hour=0, minute=0, second=0, microsecond=0)
PAGE = 2                                        # Microsoft gives a list in small pages here, so that every page is needed


def event(subject, day, hour, uid="", **more):
    at = lambda h: {"dateTime": (TODAY + timedelta(days=day, hours=h)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.0000000")}
    return {"subject": subject, "start": at(hour), "end": at(hour + 1), "iCalUId": uid or subject, "sensitivity": "normal", **more}


class Microsoft:
    """Four calendars in his Outlook, and one person whose calendar isn't in the list. `broken` ones answer with a refusal."""

    def __init__(self):
        me, zerilda = {"name": "Craige", "address": ME}, {"name": "Zerilda Hattingh", "address": "zerilda@sectionalts.co"}
        self.listed = [{"id": "c-main", "name": "Calendar", "owner": me, "isDefaultCalendar": True}, {"id": "c-sa", "name": "South Africa holidays", "owner": me},
                       {"id": "c-mnt", "name": "Maintenance", "owner": {"name": "Admin", "address": "admin@sectionalts.co"}},
                       {"id": "c-zer", "name": "Calendar", "owner": zerilda}]
        self.events = {"c-main": [], "c-sa": [], "c-mnt": [], "c-zer": [], "boardroom@sectionalts.co": []}
        self.broken, self.asked = set(), []

    def __call__(self, token, path, params=None, method="GET", payload=None, prefer_text=False):
        assert method == "GET", "nothing in a calendar is ever changed"
        path, _, query = unquote(path).partition("?")
        self.asked.append((path, token))
        self_, _, rest = path.removeprefix("/users/").partition("/")
        if rest == "calendars":
            if "list" in self.broken:
                raise outlook.TemporaryConnectionProblem("Microsoft is temporarily unavailable. Please retry.")
            return self.page(path, self.listed, query)
        if rest == "calendar":
            if self_ in self.broken or self_ not in self.events:
                raise outlook.ConnectionProblem("Microsoft did not allow this selected resource.")
            return {"id": "x", "name": "Calendar", "owner": {"name": "Boardroom", "address": self_}}
        assert rest.endswith("calendarView"), path
        which = rest.split("/")[1] if rest.startswith("calendars/") else "c-main" if self_ == ME else self_
        shared = which in ("c-mnt", "c-zer") or "@" in which
        if which in self.broken or (shared and "Calendars.Read.Shared" not in token):
            raise outlook.ConnectionProblem("Microsoft did not allow this selected resource.")
        if params:
            self.window = (params["startDateTime"], params["endDateTime"])
        start, end = (datetime.fromisoformat(t).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S") for t in self.window)
        return self.page(path, [e for e in self.events[which] if start <= e["start"]["dateTime"][:19] < end], query)

    @staticmethod
    def page(path, rows, query):
        at = int(query.removeprefix("$skip=") or 0) if query else 0
        more = {"@odata.nextLink": f"{outlook.GRAPH}{path}?$skip={at + PAGE}"} if len(rows) > at + PAGE else {}
        return {"value": [dict(row) for row in rows[at:at + PAGE]]} | more


class Desk(unittest.TestCase):
    """What he hears."""
    setUpClass = classmethod(desk.SignedIn.setUpClass.__func__)
    tearDownClass = classmethod(desk.SignedIn.tearDownClass.__func__)
    sees, looks, hear = desk.SignedIn.sees, desk.SignedIn.looks, desk.SignedIn.hear

    def setUp(self):
        desk.SignedIn.setUp(self)
        self.box, self.microsoft = self.app.outlook, Microsoft()
        self.worker.m365 = self.box                                            # as main.py does when Winston starts
        for p in (patch.object(self.box, "_token", lambda _id, scopes: " ".join(scopes)), patch.object(outlook, "graph", self.microsoft)):
            p.start()
            self.addCleanup(p.stop)
        self.box.calendars_file.unlink(missing_ok=True)
        self.tick("calendar_read", "calendar_shared")

    def tick(self, *capabilities, **states):
        self.box.registry[outlook._account_key(ME)] = {"state": "signed_in", "mailbox": ME, "capabilities": {
            c: {"requested": True, "state": states.get(c, "verified")} for c in capabilities}}

    def put(self, which, *events):
        self.microsoft.events[which] = list(events)

    def ask(self, words="What's on today?", when="today", want="list", calendar="all", tool="read_calendar", **args):
        self.said.clear()
        self.g.dialogue = Mock(plan=lambda *a, **k: (tool, args or {"when": when, "want": want, "calendar": calendar}))
        self.assertTrue(desk.ww.desk_request(self.g, {"op": "say", "text": words, "him": True})["ok"])
        self.hear()
        desk.until(lambda: len(self.hear()) > 1, what=f"the answer; he heard {self.said}")
        self.assertEqual(self.cards, [], "looking in a calendar asks nothing")
        return self.said[-1]

    def record(self):
        """What Winston can tell him when he asks "which calendar was that from?": taken from the job's own report."""
        with self.g.store.connect() as db:
            detail = db.execute("SELECT detail FROM records ORDER BY at DESC LIMIT 1").fetchone()[0]
        return detail.split("Where: ")[1].split("\n")[0]

    def test_his_own_calendar_is_named(self):
        self.tick("calendar_read")
        self.put("c-main", event("Trustees", 0, 14, location={"displayName": "Boardroom"}), event("Bank", 0, 9), event("Lunch", 0, 12))
        self.assertEqual(self.ask(), "In your Section Alts calendar, today: 3 appointments. 09:00 to 10:00: Bank. 12:00 to 13:00: Lunch. 14:00 to 15:00: Trustees at Boardroom.")
        self.assertEqual({path for path, _ in self.microsoft.asked}, {f"/users/{ME}/calendarView"}, "without the tick, nothing else is even listed")
        self.assertFalse([t for _, t in self.microsoft.asked if "Shared" in t])

    def test_nothing_on_is_a_sentence_with_the_calendar_and_the_day(self):
        self.tick("calendar_read")
        self.assertEqual(self.ask(), "There’s nothing in your Section Alts calendar for today.")
        self.assertEqual(self.ask("And tomorrow?", "tomorrow"), "There’s nothing in your Section Alts calendar for tomorrow.")
        self.assertEqual(self.ask("Tomorrow morning?", "tomorrow morning"), "There’s nothing in your Section Alts calendar for tomorrow morning.")
        self.assertEqual(self.ask("Next week?", "next week"), "There’s nothing in your Section Alts calendar for next week.")
        self.assertEqual(self.ask("When is my next meeting?", "any", "next"), "There’s nothing in your Section Alts calendar for the coming week.")

    def test_shared_calendars_come_in_order_of_time_with_their_name(self):
        self.put("c-main", event("Trustees", 0, 10, "u-1"))
        self.put("c-mnt", event("Geyser at Genesis", 0, 8), event("Trustees", 0, 10, "u-1"), event("Lift service", 0, 15))
        self.put("c-zer", event("Dentist", 0, 9, sensitivity="private", location={"displayName": "Dr Naidoo"}, onlineMeeting={"joinUrl": "https://zoom.us/j/9"}), event("Leave form", 0, 16))
        self.put("c-sa", event("A holiday", 0, 11))
        said = self.ask()
        self.assertEqual(said, "In your Section Alts calendar and the 2 shared ones, today: 5 appointments. In the Maintenance calendar, 08:00 to 09:00: Geyser at Genesis. "
                               "In Zerilda Hattingh’s calendar, 09:00 to 10:00: busy. 10:00 to 11:00: Trustees. In the Maintenance calendar, 15:00 to 16:00: Lift service. "
                               "In Zerilda Hattingh’s calendar, 16:00 to 17:00: Leave form.")
        self.assertEqual(self.record(), f"your Section Alts calendar ({ME}), the Maintenance calendar and Zerilda Hattingh’s calendar")
        kept = b"".join(f.read_bytes() for f in desk.TMP.rglob("*") if f.is_file() and f.suffix != ".lock")      # both the PC's and the desk unit's own files
        self.assertIn(b"Leave form", kept)
        for private in (b"Dentist", b"Naidoo", b"zoom.us/j/9"):
            self.assertNotIn(private, kept)

    def test_one_that_can_not_be_read_is_named_and_the_day_is_never_called_empty(self):
        self.put("c-main", event("Trustees", 0, 10))
        self.microsoft.broken = {"c-mnt"}
        self.assertEqual(self.ask(), "In your Section Alts calendar and Zerilda Hattingh’s calendar, today: 1 appointment. 10:00 to 11:00: Trustees. "
                                     "I couldn’t read the Maintenance calendar just now, so there may be more.")
        self.assertEqual(self.record(), f"your Section Alts calendar ({ME}) and Zerilda Hattingh’s calendar; not the Maintenance calendar, which couldn’t be read")
        self.put("c-main")
        self.assertEqual(self.ask(), "I found nothing in your Section Alts calendar and Zerilda Hattingh’s calendar for today, but I couldn’t read the Maintenance calendar just now, so there may be more.")
        self.microsoft.broken = {"list"}
        self.assertEqual(self.ask(), "I found nothing in your Section Alts calendar for today, but I couldn’t read your other calendars just now, so there may be more.")
        self.microsoft.broken = {"c-main", "c-mnt", "c-zer"}
        said = self.ask()
        self.assertIn("I couldn’t read your Section Alts calendar", said)
        self.assertNotIn("nothing in", said)

    def test_one_he_names_is_the_only_one_read(self):
        self.put("c-main", event("Trustees", 0, 10))
        self.put("c-mnt", event("Lift service", 0, 15))
        self.put("c-zer", event("Leave form", 0, 16))
        self.assertEqual(self.ask("What's in the maintenance calendar today?", calendar="Maintenance"), "In the Maintenance calendar, today: 1 appointment. 15:00 to 16:00: Lift service.")
        for heard in ("Zerilda", "Zerilda's calendar", "zerelda"):
            self.assertEqual(self.ask("What does Zerilda have today?", calendar=heard), "In Zerilda Hattingh’s calendar, today: 1 appointment. 16:00 to 17:00: Leave form.")
        self.assertEqual(self.ask("What's in my own calendar today?", calendar="my own"), "In your Section Alts calendar, today: 1 appointment. 10:00 to 11:00: Trustees.")

    def test_one_that_is_not_connected_is_never_answered_from_another(self):
        self.put("c-main", event("Trustees", 0, 10))
        proton = "Your Proton calendar isn’t connected to me, so I haven’t looked there. I can look in your Section Alts calendar, the Maintenance calendar and Zerilda Hattingh’s calendar."
        self.assertEqual(self.ask("What's in my Proton calendar today?", calendar="Proton"), proton)
        self.assertEqual(self.ask("What's in my Proton calendar today?", calendar="all"), proton, "also when the model lost the name")
        self.assertIn("Your fuzio.co.za calendar isn’t connected to me", self.ask("And the fuzio calendar?", calendar="fuzio"))
        self.assertIn("I don’t see a calendar called “Rugby” in your Outlook. I can look in your Section Alts calendar", self.ask("The rugby calendar?", calendar="the Rugby calendar"))
        self.assertIn("The South Africa holidays calendar is switched off for me.", self.ask("Holidays?", calendar="South Africa holidays"))
        self.microsoft.broken = {"list"}
        self.assertIn("I couldn’t get the list of your calendars from Microsoft just now", self.ask("The rugby calendar?", calendar="Rugby"))

    def test_without_the_tick_or_without_microsofts_yes_he_hears_what_is_missing(self):
        self.tick("calendar_read")
        said = self.ask("What's in the maintenance calendar?", calendar="Maintenance")
        self.assertEqual(said, reading.TICK_SHARED)
        self.assertIn("Tick “Shared calendars”", said)
        self.assertFalse([p for p, _ in self.microsoft.asked if "c-mnt" in p])
        self.tick("calendar_read", "calendar_shared", calendar_shared="needs_consent")
        self.assertEqual(self.ask("What's in the maintenance calendar?", calendar="Maintenance"), reading.ASKED_SHARED)
        self.put("c-main", event("Trustees", 0, 10))
        self.assertEqual(self.ask(), "In your Section Alts calendar, today: 1 appointment. 10:00 to 11:00: Trustees.")

    def test_his_next_meeting_is_his_own_and_a_link_opens_from_any_he_reads(self):
        self.put("c-main", event("Trustees", 1, 14))
        self.put("c-mnt", event("Lift service", 1, 9, location={"displayName": "https://us02web.zoom.us/j/77"}))
        day = (TODAY + timedelta(days=1)).strftime("%A %d %B")
        self.assertEqual(self.ask("When is my next meeting?", "any", "next"), f"In your Section Alts calendar, your next meeting is {day}, 14:00 to 15:00: Trustees.")
        self.assertEqual(self.ask("When is the next one for maintenance?", "any", "next", "maintenance"),
                         f"In the Maintenance calendar, your next meeting is {day}, 09:00 to 10:00: Lift service (Zoom meeting). Say “open the meeting link” and I’ll open it on your PC.")
        with patch.object(reading.webbrowser, "open", return_value=True) as opened:
            self.assertEqual(self.ask("Open the meeting link for the lift service", tool="open_meeting_link", which="lift service"),
                             "I’ve opened the Zoom link for “Lift service” on your PC.")
        opened.assert_called_once_with("https://us02web.zoom.us/j/77")

    def test_settings_shows_them_by_name_and_he_decides(self):
        view = self.app.action("calendars", {})
        self.assertEqual([(c["name"], c["on"], c["shared"]) for c in view["calendars"]],
                         [("your Section Alts calendar", True, False), ("the South Africa holidays calendar", False, False),
                          ("the Maintenance calendar", True, True), ("Zerilda Hattingh’s calendar", True, True)])
        for key, on in (("c-mnt", False), ("c-sa", True)):
            self.assertEqual(self.app.action("calendar-switch", {"mailbox": ME, "key": key, "on": on}), {"ok": True})
        self.put("c-sa", event("A holiday", 0, 8))
        self.put("c-mnt", event("Lift service", 0, 15))
        self.assertEqual(self.ask(), "In your Section Alts calendar and the 2 other ones, today: 1 appointment. In the South Africa holidays calendar, 08:00 to 09:00: A holiday.")
        self.assertIn("The Maintenance calendar is switched off for me.", self.ask("Maintenance?", calendar="maintenance"))

    def test_one_that_microsoft_does_not_list_is_added_by_its_owner(self):
        self.assertIn("won't show me the calendar", self.app.action("calendar-add", {"mailbox": ME, "address": "stranger@example.test"})["error"])
        self.assertIn("Type the email address", self.app.action("calendar-add", {"mailbox": ME, "address": "../me"})["error"])
        added = self.app.action("calendar-add", {"mailbox": ME, "address": "Boardroom@sectionalts.co"})
        self.assertEqual(added["message"], "Added. I can read the calendar of Boardroom.")
        self.put("boardroom@sectionalts.co", event("AGM", 0, 17))
        self.assertEqual(self.ask("Who has the boardroom today?", calendar="boardroom"), "In Boardroom’s calendar, today: 1 appointment. 17:00 to 18:00: AGM.")
        self.app.action("calendar-remove", {"mailbox": ME, "address": "boardroom@sectionalts.co"})
        self.assertIn("I don’t see a calendar called “boardroom”", self.ask("The boardroom?", calendar="boardroom"))
        self.tick("calendar_read")
        self.assertIn("Tick “Shared calendars” first", self.app.action("calendar-add", {"mailbox": ME, "address": "boardroom@sectionalts.co"})["error"])

    def test_today_on_the_screen_has_them_too_and_names_one_that_failed(self):
        self.put("c-main", event("Trustees", 0, 10))
        self.put("c-mnt", event("Lift service", 0, 15, location={"displayName": "Genesis"}))
        self.microsoft.broken = {"c-zer"}
        self.app.appointments.next, self.app.appointments.day = 0.0, None
        view = desk.until(lambda: (v := self.app.appointments.view())["state"] == "ready" and v, what="Today's appointments")
        self.assertEqual([(e["text"], e["at"], e["where"]) for e in view["events"]], [("Trustees", "10:00", ""), ("Lift service", "15:00", "the Maintenance calendar, Genesis")])
        self.assertEqual(view["missing"], ["Zerilda Hattingh’s calendar"])


class Permission(unittest.TestCase):
    def setUp(self):
        self.box = outlook.Microsoft365(Path(tempfile.mkdtemp(prefix="winston-calendars-")))

    def test_only_his_tick_asks_microsoft_and_only_for_reading(self):
        self.assertEqual(outlook.CAPABILITIES["calendar_shared"]["scopes"], ["Calendars.Read.Shared"])
        asked = [scope for key, row in outlook.CAPABILITIES.items() if key != "calendar_shared" for scope in row["scopes"] if "Shared" in scope]
        self.assertEqual(asked, [], "no other tick brings it along")
        page = (desk.ROOT / "desk" / "Welcome UI" / "m365.js").read_text(encoding="utf-8")
        self.assertIn('const FIRST = ["outlook_index", "calendar_read"];', page, "never ticked for him")
        self.assertIn('"calendar_shared"]],', page)
        self.assertFalse(self.box.may_read_shared(ME))

    def test_when_microsoft_wants_an_administrator_he_is_told_so_and_keeps_what_he_had(self):
        key = outlook._account_key(ME)
        account = self.box.registry[key] = {"id": key, "mailbox": ME, "state": "signed_in", "identity": {}, "message": "", "capabilities": {
            "calendar_read": {"requested": True, "state": "verified"}, "calendar_shared": {"requested": True, "state": "needs_consent"}}}
        refused = Mock(acquire_token_interactive=Mock(return_value={"error_description": "AADSTS90094: The grant requires admin permission."}))
        with patch.object(self.box, "_token", side_effect=outlook.SignInRequired("consent")), patch.object(self.box, "_application", return_value=refused):
            self.box._sign_in(key, ["Calendars.Read.Shared", "User.Read"], account)
        self.assertIn("wants the administrator of your Microsoft 365 to approve this first", self.box.registry[key]["message"])
        self.assertEqual((self.box.calendar_accounts(), self.box.may_read_shared(ME), self.box.standing("calendar_shared")), ([ME], False, "refused"))

    def test_the_next_page_is_only_ever_fetched_from_microsoft(self):
        answers = [{"value": [1], "@odata.nextLink": outlook.GRAPH + "/me/calendars?$skip=1"}, {"value": [2], "@odata.nextLink": "https://graph.microsoft.com.evil.example/v1.0/x"}]
        with patch.object(outlook, "graph", side_effect=answers) as asked:
            self.assertEqual(outlook.every_page("t", "/me/calendars", {"$top": "1"}), [1, 2])
        self.assertEqual([c.args[1] for c in asked.call_args_list], ["/me/calendars", "/me/calendars?$skip=1"])

    def test_names(self):
        rows = [{"main": True, "shared": False, "name": "Section Alts", "owner": "", "address": ME}, {"main": False, "shared": True, "name": "Team Calendar", "owner": "Admin", "address": "a@x.co"},
                {"main": False, "shared": True, "name": "", "owner": "", "address": "room@x.co"}]
        self.assertEqual([calendars.called(r) for r in rows], ["your Section Alts calendar", "the Team Calendar", "room@x.co’s calendar"])
        self.assertEqual([len(calendars.find(rows, said)) for said in ("sectional ts", "team", "the calendar", "nobody")], [1, 1, 1, 0])


if __name__ == "__main__":
    unittest.main()
