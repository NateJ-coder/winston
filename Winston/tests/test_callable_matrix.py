"""Everything Winston can do, by every way he can be asked: at the desk aloud, on WhatsApp, typed in the Ask box, by a tap.

Each cell is either callable (the request has a real place to go, and the PC has code registered to run it) or it is refused in a
plain sentence that says where to ask instead. A cell that is neither fails. No model, network, Pi or PC is used: this checks that
the lists on the Pi and on the PC agree with each other, which is what broke on launch day ("I don't have access to your screen").

    python Winston/tests/test_callable_matrix.py           prints the table that docs/LAUNCH-DAY-ISSUES.md ends with
"""
from __future__ import annotations

import os
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
os.environ.setdefault("WINSTON_HOME", tempfile.mkdtemp(prefix="winston-matrix-"))
sys.path[:0] = [str(HERE.parent), str(PROJECT / "pi"), str(PROJECT / "core")]

import whatsapp_dialogue as dialogue  # noqa: E402
import winston_jobs as wj  # noqa: E402
from winston import commands, touch  # noqa: E402
from winston import worker as wmod  # noqa: E402

SERVICE = (PROJECT / "pi" / "winston_whatsapp.py").read_text(encoding="utf-8")
SPOKEN = {t["name"] for t in dialogue.COMMON + dialogue.OPERATOR}
ON_THE_PI = {"look_up_online", "work_it_out", "get_help", "get_status", "send_last_draft", "keep_that_tool"}   # answered by the desk unit itself
SETTINGS_ONLY = "Settings only, by design: it needs his own hands at the PC"

# what it is, the dialogue's tool, the PC's job, a sentence for the Ask box, the tap that does it, why a missing cell is right
ROWS = [
    ("Read an email", "read_email", "outlook_read", None, None, ""),
    ("Draft or send an email", "write_email", "email_write", "draft an email to Sam saying hello", None, ""),
    ("Send the draft he has", "send_last_draft", None, None, None, ""),
    ("Read the calendar", "read_calendar", "calendar", None, None, ""),
    ("Open a meeting link", "open_meeting_link", "calendar", None, None, ""),
    ("Look something up, spoken", "look_up_online", None, None, None, ""),
    ("Lookup page on his screen", "look_up_online", "lookup_show", "look up vervet monkeys", None, ""),
    ("Look at his screen", "look_at_screen", "screen_observe", "look", "screen_select", ""),
    ("Show me where", "point_at_screen", "screen_point", "show me where to sign in", None, ""),
    ("Find a file", "search_files", "doc_search", None, None, ""),
    ("Print a document", "print_document", "print_file", None, None, ""),
    ("Sign a PDF", "sign_document", "pdf_sign", None, None, ""),
    ("Check the PC", "check_pc", "pc_check", None, None, ""),
    ("Change how Winston behaves", "change_preference", "preference_change", "make your cards bigger", None, ""),
    ("Open a setting", "change_preference", "preference_change", "open settings", None, ""),
    ("Microphones on or off", None, None, "listen", "listen_toggle", "aloud he says “be quiet”; a tap or the box opens them again"),
    ("Open Today", None, None, "today", "open_today", "it is a window on his PC"),
    ("Quiet", "change_preference", "preference_change", "quiet", "quiet_toggle", ""),
    ("Stop what he is doing", None, None, "stop", "stop", "aloud and on WhatsApp “stop” is heard before the dialogue"),
    ("Meeting recording question", None, None, "meeting", "meeting_prompt", "it is asked on his PC"),
    ("A tool made in the workshop", "work_it_out", None, None, None, ""),
    ("Anything else (the fallback)", "work_it_out", None, None, None, ""),
    ("Help with what Winston can do", "get_help", None, None, None, ""),
    ("His signature", None, None, None, None, SETTINGS_ONLY),
    ("Teach his face", None, None, None, None, SETTINGS_ONLY),
    ("Choose or hear a voice", "change_preference", "preference_change", None, None, ""),
]
FAILED = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else " - " + str(detail)[:300]), flush=True)
    if not ok:
        FAILED.append(name)


def typed(sentence):
    """Whether the Ask box has somewhere to send this, without running it."""
    text = sentence.strip()
    return bool(commands.parse(text) or commands.LOOK_UP.fullmatch(text) or commands.SHOW_ME.match(text)
                or re.match(r"(?i)(?:draft|send|write|reply)\b.*\be?-?mail|(?:draft|send) an? ", text)
                or re.search(r"(?i)\b(?:cards?|voice|manner|taps?|bigger|smaller|quieter|louder)\b", text))


def cells(row):
    what, tool, kind, sentence, tap, why = row
    spoken = bool(tool) and tool in SPOKEN and (tool in ON_THE_PI or f'"{tool}"' in SERVICE)
    job = kind is None or (kind in wj.RELEASE_TOOLS and wj.RELEASE_TOOLS[kind]["kind"] in wmod.JOB_KINDS)
    voice = "yes" if spoken and job else "no"
    box = "yes" if sentence and typed(sentence) else "no"
    by_tap = "yes" if tap and tap in touch.ACTION_KINDS else "no"
    return voice, voice, box, by_tap


def table():
    lines = ["| What | Aloud at the desk | WhatsApp | Typed in the Ask box | A tap |", "|---|---|---|---|---|"]
    for row in ROWS:
        voice, whatsapp, box, by_tap = cells(row)
        note = lambda cell, away: "yes" if cell == "yes" else away
        lines.append(f"| {row[0]} | {note(voice, row[5] or 'no')} | {note(whatsapp, row[5] or 'no')} | "
                     f"{note(box, 'handed to the same conversation' if voice == 'yes' else row[5] or 'no')} | {note(by_tap, 'not a tap')} |")
    return "\n".join(lines)


def main():
    for row in ROWS:
        what, tool, kind, sentence, tap, why = row
        voice, _, box, by_tap = cells(row)
        if tool:
            check(f"{what}: the dialogue has '{tool}' and the desk unit accepts it", tool in SPOKEN and (tool in ON_THE_PI or f'"{tool}"' in SERVICE))
        if kind:
            check(f"{what}: the Pi can ask for '{kind}'", kind in wj.RELEASE_TOOLS)
            check(f"{what}: the PC has code for '{kind}'", wj.RELEASE_TOOLS.get(kind, {}).get("kind") in wmod.JOB_KINDS)
        if sentence:
            check(f"{what}: the Ask box takes “{sentence}”", box == "yes")
        if tap:
            check(f"{what}: '{tap}' is something a tap can be set to", by_tap == "yes")
        check(f"{what}: reachable somewhere, or the reason is written down", "yes" in (voice, box, by_tap) or bool(why))
    # every job the Pi may ask for exists on the PC, and nothing the dialogue offers is missing from the desk unit
    for name, spec in wj.RELEASE_TOOLS.items():
        check(f"the PC knows the job '{name}'", spec["kind"] in wmod.JOB_KINDS, spec["kind"])
    for name in sorted(SPOKEN):
        check(f"the desk unit handles the dialogue's '{name}'", name in ON_THE_PI or f'"{name}"' in SERVICE)
    # what the Ask box says when it can't: plain, and it says where to ask
    said = Path(commands.__file__).read_text(encoding="utf-8")
    check("the Ask box cannot place “what came in from Antonio today”, and says where else to ask",
          not typed("what came in from Antonio today") and "ask me aloud or on WhatsApp" in said)
    desk_page = (Path(commands.__file__).parent / "ui").parent.parent.parent / "desk" / "Today UI" / "today.js"
    check("what the Ask box cannot place is handed to the same conversation as a spoken question, in the window and on the typed line",
          "desk_type" in said and (not desk_page.is_file() or '"ask-desk"' in desk_page.read_text(encoding="utf-8")))
    # the sentence he got on launch day must be gone: looking at the screen now has a tool, and its 'off' names the setting
    from winston import preferences
    off = preferences.switched_off(type("C", (), {"get": lambda self, key, default=None: False})(), "screen_observe")
    check("a look at the screen that is switched off names the setting", "Looking at your screen" in off and "Settings" in off, off)
    print()
    print(table())
    print(f"\n{'ALL PASSED' if not FAILED else 'FAILED: ' + '; '.join(FAILED)}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
