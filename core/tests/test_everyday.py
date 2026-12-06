"""Job records, case finding, tasks, priorities and email drafts. Invented data in a temporary folder."""
import hashlib
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from winston_core.casefinder import find_case  # noqa: E402
from winston_core.casememory import LOCAL_TZ, CaseMemory  # noqa: E402
from winston_core.jobrecords import JobRecordError, JobRecords  # noqa: E402
from winston_core.mail import Drafts, MailError, MailFolder, find_contact  # noqa: E402
from winston_core.priorities import Rules, as_text, brief, rank  # noqa: E402
from winston_core.tasks import TaskError, Tasks  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="winston-everyday-"))
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" — {detail}" if detail else ""), flush=True)


def refused(error, call):
    try:
        call()
    except error as e:
        return str(e)
    return ""


def case(memory, case_id, prop, unit, title, request, at="2026-01-05T09:00:00Z", status="open", **action):
    memory.add_case(case_id, prop, unit, title)
    memory.add_dated_evidence(evidence_id=f"ev-{case_id}", source="Outlook", source_id=f"src-{case_id}", occurred_at=at,
                              kind="request", title=title, summary=request, property_id=prop, unit=unit, case_id=case_id,
                              evidence_location="synthetic", metadata={"from": "Alex Example <alex@example.invalid>"})
    memory.create_action(action_id=f"act-{case_id}", case_id=case_id, request_event_id=f"ev-{case_id}",
                         request_text=request, status=status, **action)


def job_records():
    r = JobRecords(TMP / "jobs.sqlite")
    job = r.start("msg-1", "merge", "Combine the statements for Harbourview unit 3")
    again = r.start("msg-1", "merge", "Combine the statements for Harbourview unit 3")
    check("jobs: a repeated request is the same job", job["created"] and not again["created"] and job["id"] == again["id"])
    check("jobs: reusing a request ID for something else is refused",
          refused(JobRecordError, lambda: r.start("msg-1", "merge", "Something else")))
    r.finish(job["id"], "needs_input", "Which year?")
    r.finish(job["id"], "completed", "Combined", case_id="hv3", case_reason="names the property",
             used=["a.pdf"], rejected=[{"file": "b.pdf", "reason": "wrong unit"}], outputs=["c.pdf"])
    late = r.finish(job["id"], "failed", "late duplicate")
    check("jobs: a question can be followed by a result, and the first final result is kept",
          late["outcome"] == "completed" and not late["changed"] and late["rejected"][0]["reason"] == "wrong unit")

    r.suggest_lesson("property", "the harbour", "Harbourview Court", "AI guess")
    check("lessons: a guess has no effect until confirmed", r.lessons_in("leak at the harbour", "property") == [])
    r.correct(job["id"], "By 'the harbour' I mean Riverside", "2026-02-01", kind="property", phrase="the harbour",
              target="Riverside Lodge")
    r.correct(job["id"], "No, Harbourview", "2026-02-02", kind="property", phrase="The Harbour!", target="Harbourview Court")
    r.correct(job["id"], "By 'the harbour' I mean Riverside", "2026-02-01", kind="property", phrase="the harbour",
              target="Riverside Lodge")
    r.close()
    r = JobRecords(TMP / "jobs.sqlite")
    learned = r.lessons_in("Leak at The Harbour, again", "property")
    check("lessons: the newest correction wins, survives restart and ignores replays",
          [x["target"] for x in learned] == ["Harbourview Court"] and len(r.get(job["id"])["corrections"]) == 2)
    check("lessons: only whole phrases count", r.lessons_in("the harbourmaster called", "property") == [])
    r.retire_lesson("property", "the harbour", "Harbourview Court", "2026-02-03")
    check("lessons: a retired lesson stops applying", r.lessons_in("the harbour", "property") == [])
    r.close()


def case_finding():
    m, r = CaseMemory(TMP / "find-cases.sqlite"), JobRecords(TMP / "find-jobs.sqlite")
    case(m, "hv3", "Harbourview Court", "3", "Service charge statements dispute", "Provide the 2024 and 2025 statements")
    case(m, "hv13", "Harbourview Court", "13", "Service charge statements query", "Provide the 2025 statements")
    case(m, "hv3-leak", "Harbourview Court", "3", "Bathroom leak", "Arrange a plumber for the leak")
    case(m, "rs3", "Riverside Lodge", "3", "Service charge statements", "Provide statements")

    def find(text):
        return find_case(text, m, r)
    got = find("Please send the statements for Harbourview Court unit 3")
    check("finder: property, unit and subject together give a match with reasons",
          got["outcome"] == "match" and got["case_id"] == "hv3" and len(got["why"]) == 3, "; ".join(got["why"]))
    check("finder: unit 3 is never unit 13", any(x["case_id"] == "hv13" for x in got["ruled_out"]))
    check("finder: the subject separates two cases for one unit",
          find("Has the plumber been to Harbourview Court unit 3?")["case_id"] == "hv3-leak")
    check("finder: a new subject at a known unit is asked about, not filed under an old case",
          find("Harbourview Court unit 3 wants a parking bay")["outcome"] == "ask")
    check("finder: no unit given leaves two similar cases ambiguous",
          find("Service charge statements for Harbourview Court")["outcome"] == "ambiguous")
    check("finder: two properties in one request are not squeezed into one case",
          find("Statements for Harbourview Court unit 3 and Riverside Lodge unit 3")["outcome"] == "ambiguous")
    close = find("Statements for Harborview Court unit 3")
    check("finder: a misspelled property is suggested, not assumed",
          close["outcome"] == "ask" and any("looks like" in w for c in close["candidates"] for w in c["why"]))
    check("finder: nothing relevant gives none", find("Book my car in for a service on Friday")["case_id"] is None)

    job = r.start("q1", "lookup", "Where are the statements for the harbour unit 3")
    before = find("Where are the statements for the harbour unit 3")["outcome"]
    r.finish(job["id"], "completed", "Wrong one", case_id="rs3", case_reason="guess")
    r.correct(job["id"], "The harbour is Harbourview Court", "2026-02-01", kind="property", phrase="the harbour",
              target="Harbourview Court")
    after = find("Where are the statements for the harbour unit 3")
    check("finder: one correction turns a question into the right match next time",
          before == "ask" and after["case_id"] == "hv3", "; ".join(after["why"]))
    r.confirm_lesson("case", "the usual paperwork", "hv3", "2026-02-02")
    check("finder: a learned phrase cannot override a different property or unit",
          find("the usual paperwork")["case_id"] == "hv3"
          and find("the usual paperwork for Riverside Lodge")["case_id"] is None
          and find("the usual paperwork for unit 13")["case_id"] is None)
    m.close()
    r.close()


def tasks_and_priorities():
    t, m = Tasks(TMP / "tasks.sqlite"), CaseMemory(TMP / "brief-cases.sqlite")
    today = datetime(2026, 1, 20, 8, 0, tzinfo=LOCAL_TZ)
    t.add("t-call", "Call the gardener", source="user", asked_at="2026-01-20")
    again = t.add("t-call", "Call the gardener", source="user", asked_at="2026-01-20")
    t.set_status("t-call", "done", "2026-01-20T10:00", "Done by phone")
    old = t.set_status("t-call", "open", "2026-01-20T09:00", "replayed")
    readd = t.add("t-call", "Call the gardener", source="user")
    check("tasks: repeats and old updates never reopen finished work",
          not again["created"] and not old["changed"] and readd["status"] == "done")
    check("tasks: waiting needs a reason to wait",
          refused(TaskError, lambda: t.set_status("t-call", "waiting", "2026-01-21", "x")))
    t.add("t-pipe", "Burst pipe at the pool room", source="email", asked_at="2026-01-20")
    t.add("t-letter", "Answer the letter of demand from the attorney", source="email", asked_at="2026-01-19",
          due_at="2026-01-21")
    t.add("t-pay", "Pay the electrician's invoice", source="email", asked_at="2026-01-19", due_at="2026-01-26")
    t.add("t-photos", "Sort the holiday photos", source="user", asked_at="2026-01-19")
    t.add("t-quote", "Get the roof quote", source="user", asked_at="2026-01-18")
    t.set_status("t-quote", "waiting", "2026-01-19", "Asked", waiting_on="the roofer")
    t.add("t-old", "Possibly still owe a reply from last year", source="knowledge base", asked_at="2025-06-01",
          due_at="2025-06-10", confirmed=False)
    case(m, "hv3", "Harbourview Court", "3", "Statements", "Provide the statements", due_at="2026-01-20")
    case(m, "hv9", "Harbourview Court", "9", "Old query", "Old unanswered query", status="candidate")
    result = brief(m, t, today, limit=3)
    order = [i["id"] for i in result["first"] + result["more"]]
    check("priorities: danger, then legal and due dates, with waiting items last",
          order == ["t-pipe", "t-letter", "act-hv3", "t-pay", "t-photos", "t-quote"], " > ".join(order))
    check("priorities: every ranked item that scores shows its reasons, and they add up",
          all(sum(w["points"] for w in i["why"]) == i["points"] for i in result["first"] + result["more"]))
    check("briefing: unconfirmed old items stay apart, however overdue they look",
          {i["id"] for i in result["to_confirm"]} == {"t-old", "act-hv9"})
    t.pin("t-photos")
    check("priorities: the user's own choice goes first", brief(m, t, today)["first"][0]["id"] == "t-photos")
    item = {"id": "a", "text": "Return a call", "status": "open", "due_at": None, "asked_at": "2026-01-20"}
    ranked = rank([item, item | {"id": "b", "asked_by": "Alex Example <alex@example.invalid>"}], date(2026, 1, 20),
                  Rules(people={"alex@example.invalid": 25}))
    check("priorities: important people move up by the user's rule", [i["id"] for i in ranked] == ["b", "a"])
    text = as_text(result)
    check("briefing: says which sources are missing", "Outlook: not connected" in text and "Why:" in text)
    print(text)
    t.close()
    m.close()


def eml(name, message_id, date_text, body, *, sender="Alex Example <alex@example.invalid>", extra="", ctype="text/plain"):
    folder = TMP / "mail"
    folder.mkdir(exist_ok=True)
    (folder / name).write_bytes((
        f"From: {sender}\r\nTo: Manager Example <manager@example.invalid>\r\nSubject: Statements\r\nDate: {date_text}\r\n"
        + (f"Message-ID: {message_id}\r\n" if message_id else "") + extra
        + f"Content-Type: {ctype}; charset=utf-8\r\n\r\n{body}\r\n").encode("utf-8"))


def email_tools():
    eml("2.eml", "<b@x>", "Tue, 06 Jan 2026 09:00:00 +0200", "<style>x{}</style><p>Second</p><p>line</p>",
        extra="In-Reply-To: <a@x>\r\n", ctype="text/html")
    eml("1.eml", "<a@x>", "Mon, 05 Jan 2026 09:00:00 +0200", "First")
    eml("copy.eml", "<a@x>", "Mon, 05 Jan 2026 09:00:00 +0200", "First")
    eml("other.eml", "<c@x>", "Wed, 07 Jan 2026 09:00:00 +0200", "Same subject, new conversation",
        sender="Alex Other <other@example.invalid>")
    eml("broken.eml", "<d@x>", "not a date", "Broken")
    before = {p.name: p.read_bytes() for p in (TMP / "mail").iterdir()}
    box = MailFolder(TMP / "mail").read_all()
    mail = {m["id"]: m for m in box["messages"]}
    check("mail: copies count once, order is by date, unreadable mail is reported",
          list(mail) == ["<a@x>", "<b@x>", "<c@x>"] and [p["file"] for p in box["problems"]] == ["broken.eml"])
    check("mail: replies are joined by headers, not by subject",
          mail["<b@x>"]["thread"] == "<a@x>" and mail["<c@x>"]["thread"] == "<c@x>")
    check("mail: HTML becomes plain text", mail["<b@x>"]["text"] == "Second\nline")
    check("mail: two people called Alex means ask",
          find_contact("Alex", box["messages"])["outcome"] == "ambiguous"
          and find_contact("Alex Example", box["messages"])["people"][0]["address"] == "alex@example.invalid")

    file = TMP / "Statement é.pdf"
    file.write_bytes(b"%PDF synthetic")
    sha = hashlib.sha256(file.read_bytes()).hexdigest()
    d = Drafts(TMP / "drafts")
    fields = dict(sender={"name": "Manager", "address": "manager@example.invalid"},
                  to=[{"name": "Example, Alex", "address": "alex@example.invalid"}], subject="Re: Statements",
                  body="Attached.", attachments=[{"path": str(file), "sha256": sha}], reply_to=mail["<b@x>"])
    draft = d.create("r1", **fields)
    raw = Path(draft["file"]).read_bytes()
    check("drafts: saved as an unsent reply with the checked attachment",
          b"X-Unsent: 1" in raw and b"In-Reply-To: <b@x>" in raw and draft["status"] == "draft" and draft["sent"] is False)
    check("drafts: a repeated request returns the same draft, a different one is refused",
          d.create("r1", **fields)["created"] is False
          and refused(MailError, lambda: d.create("r1", **fields | {"subject": "Other"})))
    ok = d.approve(draft["draft_id"], 1, draft["sha256"], "Yes, that's fine")
    revised = d.revise(draft["draft_id"], cc=[{"name": "", "address": "sam@example.invalid"}])
    check("drafts: any change cancels the approval",
          ok["status"] == "approved" and revised["status"] == "draft" and revised["version"] == 2)
    check("drafts: approving an older version is refused",
          refused(MailError, lambda: d.approve(draft["draft_id"], 1, draft["sha256"], "Yes")))
    d.approve(draft["draft_id"], 2, revised["sha256"], "Yes")
    Path(revised["file"]).write_bytes(b"tampered")
    check("drafts: a file altered after approval is no longer approved", d.get(draft["draft_id"])["status"] == "draft")
    file.write_bytes(b"%PDF changed")
    check("drafts: an attachment that changed after checking is refused",
          "changed" in refused(MailError, lambda: d.create("r2", **fields)))
    plain = fields | {"attachments": []}
    check("drafts: bad addresses, injected headers and missing recipients are refused",
          all(refused(MailError, lambda c=c: d.create("r3", **plain | c)) for c in (
              {"to": [{"name": "", "address": "nobody"}]}, {"to": []}, {"subject": "Hi\r\nBcc: x@example.invalid"},
              {"to": [{"name": "A\r\nBcc: x@example.invalid", "address": "a@example.invalid"}]})))
    check("mail: reading changed nothing and no send function exists",
          before == {p.name: p.read_bytes() for p in (TMP / "mail").iterdir()}
          and not any("send" in name.lower() for name in dir(Drafts)))


if __name__ == "__main__":
    for part in (job_records, case_finding, tasks_and_priorities, email_tools):
        part()
    print(f"RESULTS: {sum(RESULTS)}/{len(RESULTS)}")
    sys.exit(0 if all(RESULTS) else 1)
