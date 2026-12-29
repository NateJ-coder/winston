"""Read-only capability knowledge shared by the desk, the Pi and future model clients."""
from functools import lru_cache
import json
from pathlib import Path
import re


# The snapshot ships with Practice and is generated from winston_core.toollibrary.
# The standalone Pi installation places the same JSON beside this module.
@lru_cache(maxsize=1)
def entries():
    folder = Path(__file__).resolve().parent
    path = folder / "ui" / "Practice" / "coverage.json"
    if not path.is_file():
        path = folder / "coverage.json"
    return {row["name"]: row for row in json.loads(path.read_text(encoding="utf-8"))["rows"]}


# Human entry points that cannot be inferred from a dispatcher schema.
# Each entry supplies search phrases, a practical first step and its channel.
WALKS = {
    "screen_select": ("select my screen|screen selection|screen picker|select part|show you my screen|crosshair|select something on my screen|select an area",
                      "At the desk, tap the touch pad three times. Drag around the part you want me to see and release. Esc cancels.", "desk"),
    "screen_watch": ("watch my screen|watch the screen|screen monitoring",
                     "Ask for a screen watch, give the duration, then approve the watch for that session.", ""),
    "screen_observe": ("screenshot|screen shot|look at my screen",
                       "Ask for one screen capture and specify which display to use. Approve the capture when prompted.", ""),
    "screen_point": ("show me where|where to click|find a button|point at something|point to something",
                     "Leave the program you're stuck in open, then type what you're trying to do in Ask Winston, starting with “Show me where”. I dim the screen and put a box around the right spot.", "desk"),
    "outlook_confirmed_send": ("send an email|send email|send mail|send a draft|send an attachment|send an e mail|send emails|send it",
                               "Say “send an email to”, then who and what. That is all: I write it, send it, and tell you exactly what went. To confirm or change your mind, say “stop” or press Esc twice in the first few seconds. If you say “draft” instead, it stays unsent. The sending mailbox is connected in Settings → Microsoft 365.", ""),
    "email_write": ("draft an email|write an email|email draft|email someone|write to someone|draft and send|draft or send|draft and sending|drafting and sending|between draft",
                    "Two words, two results. “Draft an email to Antonio saying the plumber comes on Friday” writes it and leaves it unsent. “Send an email to Antonio saying …” writes it and sends it. After a draft, say “send it” and it goes.", ""),
    "azores_financials_draft": ("attach a report|attach a file|financial statements|azores report",
                               "Try “Find the Azores report.” Choose the year, then open the unsent draft and inspect its attachment.", ""),
    "doc_search": ("find a file|find a document|find a report|search for files|search files",
                   "Give the property, year and a detail from the document. Choose the matching version before opening or attaching it.", ""),
    "file_edit_copy": ("edit a file|edit a document|edit a workbook",
                       "Choose the verified source, describe the exact change, and review the new copy.", ""),
    "file_ocr": ("read a scan|read a scanned|ocr",
                 "Choose the scanned image or PDF from an approved folder and approve local OCR.", ""),
    "lookup": ("research|look something up|lookup|look up|citations|search the web|google something|search online",
               "Type look up and your question in Ask Winston, or ask me on WhatsApp. I search the web, and every sentence has a number that shows where it comes from. Your files and emails are never sent.", "desk"),
    "outlook_read": ("read my email|read an email|read my emails|read emails|read my mail|read my inbox|check my email|check my inbox|unread email|what came in|latest email",
                     "Ask me, for example “Read me the latest email from Zerilda”, “What came in this morning?” or “Sum up the thread about the geyser”. I only read: nothing is sent, marked or deleted. Reading sends the email’s text to Anthropic to be worked on, and what I say aloud to ElevenLabs. Switch it on in Settings → Email and calendar → Choose exactly what I may use → Read your emails.", ""),
    "calendar": ("my calendar|my diary|what's on today|whats on today|what is on today|next meeting|my meetings|my appointments|join a meeting|zoom link|meeting link",
                 "Ask me “What’s on today?”, “When is my next meeting?” or “What meetings do I have this week?”. When a meeting has a Zoom or Teams link, say “open the meeting link” and I open it on your PC. Connect your calendar in Settings → Email and calendar.", ""),
    "preference_change": ("change your settings|change how you|change your voice|change your manner|my preferences|change my preferences|bigger cards",
                          "Tell me what you don't like and what you'd like instead, for example “I don't like your cards there, move them to the right”. Say “undo that” to go back. It's all in Settings too, under How you like things.", "desk"),
    "Typed commands": ("tap doesn't work|tap does not work|tap didn't work|be quiet|keep you quiet|stop you talking|short commands|keyboard",
                       "Press Ctrl+Alt+Q to hush me at once, in any program. Ctrl+Alt+W opens a line where you can type quiet, talk, stop, listen, today, look or meeting.", "desk"),
    "Fixed touch gestures": ("touch pad|touch controls|tap controls|double tap|three taps|get your attention",
                             "Open Settings → Tapping my head. You can choose what each tap does there. To begin with, one tap controls listening, two open Today, three select part of the screen, and a hold asks about recording a meeting. Touching me while I speak always stops me.", "desk"),
    "Windows microphone routing": ("microphone|change mic|test my mic|default input",
                                   "Open Settings → Microphone. Choose Follow Windows input or pin a device, start the meter, speak, then stop the test.", "desk"),
    "Meeting recording": ("transcribe a meeting|record a meeting|meeting transcription",
                          "Holding the pad opens the recording question. This build has no verified recording backend.", ""),
    "feedback": ("let nate know|report a bug|report an issue|feature request|suggest a feature|contact nate|tell nate|help with a bug",
                 "Type “Just let Nate know” followed by your note in Ask Winston, or text it to Winston from your enrolled WhatsApp number. The Pi queues it for Nate.", "operator"),
    "maintenance_reports": ("maintenance reports|weekly report|daily digest",
                            "Nate receives a daily report for failed or partial jobs and a weekly activity summary on Monday. These are automatic when the WhatsApp gateway and delivery route are running.", "info"),
}

HELP = re.compile(r"^(?:please\s+)?(?:how (?:do|can|would|should) (?:i|we|you)|how (?:does|do)\b|"
                  r"what (?:can|could) (?:you|winston)\b|what (?:tools|features|capabilities)\b|"
                  r"(?:show|list) (?:me )?(?:all )?(?:your |the )?(?:tools|capabilities|features)\b|"
                  r"how to\b|what else can you\b|help\b|can winston\b|what is .+ for\b)")
STOP = set("how can do does i we you me your winston use help what the a an to my of in with and for about is it which please could would should any".split())


def words(text):
    return re.findall(r"[a-z0-9]+", text.casefold())


def help_request(text):
    value = " ".join(words(text))
    return bool(HELP.match(value) or value in {"capabilities", "tool list", "what are you able to do",
                                              "can you send emails", "can you record a meeting"}
                or any(value == " ".join(words(row["group"])) for row in entries().values()))


def capability_index(registered):
    """Machine-readable knowledge. A described tool does not acquire execution permission."""
    known = set(registered)
    index = {}
    for name, row in entries().items():
        state = row["catalog_status"]
        if state == "live":
            state = "registered" if name in known else "unavailable_on_target"
        elif state == "ui_or_hardware":
            state = row["status"]
        index[name] = {"name": name, "group": row["group"], "description": row["expected"],
                       "example": row["test_case"], "state": state, "approval": row["approval"],
                       "target": row["target"], "instructions": WALKS.get(name, ("", "", ""))[1],
                       "required_inputs": row.get("required_inputs", []),
                       "desk_workflow": WALKS.get(name, ("", "", ""))[2] == "desk"}
    for name in ("feedback", "maintenance_reports"):
        index[name] = {"name": name, "group": "Maintenance", "description": WALKS[name][1],
                       "example": "", "state": "configured_workflow", "approval": "none",
                       "target": "Pi", "instructions": WALKS[name][1]}
    return index


def explain(query, registered, *, channel="desk", connected=None, practice=False, mail_ready=None, role="operator"):
    index = capability_index(registered)
    tokens = words(query)
    text = " " + " ".join(tokens) + " "
    keywords = set(tokens) - STOP
    if "all" in keywords and keywords & {"tools", "capabilities", "features"}:
        groups = sorted({row["group"] for row in index.values()})
        return {"answer": "My guide covers " + ", ".join(groups) +
                ". Ask about a group to see its tools and availability.", "matches": [], "groups": groups}
    for group in sorted({row["group"] for row in index.values()}):
        if " ".join(words(group)) == " ".join(tokens) or text.strip() in {
                "help " + " ".join(words(group)), "what can you do with " + " ".join(words(group))}:
            items = [row for row in index.values() if row["group"] == group]
            live = [r["name"] for r in items if r["state"] == "registered" or r.get("desk_workflow")]
            names = ", ".join(n.replace("_", " ") for n in live)
            answer = ("In " + group + ", the documented tools or desk workflows include " + names + "."
                      if names else group + " is covered in the guide. Ask about a specific tool for its availability.")
            return {"answer": answer, "matches": [r["name"] for r in items]}
    scores = []
    for name, entry in index.items():
        score = 0
        label = " ".join(words(name))
        if f" {label} " in text:
            score = 100
        aliases = WALKS.get(name, ("", "", ""))[0]
        for phrase in filter(None, aliases.split("|")):
            if f" {phrase} " in text:
                score = max(score, 30 + len(phrase.split()))
        matches = keywords & (set(words(entry["description"] + " " + entry["example"] + " " + label)) - STOP)
        if matches and (len(matches) >= 2 or keywords == matches):
            score = max(score, len(matches))
        if score:
            scores.append((score, name))
    scores.sort(reverse=True)
    general = text.strip() in {"help", "capabilities", "tool list", "what can you do", "what else can you do", "what can winston do",
        "what are you able to do", "show me your tools", "list your tools", "what tools do you have"}
    if general or not scores:
        intro = ("I can guide you through finding a document, preparing an email, selecting part of your screen, "
                 "researching a question or reporting an issue to Nate.")
        if not general:
            intro = "I couldn’t match that question to a documented tool."
        return {"answer": intro + " Try “How do I select part of my screen?” or name the feature you want.", "matches": []}
    if len(scores) > 1 and scores[0][0] == scores[1][0] and scores[0][0] < 30:
        options = [name for score, name in scores[:3] if score == scores[0][0]]
        return {"answer": "Which would you like help with? " + " / ".join(x.replace("_", " ") for x in options),
                "matches": options}
    entry = index[scores[0][1]]
    name, state = entry["name"], entry["state"]
    instructions = entry["instructions"]
    surface = WALKS.get(name, ("", "", ""))[2]
    if state in {"blocked", "unimplemented", "offline", "idea", "proposed", "unavailable_on_target"} and surface != "desk":
        lead = {"offline": "This tool is available in offline tests only.", "proposed": "This tool is planned.",
                "idea": "This is a proposed feature."}.get(state, "This feature is unavailable on this target.")
        answer = lead + (" " + instructions if state == "blocked" and instructions else "")
    elif surface == "operator" and role != "operator":
        answer = "Craige can submit feedback from his enrolled operator account."
    else:
        answer = instructions or (entry["description"] + " For example: “" + entry["example"] + "”.")
        if name == "outlook_confirmed_send" and mail_ready is not True:
            answer += " Check the chosen account in Settings before sending."
        if entry["approval"] == "ask" and not any(s in answer.lower() for s in ("approve", "confirm")):
            answer += " I’ll ask for your approval first."
        if state == "registered" and channel == "whatsapp" and name not in ("azores_financials_draft", "email_write", "outlook_confirmed_send"):
            answer += " Use the desk app for this operation."
        if state == "registered" and connected is False:
            answer += " The worker is disconnected; reconnect it in Settings before running the job."
        if practice:
            answer += " You’re in practice mode."
    return {"answer": answer, "matches": [name], "capability": entry}
