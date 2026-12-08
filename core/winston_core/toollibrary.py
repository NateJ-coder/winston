"""Winston's tool library: every tool, what it needs, where it runs and what it may do.

This file is the source. Rebuild the readable copy, docs/TOOLS.md, after any change:

    python core/winston_core/toollibrary.py

Listing a tool does not switch it on. The Windows worker accepts only its own JOB_KINDS, and a
conversation is offered only the tools its caller enables by name (see `offer`).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

STATUSES = {
    "live": "The Windows worker accepts it today.",
    "offline": "Built and tested on invented data. Nothing calls it yet.",
    "proposed": "A draft script exists for review. Not built.",
    "idea": "Discussed. No script yet.",
}
ACCESS = {
    "read": "Only looks.",
    "note": "Changes Winston's own records.",
    "create": "Makes a new file, draft or window. Originals stay as they are.",
    "change": "Changes the PC, the Pi, existing files or an account.",
    "contact": "Reaches another person.",
}
APPROVAL = {
    "none": "Runs when asked.",
    "ask": "Asks first, every time.",
    "user": "Only the user's own words can do this. The AI is never offered it.",
}
TYPES = {"text": str, "number": int, "yes/no": bool, "list": list, "table": dict}


class ToolError(ValueError):
    pass


@dataclass(frozen=True)
class Input:
    kind: str
    about: str
    required: bool = True


@dataclass(frozen=True)
class Tool:
    name: str
    group: str
    does: str
    say: str                        # something the user might say
    runs_on: str                    # "PC", "Pi" or "either"
    access: str
    status: str
    code: str = ""                  # "module:Class.method", or the draft script for a proposal
    approval: str = "none"
    inputs: dict[str, Input] = field(default_factory=dict)   # what the conversation supplies
    feel: str = ""                  # the experience to protect


def _text(about, required=True):
    return Input("text", about, required)


CASE = {"case_id": _text("Case found by find_case")}
TASK = {"task_id": _text("Task from the daily list")}
DRAFT = {"draft_id": _text("The draft being discussed")}
FILE = {"name": _text("New file name, with its extension")}
REF = {"ref": _text("File reference from doc_search")}
DRAFTS = "docs/tool-proposals/"

TOOLS = (
    # ------------------------------------------------------------ context
    Tool("context_create", "Context", "Pulls together the case, history, documents and what is still owed for a request.",
         "What's happening with the Azores statements?", "either", "note", "proposed", DRAFTS + "context.py",
         inputs={"request": _text("The user's words")},
         feel="Answer first, then the sources. Ask one short question when two cases fit."),
    Tool("find_case", "Context", "Works out which case a request is about, and why.", "The geyser claim at unit 4",
         "either", "read", "offline", "winston_core.casefinder:find_case", inputs={"request": _text("The user's words")}),
    Tool("case_history", "Context", "Gives the dated story of a case with its sources.", "What happened with that claim?",
         "either", "read", "offline", "winston_core.casememory:CaseMemory.what_happened",
         inputs=CASE | {"as_of": _text("Only up to this date", False)}),
    Tool("case_todo", "Context", "Lists what is still owed on a case.", "What do I still owe them?", "either", "read",
         "offline", "winston_core.casememory:CaseMemory.what_still_needs_doing", inputs=CASE),
    Tool("job_correct", "Context", "Records a correction, so the same mistake is not repeated.", "No, I meant the other Azores",
         "either", "note", "offline", "winston_core.jobrecords:JobRecords.correct", approval="user",
         inputs={"job_id": _text("The job being corrected"), "text": _text("The correction")}),

    # ------------------------------------------------------------ documents
    Tool("doc_search", "Documents", "Finds documents in the approved folders by description.",
         "Find the files that explain the 2022 council bills", "PC", "read", "live", "winston.jobs.documents:run_search",
         inputs={"description": _text("What to look for"), "folder": _text("Approved folder name", False),
                 "within": _text("Subfolder", False), "limit": Input("number", "Most results, 1 to 20", False)},
         feel="Say when some files could not be read. Never imply everything was checked."),
    Tool("doc_retrieve", "Documents", "Checks that a found document is still there and unchanged.", "Use the first one",
         "PC", "read", "live", "winston.jobs.documents:run_retrieve", inputs=REF),
    Tool("filepath_search", "Documents", "Searches Craig's approved file catalog by path and extracted content.",
         "What did we pay the COJ from Genesis in 2022?", "PC", "read", "live",
         "winston.jobs.files:run_search",
         inputs={"query": _text("What to find"), "folder": _text("Approved indexed folder", False),
                 "limit": Input("number", "Most results, 1 to 100", False)},
         feel="Treat filenames as leads and content excerpts as evidence. Report incomplete coverage."),
    Tool("file_index_status", "Documents", "Reports approved roots, catalog size, coverage and last refresh.",
         "How complete is the file index?", "PC", "read", "live",
         "winston.jobs.files:run_status"),
    Tool("screen_open_file", "Documents", "Opens a verified approved file in Craig's signed-in desktop.",
         "Open the Genesis 2022 statement", "PC", "create", "live",
         "winston.jobs.files:run_open",
         inputs=REF | {"screen": Input("number", "Display 1-16; confirms a sensitive file", False)},
         approval="ask"),
    Tool("file_edit_copy", "Documents", "Edits a verified DOCX or XLSX into a new copy and opens it.",
         "Change the total in a copy", "PC", "create", "live",
         "winston.jobs.files:run_edit_copy",
         inputs=REF | FILE | {"changes": Input("list", "Exact find/replace or sheet/cell edits")},
         approval="ask"),
    Tool("screen_summary_note", "Documents", "Writes a sourced summary note under Winston/Notes and opens Notepad.",
         "Summarize what you found", "PC", "create", "live",
         "winston.jobs.files:run_summary_note",
         inputs={"title": _text("Note title"), "body": _text("Summary text"),
                 "sources": Input("list", "Source file references", False)}),
    Tool("file_ocr", "Documents", "Stages a verified image or scanned PDF privately and runs local OCR.",
         "Read this scanned invoice", "PC", "read", "live",
         "winston.jobs.files:run_ocr", inputs=REF, approval="ask",
         feel="The source file is never moved or edited; the disposable stage is removed."),
    Tool("screen_observe", "Desktop", "Captures and locally analyses the current signed-in display once.",
         "Look at what is on my second screen", "PC", "read", "live",
         "winston.jobs.files:run_observe", approval="ask",
         inputs={"question": _text("What to inspect"), "display": Input("number", "Monitor, 0 for all", False),
                 "foreground": Input("yes/no", "Capture only the foreground window", False)},
         feel="One explicit capture. No image is retained or sent outside the local private stack."),
    Tool("screen_watch", "Desktop", "Watches a bounded interaction, pausing Winston's own index load.",
         "Watch what I do on screen for ten seconds", "PC", "read", "live",
         "winston.jobs.files:run_watch", approval="ask",
         inputs={"question": _text("What interaction to understand"),
                 "duration": Input("number", "Seconds, 1 to 30", False),
                 "interval": Input("number", "Seconds between checks, 0.5 to 5", False)},
         feel="Explicit, bounded and at most twelve changed frames. Never kills unrelated programs."),
    Tool("screen_describe_latest", "Desktop", "Describes the latest full-screen and selected-area bundle.",
         "Describe what I selected", "PC", "read", "live",
         "winston.jobs.files:run_describe_latest", approval="ask",
         inputs={"question": _text("What to identify", False)},
         feel="Uses two screenshots plus preloaded OCR; the bundle expires after fifteen minutes."),
    Tool("troubleshoot", "Troubleshooting", "Runs an interactive, evidence-first diagnostic session and verifies the original task.",
         "This isn't working", "PC", "read", "live", "winston.jobs.troubleshoot:run",
         approval="ask",
         inputs={"symptom": _text("What is wrong"), "device": _text("Affected device", False),
                 "app": _text("Affected application", False), "goal": _text("What Craig was trying to do", False),
                 "service": _text("Website or service host", False),
                 "bandwidth_url": _text("Approved bounded test URL", False)},
         feel="Ask one concrete question at a time. Distinguish reported, observed and possible. Resolve only after outcome confirmation."),
    Tool("azores_financials_draft", "Documents", "Fixed demonstration: combines two years of statements into a draft.",
         "Prepare the Azores draft", "PC", "create", "live", "winston.jobs.azores:run"),
    Tool("microsoft365_check_one", "Email and messages",
         "Checks one explicitly selected Microsoft mailbox and reuses the same message on replay.",
         "Check one email in Craig's work inbox", "PC", "read", "live",
         "winston.jobs.microsoft:run",
         inputs={"mailbox": _text("One approved Microsoft 365 mailbox")}),
    Tool("outlook_confirmed_send", "Email and messages",
         "Creates and verifies the exact Outlook draft, then sends only the frozen confirmed payload.",
         "Send the Azores draft after I confirm it", "PC", "contact", "live",
         "winston.jobs.sendmail:run", approval="ask",
         inputs={
             "from_job": _text("Completed local draft job"),
             "mailbox": _text("Explicit approved sending mailbox"),
             "to": Input("list", "Frozen recipient headers"),
             "cc": Input("list", "Frozen copied recipient headers", False),
             "bcc": Input("list", "Frozen blind-copied recipient headers", False),
             "subject": _text("Frozen subject"),
             "body": _text("Frozen body"),
             "attachments": Input("list", "Frozen attachment names, hashes and byte counts"),
         },
         feel="Craige sees sender, every recipient, subject, body and attachment fingerprint before confirming."),
    Tool("document_create", "Documents", "Writes a new Word document.", "Write that up as a letter", "PC", "create",
         "offline", "winston.filetools:create_document",
         inputs=FILE | {"title": _text("Heading"), "paragraphs": Input("list", "Paragraphs in order"),
                        "table": Input("list", "Table rows", False)}),
    Tool("document_edit", "Documents", "Makes changes in a copy of a Word document.", "Change the date to the 14th", "PC",
         "create", "offline", "winston.filetools:edit_document",
         inputs=REF | FILE | {"changes": Input("list", "Find and replace pairs")}),
    Tool("workbook_create", "Documents", "Makes a new Excel workbook.", "Put those figures in a spreadsheet", "PC", "create",
         "offline", "winston.filetools:create_workbook", inputs=FILE | {"sheets": Input("table", "Rows for each sheet")}),
    Tool("workbook_edit", "Documents", "Makes changes in a copy of an Excel workbook.", "Update the March figure", "PC",
         "create", "offline", "winston.filetools:edit_workbook",
         inputs=REF | FILE | {"changes": Input("list", "Sheet, cell, expected and new value")}),
    Tool("pdf_merge", "Documents", "Combines PDFs in the order given.", "Put 2021 and 2022 together", "PC", "create",
         "offline", "winston.filetools:merge_pdfs", inputs=FILE | {"refs": Input("list", "File references in order")}),
    Tool("file_job", "Documents", "Lets the Pi ask the PC for the document tools above.", "Make that letter for me", "PC",
         "create", "proposed", DRAFTS + "file_jobs.py",
         inputs={"action": _text("Which document tool"), "details": Input("table", "That tool's inputs")},
         feel="Results land in one folder he knows, with the name he was told."),
    Tool("filing", "Documents", "Suggests where files belong, moves them once agreed, and can undo it.", "Tidy up my Downloads",
         "PC", "change", "proposed", DRAFTS + "filing.py", approval="ask",
         inputs={"folder": _text("Approved folder name")},
         feel="Show the list first. 'Put it back' always works."),

    # ------------------------------------------------------------ tasks and the day
    Tool("task_add", "Tasks and the day", "Adds a to-do.", "Remind me to call the gardener on Friday", "either", "note",
         "offline", "winston_core.tasks:Tasks.add",
         inputs={"text": _text("The task"), "due_at": _text("Due date", False), "asked_by": _text("Who asked", False)}),
    Tool("task_status", "Tasks and the day", "Marks a to-do done, waiting, open or cancelled.", "I've done that", "either",
         "note", "offline", "winston_core.tasks:Tasks.set_status",
         inputs=TASK | {"status": _text("open, waiting, done or cancelled"), "reason": _text("What the user said"),
                        "waiting_on": _text("Who it is waiting for", False)}),
    Tool("task_due", "Tasks and the day", "Changes a due date.", "Move it to Monday", "either", "note", "offline",
         "winston_core.tasks:Tasks.set_due", inputs=TASK | {"due_at": _text("New date")}),
    Tool("task_pin", "Tasks and the day", "Puts a to-do at the top.", "Do that one first", "either", "note", "offline",
         "winston_core.tasks:Tasks.pin", inputs=TASK | {"pinned": Input("yes/no", "Pin or unpin", False)}),
    Tool("daily_brief", "Tasks and the day", "Says what matters most today, and why.", "What should I do first?", "either",
         "read", "offline", "winston_core.priorities:brief",
         inputs={"limit": Input("number", "How many to lead with", False)}),
    Tool("reminders", "Tasks and the day", "Speaks up at the right time and stays quiet otherwise.", "Remind me an hour before",
         "Pi", "note", "proposed", DRAFTS + "daily.py", inputs=TASK | {"at": _text("When")},
         feel="Once, at a good moment. Never during a call, and never the same thing twice in a day."),
    Tool("calendar", "Tasks and the day", "Reads the Outlook calendar and finds free time.", "Am I free on Thursday afternoon?",
         "either", "read", "proposed", DRAFTS + "outlook.py",
         inputs={"start": _text("From"), "end": _text("To")}, feel="Give two free times, not a list of twenty."),
    Tool("calendar_add", "Tasks and the day", "Adds an event to his own calendar.", "Book that for ten", "either", "change",
         "proposed", DRAFTS + "outlook.py", approval="ask",
         inputs={"subject": _text("Title"), "start": _text("From"), "end": _text("To")},
         feel="Only his own calendar. Adding other people would send invitations at once, so that is left out."),

    # ------------------------------------------------------------ email and messages
    Tool("mail_saved", "Email and messages", "Reads saved email files.", "Read what the owner sent", "either", "read",
         "offline", "winston_core.mail:MailFolder.read_all"),
    Tool("contact_find", "Email and messages", "Finds a person among people already in the mail.", "Send it to Alex", "either",
         "read", "offline", "winston_core.mail:find_contact", inputs={"name": _text("Name or address")},
         feel="Two people called Alex means ask which one."),
    Tool("draft_create", "Email and messages", "Prepares an email with attachments. It cannot send.", "Draft a reply", "either",
         "create", "offline", "winston_core.mail:Drafts.create",
         inputs={"to": Input("list", "Recipients"), "subject": _text("Subject"), "body": _text("Message"),
                 "cc": Input("list", "Copied people", False), "attachments": Input("list", "Checked files", False)}),
    Tool("draft_revise", "Email and messages", "Changes a draft. Any earlier approval falls away.", "Make it friendlier",
         "either", "create", "offline", "winston_core.mail:Drafts.revise",
         inputs=DRAFT | {"changes": Input("table", "The fields to change")}),
    Tool("draft_approve", "Email and messages", "Records approval of the exact draft shown. It does not send.",
         "Yes, that one's good", "either", "note", "offline", "winston_core.mail:Drafts.approve", approval="user",
         inputs=DRAFT | {"version": Input("number", "Version shown"), "sha256": _text("Fingerprint of that version"),
                         "words": _text("What the user said")}),
    Tool("draft_discard", "Email and messages", "Drops a draft.", "Forget that email", "either", "note", "offline",
         "winston_core.mail:Drafts.discard", inputs=DRAFT),
    Tool("outlook_read", "Email and messages", "Reads recent Outlook email.", "Anything new from the attorneys?", "either",
         "read", "proposed", DRAFTS + "outlook.py", inputs={"search": _text("Who or what", False)},
         feel="Unread email stays unread."),
    Tool("outlook_draft", "Email and messages", "Puts the draft in his own Outlook Drafts folder.", "Draft a reply to that",
         "either", "create", "proposed", DRAFTS + "outlook.py",
         inputs={"reply_to": _text("Message being answered"), "body": _text("Message")},
         feel="It appears where he already looks, on PC and phone. He presses Send."),
    Tool("away_mode", "Email and messages", "Decides what deserves a WhatsApp, a call, or can wait.", "I'm out until three",
         "Pi", "contact", "proposed", DRAFTS + "away.py", approval="ask",
         inputs={"until": _text("When he is back")},
         feel="Contacts only him. One switch on, one summary when he is back."),
    Tool("phone_calls", "Email and messages", "Takes messages and phones providers.", "Call the plumber for me", "Pi",
         "contact", "idea", approval="ask"),

    # ------------------------------------------------------------ PC, Pi and screens
    Tool("lookup", "PC, Pi and screens", "Opens a website or search on the screen he names.", "Pull up WCU on the big screen",
         "PC", "create", "proposed", DRAFTS + "lookup.py",
         inputs={"what": _text("Site name, address or search words"), "screen": _text("main, left, right or a set name", False)},
         feel="Uses the browser he is already signed in to, so there is no second sign-in."),
    Tool("pc_check", "PC, Pi and screens", "Finds out why the PC or Wi-Fi is slow.", "Why is my PC slow?", "PC", "read",
         "proposed", DRAFTS + "pc_check.py", inputs={"about": _text("pc, wifi or all", False)},
         feel="One cause and one next step, in plain words."),
    Tool("pc_repair", "PC, Pi and screens", "Carries out one repair from a short fixed list, then checks again.",
         "Yes, fix it", "PC", "change", "proposed", DRAFTS + "pc_check.py", approval="ask",
         inputs={"repair": _text("Repair offered by pc_check"), "target": _text("App name, when closing one", False)},
         feel="Never loses unsaved work, drops a call or signs him out."),
    Tool("pi_check", "PC, Pi and screens", "Checks Winston's own health.", "Are you all right, Winston?", "Pi", "read",
         "proposed", DRAFTS + "pi_check.py", feel="Says who can fix it: him, or the maintainer."),
    Tool("screen_select", "PC, Pi and screens", "Reads a selected part of the screen and discusses it.", "What does this mean?",
         "PC", "read", "idea"),

    # ------------------------------------------------------------ talking to Winston
    Tool("conversation", "Talking to Winston", "Understands a request and chooses from the enabled tools.", "Anything", "Pi",
         "note", "proposed", DRAFTS + "conversation.py", inputs={"text": _text("The user's words")},
         feel="The same conversation on the desk, by voice and on WhatsApp."),
    Tool("voice", "Talking to Winston", "Listens after a touch, and speaks the answer.", "(touch) What's next?", "Pi", "note",
         "proposed", DRAFTS + "voice.py", feel="It is always clear when he is being heard. A touch stops the speech."),
    Tool("setup_chat", "Talking to Winston", "Asks for his preferences: screens, voice, quiet hours, shortcuts.",
         "Change your settings", "Pi", "note", "idea"),
)


def get(name: str) -> Tool:
    for tool in TOOLS:
        if tool.name == name:
            return tool
    raise ToolError(f"Unknown tool: {name}")


def check_inputs(name: str, values: dict) -> dict:
    """Refuse missing, unknown or wrongly typed inputs. The tool itself still checks the meaning."""
    tool = get(name)
    if not isinstance(values, dict):
        raise ToolError(f"{name}: inputs must be named values")
    unknown = sorted(set(values) - set(tool.inputs))
    missing = sorted(k for k, i in tool.inputs.items() if i.required and k not in values)
    if unknown or missing:
        raise ToolError(f"{name}: " + "; ".join(
            f"{label} {', '.join(names)}" for label, names in (("unknown", unknown), ("missing", missing)) if names))
    for key, value in values.items():
        kind = tool.inputs[key].kind
        # True is also an int in Python, so a yes/no must not pass as a number.
        if not isinstance(value, TYPES[kind]) or (kind == "number" and isinstance(value, bool)):
            raise ToolError(f"{name}: '{key}' must be {kind}")
        if kind == "text" and tool.inputs[key].required and not value.strip():
            raise ToolError(f"{name}: '{key}' is empty")
    return dict(values)


def offer(enabled) -> list[dict]:
    """Descriptions for the AI: only tools named in `enabled`, built, and not reserved for the user."""
    kinds = {"text": "string", "number": "integer", "yes/no": "boolean", "list": "array", "table": "object"}
    offered = []
    for name in enabled:
        tool = get(name)
        if tool.status not in ("live", "offline"):
            raise ToolError(f"{name} is {tool.status}, so it cannot be enabled")
        if tool.approval == "user":
            raise ToolError(f"{name} needs the user's own words, so the AI cannot be given it")
        offered.append({
            "name": name, "description": f"{tool.does} Example: \"{tool.say}\"",
            "parameters": {
                "type": "object", "additionalProperties": False,
                "properties": {k: {"type": kinds[i.kind], "description": i.about} | ({"items": {}} if i.kind == "list" else {})
                               for k, i in tool.inputs.items()},
                "required": [k for k, i in tool.inputs.items() if i.required]}})
    return offered


def as_markdown() -> str:
    def table(head, rows):
        return ["| " + " | ".join(head) + " |", "|" + " --- |" * len(head),
                *("| " + " | ".join(cell.replace("|", "/") for cell in row) + " |" for row in rows), ""]

    lines = ["# Winston's tool library", "",
             "Made from `core/winston_core/toollibrary.py`. Change that file, then run it to rebuild this page.", "",
             "Being on this list does not switch a tool on.", ""]
    lines += table(("Status", "Meaning", "Tools"),
                   [(s, about, str(sum(t.status == s for t in TOOLS))) for s, about in STATUSES.items()])
    lines += table(("May do", "Meaning"), ACCESS.items())
    lines += table(("Approval", "Meaning"), APPROVAL.items())
    for group in dict.fromkeys(t.group for t in TOOLS):
        tools = [t for t in TOOLS if t.group == group]
        lines += [f"## {group}", ""]
        lines += table(("Tool", "What it does", "He might say", "Runs on", "May do", "Approval", "Status"),
                       [(f"`{t.name}`", t.does, t.say, t.runs_on, t.access, t.approval, t.status) for t in tools])
        notes = [f"- `{t.name}`: {t.feel}" for t in tools if t.feel]
        lines += ["How it should feel:", "", *notes, ""] if notes else []
    lines += ["## Where the code is", "",
              *table(("Tool", "Needs", "Code"),
                     [(f"`{t.name}`", ", ".join(k if i.required else f"{k} (optional)" for k, i in t.inputs.items()) or "nothing",
                       f"`{t.code}`" if t.code else "none yet") for t in TOOLS])]
    return "\n".join(lines).rstrip() + "\n"


if __name__ == "__main__":
    page = Path(__file__).resolve().parents[2] / "docs" / "TOOLS.md"
    page.write_text(as_markdown(), encoding="utf-8", newline="\n")
    print(f"Wrote {page} ({len(TOOLS)} tools)")
