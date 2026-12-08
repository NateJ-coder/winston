"""Runs every proposal on invented data. Opens no window, changes no setting and contacts nobody.

    .\\Winston\\.venv\\Scripts\\python.exe docs\\tool-proposals\\check_proposals.py

Each group is the starting test for the real tool: move it along with the script.
"""
import dataclasses
import os
import sys
import tempfile
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

TMP = Path(tempfile.mkdtemp(prefix="winston-proposals-"))
os.environ["WINSTON_HOME"] = str(TMP / "home")
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "core"), str(HERE.parents[1] / "Winston")]

import away  # noqa: E402
import context  # noqa: E402
import conversation  # noqa: E402
import daily  # noqa: E402
import file_jobs  # noqa: E402
import filing  # noqa: E402
import lookup  # noqa: E402
import outlook  # noqa: E402
import pc_check  # noqa: E402
import pi_check  # noqa: E402
import touch  # noqa: E402
import voice  # noqa: E402

from winston.jobs.azores import JobError  # noqa: E402
from winston_core import priorities, toollibrary  # noqa: E402
from winston_core.casememory import LOCAL_TZ, CaseMemory  # noqa: E402
from winston_core.jobrecords import JobRecords  # noqa: E402

RESULTS = []
NOW = datetime(2026, 12, 7, 10, 0, tzinfo=LOCAL_TZ)       # a Monday


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" — {detail}" if detail else ""), flush=True)


def refused(error, call):
    try:
        call()
    except error as e:
        return str(e) or "refused"
    return ""


def context_creation():
    memory, records = CaseMemory(TMP / "cases.sqlite"), JobRecords(TMP / "jobs.sqlite")
    memory.add_case("az-3", "Azores", "3", "Financial statements")
    memory.add_case("az-4", "Azores", "4", "Geyser claim")

    def item(n, prop, text):
        return {"evidence_id": f"e{n}", "source_id": f"s{n}", "occurred_at": f"2026-11-0{n}T09:00:00", "kind": "email",
                "title": text, "summary": text, "property_id": prop, "unit": None, "evidence_location": "synthetic"}

    def mail(request, case):
        return {"items": [item(1, "Azores", "The owner asked for two years of statements"), item(2, "Azores Bay", "Wrong building")],
                "covered_through": "2026-11-30", "complete": True}

    def broken(request, case):
        raise TimeoutError

    ask = "What's happening with the Azores statements?"
    r = context.create_context("r1", ask, memory, records, {"Outlook": mail, "SharePoint": broken})
    check("context: answers from the right building and admits what it missed", r["outcome"] == "partial" and r["case_id"] == "az-3"
          and [t["evidence_id"] for t in r["context"]["timeline"]] == ["e1"] and "couldn't check SharePoint" in r["say"], r["say"])
    again = context.create_context("r1", ask, memory, records, {"Outlook": mail})
    check("context: asking again adds no duplicates", memory.counts()["evidence"] == 2 and again["job_id"] == r["job_id"])
    q = context.create_context("r2", "Anything on Azores?", memory, records, {"Outlook": mail})
    check("context: two possible cases means one short question", q["outcome"] == "needs_input" and len(q["choices"]) == 2, q["say"])
    chosen = context.create_context("r2", "Anything on Azores?", memory, records, {"Outlook": mail}, case_id="az-4")
    check("context: his choice finishes the same job", chosen["case_id"] == "az-4" and chosen["job_id"] == q["job_id"])
    claims = [{"source": "Outlook", "value": "B New", "as_of": "2026-12-01"}, {"source": "WeConnectU", "value": "A Old", "as_of": "2026-10-01"}]
    s = context.settle("records", claims)
    check("context: the trusted source leads, and newer disagreement is asked about", s["value"] == "A Old" and s["ask"], s["ask"])
    new = {"subject": "Azores unit 4", "text": "The geyser burst"}
    check("context: a new email gets a suggested place, or a question",
          context.suggest_case(new, {"Azores", "Azores Bay"}, memory)["cases"] == ["az-4"]
          and context.suggest_case({"subject": "Hi", "text": "Please call"}, {"Azores"}, memory)["outcome"] == "ask")
    memory.close(), records.close()


def looking_up():
    s = {"sites": {"WCU": "https://wcu.example.invalid/"}, "screens": {"big screen": "D2"}, "profile": "Profile 1"}
    kind = {w: lookup.address(w, s) for w in ("wcu", "example.com/a", "https://example.com", "plumbers near me", "cost: R500 geyser")}
    check("lookup: names, addresses and searches are told apart", [k["kind"] for k in kind.values()] == ["site", "address", "address", "search", "search"],
          str([k["kind"] for k in kind.values()]))
    check("lookup: nothing but ordinary web pages can open", all(refused(lookup.LookupProblem, lambda w=w: lookup.address(w, s)) for w in (
        "file:///C:/Windows", "javascript:alert(1)", "ms-settings:privacy", "https://user:pw@example.com", "")))
    two = [{"device": "D1", "work": (0, 0, 10, 10), "main": True}, {"device": "D2", "work": (10, 0, 30, 10), "main": False}]
    pick = {w: lookup.choose_screen(w, s, two)[0]["device"] for w in (None, "the big screen", "left", "my right monitor", "main screen")}
    check("lookup: screens are found the way he says them", list(pick.values()) == ["D1", "D2", "D1", "D2", "D1"], str(pick))
    gone, note = lookup.choose_screen("the big screen", s, two[:1])
    check("lookup: an unplugged screen falls back and says so", gone["device"] == "D1" and note, note)
    run = lookup.command(r"C:\x\chrome.exe", "https://example.com", s)
    check("lookup: uses his own signed-in profile", "--profile-directory=Profile 1" in run and "--new-window" in run
          and not any("user-data-dir" in a or "incognito" in a for a in run))
    check("lookup: reads this PC's browser and screens without opening anything", Path(lookup.default_browser()).is_file() and lookup.screens(),
          f"{Path(lookup.default_browser()).name}, {len(lookup.screens())} screen(s)")


def diagnostics():
    app = {"name": "EXCEL", "cpu": 5, "memory_gb": 6, "window": True}
    fine = {"cpu": 10, "disk_busy": 5, "memory_gb": 16, "memory_free_gb": 8, "disk_free_gb": 200, "days_on": 1, "restart_waiting": False,
            "by_cpu": [app], "by_memory": [app]}
    hop = {"ms": 5, "lost": 0}
    net = {"connected": True, "wifi": True, "signal": 80, "router": hop, "internet": {"ms": 20, "lost": 0}, "dns_ms": 30}
    slow = {"ms": 400, "lost": 0.4}

    def first(part, **change):
        found = pc_check.explain({part: (fine if part == "pc" else net) | change})["findings"]
        return found[0]["code"] if found else None

    check("pc: a healthy PC and network have no findings", first("pc") is None and first("wifi") is None)
    check("pc: each cause is told apart", [first("pc", disk_free_gb=3), first("pc", memory_free_gb=0.5), first("pc", disk_busy=99), first("pc", days_on=20)]
          == ["disk_full", "busy_app", "disk_busy", "restart"])
    check("wifi: Wi-Fi, signal, cable, provider and names are told apart",
          [first("wifi", router=slow, internet=slow), first("wifi", router=slow, internet=slow, signal=20), first("wifi", router=slow, internet=slow, wifi=False),
           first("wifi", internet=slow), first("wifi", dns_ms=3000), first("wifi", connected=False)]
          == ["wifi", "weak_wifi", "cable", "provider", "dns", "offline"])
    check("wifi: a router that ignores pings is not blamed", first("wifi", router={"ms": None, "lost": 1}) is None)
    browser = pc_check.explain({"pc": fine | {"cpu": 99, "by_cpu": [app | {"name": "chrome"}]}})["findings"][0]
    check("pc: it never offers to close the browser", browser["code"] == "busy_app" and browser["repair"] is None, browser["say"])
    offered = pc_check.explain({"pc": fine | {"memory_free_gb": 0.5}})["findings"]
    check("pc: only an offered repair can run", all(pc_check.repair(n, t, offered)["outcome"] == "refused" for n, t in (
        ("restart_pc", None), ("close_app", "winword"), ("format", None), ("flush_dns", None))))
    call, pc_check.in_a_call = pc_check.in_a_call, lambda: True
    check("pc: repairs wait until a call is over", pc_check.repair("close_app", "EXCEL", offered)["outcome"] == "waiting")
    pc_check.in_a_call = call
    good, bad = {"pc": fine}, {"pc": fine | {"memory_free_gb": 0.5}}
    check("pc: it reports what really changed", pc_check.compare(bad, good) == "That fixed it." and "didn't help" in pc_check.compare(bad, bad))

    pi = {"power": 0, "heat_c": 50, "free_gb": 20, "memory_free_mb": 2000, "stopped": [], "clock_set": True, "pc_quiet_s": 10}
    codes = [pi_check.explain(pi | c)["findings"] for c in ({}, {"power": 1}, {"stopped": ["x"]}, {"pc_quiet_s": None})]
    check("pi: health is explained, with who can fix it", [f and (f[0]["code"], f[0]["who"]) for f in codes]
          == [[], ("low_power", "user"), ("stopped", "maintainer"), ("pc_away", "user")])


def daily_rhythm():
    d = daily.Daily(TMP / "daily.sqlite")
    say = d.remind("m1", "t1", "Call the gardener", NOW)
    check("reminders: the day and time are read back", "Monday 7 December at 10:00" in say, say)
    d.remind("m2", "t2", "Already done", NOW)
    later = NOW + timedelta(hours=1)
    held, told, twice = d.due(NOW, {"t1"}, False), d.due(later, {"t1"}, True), d.due(later, {"t1"}, True)
    check("reminders: held in a call, said once, and not for finished work", held is None and twice is None
          and told == "While you were busy: Call the gardener.", told)
    check("reminders: quiet at night, in calls and when he is away", daily.can_speak(NOW, in_call=False, at_desk=True) and not any((
        daily.can_speak(NOW, in_call=True, at_desk=True), daily.can_speak(NOW, in_call=False, at_desk=False),
        daily.can_speak(NOW.replace(hour=22), in_call=False, at_desk=True), daily.can_speak(NOW.replace(hour=6), in_call=False, at_desk=True))))
    f = [{"code": "disk_full", "say": "x"}]
    days = [bool(d.worth_saying(f, NOW + timedelta(days=n))) for n in range(10)]
    check("checks: a repeated problem is mentioned once a week", days == [False, True] + [False] * 6 + [True, False], str(days))
    check("checks: run daily, only while he is away from the PC", daily.check_now(NOW, None, 600, False)
          and not daily.check_now(NOW, NOW - timedelta(hours=2), 600, False) and not daily.check_now(NOW, None, 10, False))
    d.close()


def away_mode():
    def item(n, text, due=None):
        return {"id": n, "text": text, "status": "open", "due_at": due, "asked_at": "2026-12-07T08:00:00+02:00", "asked_by": None, "waiting_on": None, "pinned": 0}

    ranked = {i["id"]: i for i in priorities.rank([item("a", "Burst pipe at unit 4"), item("b", "Answer the summons", "2026-12-07"), item("c", "Order paper")],
                                                  date(2026, 12, 7))}
    state = {"told": {}, "last_call": None, "quiet": False}
    how = [away.decide(ranked[k], NOW, state)["how"] for k in "abc"]
    night = [away.decide(ranked[k], NOW, state | {"quiet": True})["how"] for k in "abc"]
    check("away: call, message or wait, using the real priority rules", how == ["call", "message", "wait"] and night == ["call", "wait", "wait"], str(how))
    check("away: he is not told twice", away.decide(ranked["a"], NOW, state | {"told": {"a": ranked["a"]["level"]}})["how"] == "wait")
    text = away.message(ranked["a"], 1, NOW, NOW)["text"]
    check("away: a locked phone shows no details, and old chats use the template", "unit 4" not in text
          and away.message(ranked["a"], 1, NOW - timedelta(hours=25), NOW)["template"], text)
    seen, event = set(), {"id": "x", "from": "him", "text": "hi"}
    check("away: repeats and strangers start nothing", [away.accept(event, seen, {"him"})["outcome"], away.accept(event, seen, {"him"})["outcome"],
          away.accept(event | {"id": "y", "from": "other"}, seen, {"him"})["outcome"]] == ["request", "repeat", "ignored"])
    one = [{"number": 1, "label": "the attorney's reply"}]
    two = one + [{"number": 2, "label": "the plumber"}]
    got = [away.reply(*a)["outcome"] for a in (("Yes", one), ("yes", two), ("Yes 2", two), ("1", two), ("no 1", two), ("Find the 2022 bills", one), ("yes 7", one))]
    check("away: a bare yes never approves the wrong thing", got == ["yes", "ask", "yes", "details", "no", "new_request", "ask"], str(got))


def conversations():
    def talk(steps, handlers, enabled):
        steps = iter(steps)
        return conversation.Conversation(lambda messages, tools: next(steps), handlers, enabled)

    done = []
    add = {"tool": "task_add", "inputs": {"text": "Call the gardener"}}
    c = talk([add, {"say": "Added."}], {"task_add": lambda **i: done.append(i) or {"outcome": "completed"}}, ["task_add"])
    check("conversation: picks a tool and answers", c.turn("Remind me to call the gardener", NOW)["used"] == ["task_add"] and len(done) == 1)
    c = talk([{"tool": "pdf_merge", "inputs": {}}, {"tool": "task_add", "inputs": {"text": 5}}, {"say": "I can't do that."}],
             {"task_add": lambda **i: done.append(i)}, ["task_add"])
    check("conversation: tools that are off and bad inputs never run", c.turn("x", NOW)["used"] == [] and len(done) == 1)
    c = talk([add] * 20, {"task_add": lambda **i: {"outcome": "completed"}}, ["task_add"])
    check("conversation: it cannot loop for ever", len(c.turn("x", NOW)["used"]) == conversation.MAX_STEPS)

    real = toollibrary.TOOLS
    toollibrary.TOOLS = tuple(dataclasses.replace(t, approval="ask") if t.name == "task_add" else t for t in real)
    try:
        def ask(*replies):
            ran = []
            c = talk([add, {"say": "New topic."}], {"task_add": lambda **i: ran.append(i) or {"say": "Done."}}, ["task_add"])
            question = c.turn("add it", NOW)
            for text, at in replies:
                c.turn(text, at)
            return question, len(ran)

        question, _ = ask()
        late = NOW + timedelta(minutes=11)
        check("conversation: a yes runs exactly what was asked, once", "Call the gardener" in question["say"] and question["waiting_for_yes"]
              and [ask(("Yes.", NOW))[1], ask(("no", NOW))[1], ask(("yes", late))[1], ask(("what's next?", NOW))[1]] == [1, 0, 0, 0], question["say"])
    finally:
        toollibrary.TOOLS = real


def tapping():
    def gestures(*edges, used=tuple(touch.EVENTS)):
        """Edges are times in seconds: press, release, press, release..."""
        g, found, edges = touch.Gestures(used), [], list(enumerate(edges))
        for tick in range(120):
            now = tick / 20
            while edges and edges[0][1] <= now:
                n, at = edges.pop(0)
                found.append((g.release if n % 2 else g.press)(at))
            found.append(g.due(now))
        return [f for f in found if f]

    check("touch: one, two, three and hold are told apart", [gestures(0, .1), gestures(0, .1, .3, .4), gestures(0, .1, .3, .4, .6, .7), gestures(0, 2)]
          == [["one"], ["two"], ["three"], ["hold"]])
    check("touch: slow taps are separate, and a tap after a hold counts", [gestures(0, .1, 1, 1.1), gestures(0, 1.5, 2, 2.1)] == [["one", "one"], ["hold", "one"]])
    quick = touch.Gestures(("one", "hold"))
    quick.press(0)
    check("touch: with no double tap in use, one tap answers at once", quick.release(.1) == "one")
    late = touch.Gestures()
    late.press(0)
    check("touch: a hold is still a hold if nothing checked until he let go", late.release(2) == "hold" and late.due(3) is None)

    mine = {"tools": ["voice", "screen_observe", "task_add"], "taps": {"one": {"tool": "task_add"}, "two": {"tool": "screen_observe"},
                                                                     "three": {"tool": "filing"}, "hold": {"tool": None}}}
    one, two, three, hold = (touch.choose(g, mine) for g in touch.EVENTS)
    check("touch: starts the chosen tool and says what is missing", one["tool"] == "task_add" and one["still_needs"] == ["text"] and not one["ask_first"])
    check("touch: a tap is not a yes", two["tool"] == "screen_observe" and two["ask_first"])
    check("touch: a switched-off tool can't be tapped, and nothing means nothing", three["do"] == "say" and hold["do"] == "nothing", three["say"])
    check("touch: practice runs nothing, and any touch stops the speech", touch.choose("one", mine, practice=True) == {"do": "practice", "event": "touch_pressed"}
          and touch.choose("one", mine, speaking=True)["do"] == "stop speaking")


def speaking():
    def run(heard, answer, touch=False, fail=False):
        heard, log, touches = iter(heard), [], iter([False, touch] + [False] * 20)

        def reply(_):
            if fail:
                raise RuntimeError
            return answer
        parts = SimpleNamespace(show=lambda s: log.append(s), record=lambda: next(heard), transcribe=lambda b: b.decode(), answer=reply,
                                speak=lambda s: log.append("say " + s), touched=lambda: next(touches), quieter=lambda: log.append("quieter"),
                                louder=lambda: log.append("louder"))
        try:
            return voice.session(parts), log
        except RuntimeError:
            return "error", log

    check("voice: one answer ends it, a question keeps listening", run([b"hi"], "Hello.")[0] == "answered" and run([b"hi", b"stop"], "Which one?")[0] == "ended")
    check("voice: a touch stops the speech, and silence ends politely", run([b"hi"], "One. Two. Three.", touch=True)[0] == "stopped"
          and run([b"", b""], "")[0] == "nothing heard")
    ended, log = run([b"hi"], "", fail=True)
    check("voice: the volume comes back even after an error", ended == "error" and log[-2:] == ["louder", "idle"])
    spoken = voice.for_ears(r"It cost R1 250.50 in total. See C:\Users\x\My Docs\Letter.docx. A. B. C. Shall I send it?")
    check("voice: money and files sound natural, and the question is kept", spoken[0] == "It cost 1 250.50 rand in total." and spoken[1] == "See Letter.docx."
          and spoken[-1] == "Shall I send it?", " / ".join(spoken))


def outlook_tools():
    sent, drafts = [], []
    events = [{"subject": "Trustees", "showAs": "busy", "isCancelled": False, "start": {"dateTime": "2026-12-07T10:00:00.0000000"}, "end": {"dateTime": "2026-12-07T15:30:00.0000000"}}]

    def graph(method, path, body=None, headers=None):
        sent.append((method, path.partition("?")[0], body))
        if "/drafts/" in path:
            return {"value": drafts}
        if "calendarView" in path:
            return {"value": events}
        if path.endswith("createReply"):
            drafts.append({"id": "d1", "subject": "RE"})
        if method == "GET":
            return {"id": "d1", "isDraft": True, "webLink": "x", "attachments": [{"name": "a.pdf"}], "toRecipients": [{"emailAddress": {"name": "Alex", "address": "a"}}]}
        return {"id": "d1"}

    o = outlook.Outlook(graph, signature="Kind regards")
    msg = {"id": "m1", "conversationId": "c'1"}
    r = o.draft_reply(msg, "Attached.", [{"name": "a.pdf", "data": b"1"}])
    check("outlook: the reply waits in Drafts with its file and signature", r["outcome"] == "completed" and any(
        b and "Kind regards" in str(b.get("comment")) for _, _, b in sent), r["say"])
    check("outlook: a retry does not make a second draft", o.draft_reply(msg, "Attached.")["outcome"] == "needs_input" and len(drafts) == 1)
    check("outlook: free times skip meetings and stay in working hours", [t.strftime("%a %H:%M") for t in o.free_times(NOW, NOW + timedelta(days=2))]
          == ["Mon 15:30", "Tue 08:00"])
    e = o.add_event("r1", "Site visit", NOW, NOW + timedelta(hours=1))
    check("outlook: booking mentions a clash, and nobody is invited or emailed", e["clashes"] == ["Trustees"]
          and not any("send" in p.lower() or (b and "attendees" in b) for _, p, b in sent), e["say"])


def files():
    ctx, out, receipts = SimpleNamespace(step=lambda s: None), TMP / "out", TMP / "receipts"
    job = {"action": "document_create", "details": {"name": "Letter.docx", "title": "Hi", "paragraphs": ["One"]}}
    a, b, c = (file_jobs.run(j, job, ctx, out, receipts) for j in ("j1", "j1", "j2"))
    check("files: a repeated job makes one file, a new job never overwrites", b.get("reused_existing_output") and a["summary"]["name"] == "Letter.docx"
          and c["summary"]["name"] == "Letter (2).docx" and len(list(out.iterdir())) == 2, c["headline"])
    check("files: other actions, folders and extra details are refused", all(refused(JobError, lambda p=p: file_jobs.run("j3", p, ctx, out, receipts)) for p in (
        {"action": "delete", "details": {}}, job | {"details": job["details"] | {"name": "..\\x.docx"}}, job | {"details": job["details"] | {"out_dir": "C:\\"}})))
    check("files: finds his real Documents folder", file_jobs.results_folder().parent.is_dir())

    box, into = TMP / "Downloads", TMP / "Properties"
    box.mkdir(), into.mkdir()
    old = time.time() - 3 * 86400
    for name in ("Azores levy.pdf", "Azores minutes.pdf", "Azores and Genesis.pdf", "holiday.jpg", "Azores today.pdf"):
        (box / name).write_text(name)
        if "today" not in name:
            os.utime(box / name, (old, old))
    before = {p.name: p.read_bytes() for p in box.iterdir()}
    p = filing.plan(box, into, ["Azores", "Genesis"])
    check("filing: suggests only the clear ones", [Path(m["from"]).name for m in p["moves"]] == ["Azores levy.pdf", "Azores minutes.pdf"] and p["left"] == 3, p["say"])
    with open(box / "Azores minutes.pdf", "a") as stream:
        stream.write("changed")
    r = filing.apply(p["moves"], TMP / "moves.json")
    check("filing: a file changed since the list stays put", r["moved"] == 1 and r["skipped"] == ["Azores minutes.pdf"], r["say"])
    undone = filing.undo(TMP / "moves.json")
    check("filing: everything can be put back", {p.name for p in box.iterdir()} == set(before) and (box / "Azores levy.pdf").read_bytes() == before["Azores levy.pdf"], undone["say"])


if __name__ == "__main__":
    for part in (context_creation, looking_up, diagnostics, daily_rhythm, away_mode, conversations, tapping, speaking, outlook_tools, files):
        part()
    print(f"RESULTS: {sum(RESULTS)}/{len(RESULTS)}")
    sys.exit(0 if all(RESULTS) else 1)
