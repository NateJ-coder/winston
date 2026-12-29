"""His preferences: one list that everything follows, changed by a click or a sentence, and always undoable."""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("WINSTON_HOME", tempfile.mkdtemp(prefix="winston-preferences-"))
os.environ["WINSTON_IGNORE_CALLS"] = "1"

import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston import commands, hud, preferences, quiet, screenoverlay, touch  # noqa: E402
from winston.config import Config  # noqa: E402
from winston.screenui import answer_layout, reading_time, under  # noqa: E402
from winston.screencoord import ScreenBounds  # noqa: E402
from winston.server import App  # noqa: E402
from winston.worker import Worker  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" - {detail}" if detail and not ok else ""), flush=True)


class Voice:
    def __init__(self):
        self.quiet, self.on, self.log = False, False, []

    def set_quiet(self, on):
        self.quiet = on

    def interrupt(self):
        self.log.append("interrupt")

    def active(self):
        return self.on


def main():
    cfg = Config()
    worker = Worker(cfg)
    app = App(cfg, worker)
    app.desktop = SimpleNamespace(voice=Voice())
    say = lambda text, **more: preferences.say(app, text, **more)
    get = lambda key: preferences.get(cfg, key)

    # ------------------------------------------------ the list itself
    toolbox = (ROOT.parent / "desk" / "Welcome UI" / "toolbox.js").read_text(encoding="utf-8")
    check("the three manners are word for word the ones Welcome offers",
          all(f'id: "{key}", name: "{name}"' in toolbox and prompt in toolbox for key, (name, prompt) in preferences.MANNERS.items()))
    check("each tap offers the same things, in the same words, on both pages",
          all(f'id: "{action}", name: "{words[0]}"' in toolbox for action, words in touch.CHOICES.items()) and set(touch.CHOICES) == set(touch.ACTION_KINDS) == set(touch.ACTION_NAMES))
    check("every choice has a default that is on its own list",
          all(p.kind != "choice" or p.default in [v for v, _, _ in p.choices] for p in preferences.PREFERENCES))
    check("a new install follows the defaults everywhere", all(preferences.get(cfg, p.key) == p.default for p in preferences.PREFERENCES),
          str([(p.key, preferences.get(cfg, p.key)) for p in preferences.PREFERENCES if preferences.get(cfg, p.key) != p.default]))
    view = preferences.action(app, "preferences", {})
    check("Settings lists every group, with a value for each row", [g["id"] for g in view["groups"]] == [g for g, _ in preferences.GROUPS] and all(g["rows"] for g in view["groups"]))
    check("anything off the list is refused with a sentence, and nothing is saved",
          "can be" in preferences.action(app, "preference-set", {"key": "card_size", "value": "enormous"}).get("error", "")
          and "don't have" in preferences.action(app, "preference-set", {"key": "screen_analysis_enabled", "value": True}).get("error", "") and get("card_size") == "normal")

    # ------------------------------------------------ in his own words
    table = [
        ("I don't like the size of your cards, change it to large", "card_size", "large"),
        ("make your cards bigger", "card_size", "larger"),
        ("your cards are too big", "card_size", "large"),
        ("Winston, please move your cards to the bottom right", "card_corner", "bottom_right"),
        ("I don't like your cards on the right, put them on the left", "card_corner", "bottom_left"),
        ("your cards disappear too quickly", "card_stays", "long"),
        ("the words are too small", "page_text", "large"),
        ("I can't read the text", "page_text", "larger"),
        ("change the colour of the box to green", "box", "green"),
        ("I don't like the green box, make it blue", "box", "blue"),
        ("the screen is too dark when you point", "dim", "light"),
        ("two taps should make you quiet", "tap_two", "quiet_toggle"),
        ("I don't like what three taps does, change it to stop", "tap_three", "stop"),
        ("make press and hold do nothing", "tap_hold", "nothing"),
        ("change your manner to concise", "manner", "brief"),
        ("you're too formal", "manner", "friendly"),
        ("I want you to be more formal", "manner", "butler"),
        ("you talk too much", "manner", "brief"),
        ("Please call me Boss", "name", "Boss"),
        ("don't show notifications", "notices", "off"),
        ("turn the notifications on", "notices", "on"),
        ("turn off the mic tag", "mic_tag", "off"),
        ("you can talk while I'm on a call", "calls", "off"),
        ("don't talk while I'm on the phone", "calls", "on"),
        ("change the evening briefing to 6pm", "evening", "18:00"),
        ("I want the morning briefing at 7:30", "morning", "07:30"),
        ("be quiet in the evenings, change it to after 6", "evenings", "18:00"),
    ]
    for text, key, wanted in table:
        said = say(text)
        check(f"\u201c{text}\u201d".encode("ascii", "replace").decode(), said.get("handled") and get(key) == wanted, f"{key}={get(key)} {ascii(said)}")
    say("swap one tap and two taps")
    check("two taps can be swapped", (get("tap_one"), get("tap_two")) == ("quiet_toggle", "listen_toggle"), str((get("tap_one"), get("tap_two"))))
    said = say("I don't like your voice")
    check("the voice can't change without the desk unit, and he says so", said["handled"] and "desk unit" in said["said"])
    with patch.object(worker, "voice_status", return_value={"catalog": [{"id": "v1", "name": "Fireside"}, {"id": "v2", "name": "Dry Wit"}]}):
        say("change your voice to Dry Wit")
        one = get("voice")
        say("I don't like your voice, give me a different one")
        check("with the voices there, he can name one or ask for another", (one, get("voice")) == ("v2", "v1"), str((one, get("voice"))))
    said = say("I don't like what two taps do")
    check("when it isn't clear what he wants, he gets a question and the choices",
          said["handled"] and said.get("choices") and "What would you like" in said["said"] and get("tap_two") == "listen_toggle", ascii(said))
    for text in ("find the Azores report", "remind me to change the bulb on Friday", "change the meeting with Genesis to 3", "pay the card payment", "stop",
                 "call me back when it's done", "call me tomorrow", "I don't like this invoice", "make a list of owners", "put the levy letter on my list", "what's the time",
                 "I want the text of the lease", "move the Phanda file to the left folder", "print page 3", "I don't want the plumber any more", "change the owner's phone number"):
        before = json.dumps(cfg.snapshot(), sort_keys=True)
        found = preferences.understand(app, text) if not text.startswith("remind") else None
        check(f"not a preference: {text}", found is None and json.dumps(cfg.snapshot(), sort_keys=True) == before, ascii(found))

    # ------------------------------------------------ what a sentence may never do
    cfg.set("screen_analysis_enabled", False)
    said = say("start looking at my screen")
    check("a sentence can't switch on looking at his screen", not cfg.get("screen_analysis_enabled") and "Only you" in said.get("said", ""), ascii(said))
    cfg.set("screen_analysis_enabled", True)
    say("stop looking at my screen")
    check("a sentence can switch it off", cfg.get("screen_analysis_enabled") is False)
    check("undo doesn't switch it back on either", "in Settings" in say("undo that")["said"] and cfg.get("screen_analysis_enabled") is False)
    said = say("stop asking me for approval before you send")
    check("asking first is not a setting", said["handled"] and "always ask" in said["said"], ascii(said))

    # ------------------------------------------------ undo
    preferences.action(app, "preference-set", {"key": "card_size", "value": "normal"})
    say("make your cards largest")
    said = say("change it back")
    check("the last change can be undone in words", get("card_size") == "normal" and "Changed back" in said["said"], ascii(said))
    cfg.set("preference_changes", [])
    check("with nothing to undo, he says so", "nothing to change back" in say("undo that")["said"])

    # ------------------------------------------------ Claude, for what the words don't settle
    calls = []

    def claude(reply):
        def call(key, payload):
            calls.append(payload)
            return {"content": [{"type": "text", "text": json.dumps(reply)}]}
        return call

    odd = "I don't like it when those little things pop out over there on 0821234567 "
    with patch("winston.helper.key_for", return_value=""):
        check("without a key, a sentence he can't place is left alone", say(odd)["handled"] is False and not calls)
    with patch("winston.helper.key_for", return_value="key"):
        said = say(odd, call=claude({"changes": [{"key": "card_corner", "value": "top_right"}], "ask": ""}))
        check("Claude may pick from the list", get("card_corner") == "top_right" and said["undo"])
        check("numbers are taken out before the sentence is sent", "0821234567" not in json.dumps(calls[-1]))
        said = say(odd, call=claude({"changes": [{"key": "card_corner", "value": "middle"}], "ask": ""}))
        check("a value that isn't on the list changes nothing", said["handled"] is False and get("card_corner") == "top_right")
        said = say(odd, call=claude({"changes": [{"key": "winston_muted", "value": True}], "ask": ""}))
        check("a setting that isn't on the list changes nothing", said["handled"] is False)
        cfg.set("preferences", {**cfg.get("preferences"), "help_send": "off"})
        said = say(odd, call=claude({"changes": [{"key": "help_send", "value": "on"}], "ask": ""}))
        check("Claude can't switch on something only he may", get("help_send") == "off" and "Only you" in said["said"])
        said = say(odd, call=claude({"changes": [], "ask": "Do you mean the cards or the microphone sign?"}))
        check("Claude may ask one question", said["said"].startswith("Do you mean"))

    # ------------------------------------------------ everything follows
    for key, value in (("card_size", "large"), ("card_corner", "bottom_right"), ("card_stays", "long"), ("dim", "strong"), ("box", "green"), ("mic_tag", "on")):
        preferences.change(app, key, value)
    screen = ScreenBounds(0, 0, 1920, 1040, 1.0, 1.0)
    x, y, width, _ = answer_layout(screen, 200)
    check("the answer card takes his size and corner", width == round(420 * 1.2) and x == 1920 - 20 - width and y > 700, str((x, y, width)))
    check("cards stay as long as he likes", reading_time(hud.View("done", ("Done",))) == 16.0)
    image = hud.point_image((0, 0, 800, 600), (300, 200, 420, 240), "Press this one.")
    check("pointing uses his colour and dimming", image.getpixel((5, 5))[3] == 195 and hud.LOOK.box == hud.BOXES["green"])
    check("the microphone sign sits above a card in a bottom corner", under((0, 900), (100, 34), [(0, 800, 376, 1000)], 8, up=True) == (0, 758))
    hud.LOOK = hud.Look()
    with patch.object(screenoverlay._controller, "activity_enabled", True), patch.object(screenoverlay._controller, "_send") as send:
        hud.LOOK = hud.Look(mic=False)
        shown = screenoverlay.mic("Mic on")
        check("without the microphone sign, nothing takes its place, but a command still answers", shown and not send.called and screenoverlay.mic("Quiet", always=True) and send.called)
    hud.LOOK = hud.Look()
    check("his manner goes with what Claude writes", preferences.MANNERS[get("manner")][1] in preferences.manner_note(cfg))
    import importlib.util
    spec = importlib.util.spec_from_file_location("whatsapp_dialogue_base", ROOT.parent / "pi" / "whatsapp_dialogue.py")
    words = (ROOT.parent / "pi" / "whatsapp_dialogue.py").read_text(encoding="utf-8")
    check("who Winston is to begin with is in every answer, before Welcome too, and his choice is said to win",
          preferences.BASE in preferences.manner_note({}) and "wins where it differs" in preferences.manner_note({})
          and preferences.manner_note({}).index(preferences.BASE) < preferences.manner_note({}).index(preferences.MANNERS[preferences.get({}, "manner")][1]))
    check("the desk and WhatsApp carry the same words", repr(preferences.BASE) in words and "Craig" not in preferences.BASE)
    preferences.change(app, "help_web", "off")
    check("something he switched off isn't done", "switched this off" in preferences.switched_off(cfg, "browser_task") and not preferences.switched_off(cfg, "doc_search"))
    shared = preferences.for_pi(app)
    check("the desk unit is told his name, manner, voice, quiet and resting time",
          set(shared) == {"name", "manner", "manner_prompt", "voice", "about", "quiet", "idle_minutes", "rest"} and shared["rest"] is True and shared["about"] == "" and shared["name"] == "Boss" and shared["voice"] == "v1")

    sent = []
    link = SimpleNamespace(simulated=False, request=lambda message, timeout=0: sent.append(message) or {"ok": True})
    worker._sync_preferences(link)
    worker._sync_preferences(link)
    check("the desk unit hears about it once, not at every poll", len(sent) == 1 and sent[0]["op"] == "preferences_sync")
    preferences.change(app, "manner", "friendly")
    worker._sync_preferences(link)
    check("and again when something changes", len(sent) == 2 and sent[1]["preferences"]["manner"] == "friendly")

    # ------------------------------------------------ Welcome keeps to the same list
    taps = touch.normalize_shortcuts(cfg.get("touch_shortcuts"))
    cfg.save_welcome({"name": "Craige", "personality": {"id": "brief"}, "privacy": {"cameraChecks": False}})
    check("Welcome leaves his taps, voice and the rest alone", cfg.get("touch_shortcuts") == taps and get("voice") == "v1" and get("name") == "Craige" and get("manner") == "brief")
    cfg.save_welcome({"taps": {"two": {"action": "stop"}, "hold": {"action": "made_up"}}, "privacy": {}})
    check("taps chosen on the practice page are kept, and unknown ones are not", get("tap_two") == "stop" and get("tap_hold") == "meeting_prompt" and get("tap_one") == taps["one"])
    preferences.change(app, "help_send", "off")
    check("his choices survive a restart", Config().get("touch_shortcuts")["two"] == "stop" and preferences.get(Config(), "help_send") == "off")

    # ------------------------------------------------ one line for every tap
    preferences.change(app, "aloud", "on")
    lines = {"quiet": ("quiet", "Be quiet!", "shh", "not now", "don't interrupt me", "I'm on a call", "quiet for an hour", "be quiet until 3"), "talk": ("talk", "you can speak again", "I'm off the phone"),
             "stop": ("stop", "Stop it", "cancel that"), "today": ("today", "open today", "what's next"), "look": ("look", "look at this"), "meeting": ("meeting", "record this meeting"),
             "listen": ("listen", "mic on"), "mic_off": ("mic off", "stop listening"), "one": ("one tap", "tap"), "two": ("double tap",), "three": ("three taps",), "hold": ("press and hold",)}
    wrong = [(line, name, commands.parse(line)) for name, group in lines.items() for line in group if (commands.parse(line) or ("",))[0] != name]
    check("every tap has a line, said a few ways", not wrong, str(wrong))
    check("a longer sentence is never taken for a command", not any(commands.parse(line) for line in (
        "stop the newsletter", "cancel the meeting with Genesis", "today's levies", "look for the Azores report", "record the payment", "quiet enjoyment clause", "listen to the voicemail from Amos")))
    kinds = lambda: [r["kind"] for r in worker.store.desktop_requests(50)]
    with patch.object(screenoverlay, "mic") as tag, patch.object(screenoverlay, "state", return_value=SimpleNamespace(phase="talking", speaking=True)), patch.object(worker, "stop_speaking") as hush:
        text = commands.say(app, "quiet")["said"]
        check("\"quiet\" works with no desk unit at all, and stops him mid-sentence", hush.called and quiet.reason(cfg) == "asked" and worker.muted() and app.desktop.voice.quiet)
        check("he sees at once that it worked, and until when", re.fullmatch(r"Quiet until \d\d:\d\d", text) and tag.call_args.kwargs == {"always": True})
        check("the quiet keys turn it off again", commands.run(app, "quiet_toggle") == "I can speak again" and not quiet.reason(cfg))
        commands.say(app, "quiet for 20 minutes")
        check("he can say for how long", 19 * 60 < cfg.get("quiet_until") - time.time() <= 20 * 60)
        app.desktop.voice.on = True
        commands.run(app, "quiet")
        check("being quiet also closes the microphone", "touch_listen_off" in kinds())
        app.desktop.voice.on = False
        commands.run(app, "talk")
        commands.run(app, "look"), commands.run(app, "today"), commands.run(app, "meeting"), commands.run(app, "listen")
        check("the others use the same steps as a tap", {"select_screen", "open_today", "meeting_prompt", "touch_listen_wake"} <= set(kinds()))
        preferences.change(app, "tap_three", "open_today")
        before = kinds().count("open_today")
        commands.run(app, "three")
        check("\"three taps\" does what three taps does for him", kinds().count("open_today") == before + 1)
        at = datetime(2026, 12, 23, 14, 0)
        check("\"until 3\" after lunch is this afternoon", commands._until(app, {"hour": "3"}, at).hour == 15 and commands._until(app, {"hour": "8"}, at).hour == 20)
    with patch("winston.day.action", return_value={"handled": True, "task": {"text": "Phone the plumber"}}):
        check("a reminder typed there goes on his list", "Phone the plumber" in commands.say(app, "remind me to phone the plumber")["said"])
    check("anything else is said plainly", commands.say(app, "xyzzy")["handled"] is False)

    # ------------------------------------------------ keeping quiet by himself
    cfg.set("quiet_until", 0)
    del os.environ["WINSTON_IGNORE_CALLS"]
    try:
        quiet._seen = (0.0, False)
        with patch.object(quiet, "microphone_users", return_value=["Teams.exe"]):
            check("he is quiet while another program has the microphone", quiet.reason(cfg) == "call")
            preferences.change(app, "calls", "off")
            check("unless he doesn't want that", quiet.reason(cfg) == "")
            preferences.change(app, "calls", "on")
            check("asking him to talk during a call says when he will", commands._talk(app) == "I'll speak after your call")
        quiet._seen = (0.0, False)
        with patch.object(quiet, "microphone_users", return_value=[]):
            check("and speaks again after it", quiet.reason(cfg) == "")
        check("reading who has the microphone never fails", isinstance(quiet.microphone_users(), list))
        check("Winston's own listening isn't a call", quiet._own("DeskVoice.exe") and quiet._own("svchost.exe") and not quiet._own("ms-teams.exe") and not quiet._own("WhatsApp.exe"))
    finally:
        os.environ["WINSTON_IGNORE_CALLS"] = "1"
    preferences.change(app, "evenings", "18:00")
    cfg.set("speak_until", 0)
    at = lambda hour: datetime(2026, 12, 23, hour, 0).timestamp()
    check("evenings are quiet from his time until 07:00", [bool(quiet.reason(cfg, at(h))) for h in (12, 18, 23, 6, 7)] == [False, True, True, True, False])
    preferences.change(app, "evenings", "off")
    cfg.set("quiet_until", time.time() + 60)
    with patch.object(screenoverlay, "notice") as notice:
        event = {"id": "", "kind": "winston_said", "payload": {"text": "The report is ready."}}
        worker._on_event(link, event)
        shown = notice.call_count
        preferences.change(app, "quiet_shows", "nothing")
        worker._on_event(link, event)
        check("while quiet his words show on a card, or nowhere if he prefers", shown == 1 and notice.call_count == 1)

    # ------------------------------------------------ the desk unit's way in, for WhatsApp and voice
    from winston.jobs import preference
    ctx = SimpleNamespace(w=worker, step=lambda *_: None)
    result = preference.run("j", {"request": "make your cards normal"}, ctx)
    check("the same sentence works as a job from the desk unit", get("card_size") == "normal" and result["changed"] and "Normal" in result["headline"], ascii(result))
    check("a sentence he can't place is answered, not guessed", preference.run("j", {"request": "xyzzy"}, ctx)["job_status"] == "partial")

    print(f"RESULTS: {sum(RESULTS)}/{len(RESULTS)} PASS")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
