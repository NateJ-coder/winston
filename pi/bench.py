"""Tests Winston's parts on the Pi while he runs, one at a time or all of them. Started from Nathan's laptop by "Test Winston Pi.cmd".

Runs as the ordinary account and never needs the Pi's password. What needs a key goes through Winston's own running services, which
hold the keys, so no key is read, shown or moved. Nothing is installed or changed, and no sound is kept. What it prints is saved on
Nathan's laptop: the sentences read out for the test, and Winston's answers to the test questions.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
JOBS = Path(os.environ.get("WINSTON_JOBS", "/var/lib/winston/jobs"))
os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}" if hasattr(os, "getuid") else "")
# Five of the lines he reads in Welcome (desk/Welcome UI/welcome-flow.js): the sounds, numbers and names that go wrong first.
SENTENCES = ("Winston, remind me to phone Zerilda about the geyser at Genesis, unit twelve.",
             "Sixty tenants sent their rent to the bank, but six bills are still pending.",
             "Park the bakkie in the garden and send the owner the total for the burst pipe.",
             "Units thirteen, thirty, fifteen and fifty each owe four thousand five hundred rand in levies.",
             "Ask Mpho and Obekeng to read the meters at Phanda Lodge and Vista Del Monte.")
SERVICES = ("winston-whatsapp", "winston-talk", "winston-brain", "winston-touch")


def say(*what):
    print(*what, flush=True)


def ask(what) -> str:
    say(what)
    return sys.stdin.readline().strip()


def shell(*command, seconds=10) -> str:
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=seconds).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def read(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def warnings(reported: str) -> str:
    """What the Pi's own heat and power flags (`vcgencmd get_throttled`) mean, in plain words. The number stays at the end, for Nate."""
    try:
        flags = int(reported.strip().split("=")[1], 16)
    except (IndexError, ValueError):
        return reported.strip() or "unknown"
    if not flags:
        return "no warnings"
    said = []
    if flags & 0xE:                              # slowed, capped or at its soft heat limit at this moment
        said.append("It is too hot right now and has slowed itself down.")
    elif flags & 0xE0000:                        # the same, at some time since it started
        said.append("It has been too hot since it was switched on and slowed itself down. It is not slowed right now.")
    if flags & 0x1:
        said.append("Its power supply is too weak right now.")
    elif flags & 0x10000:
        said.append("Its power supply has dipped since it was switched on.")
    if flags & 0xE or flags & 0xE0000:
        said.append("Give it more air: check the fan is turning and nothing covers it.")
    return " ".join(said or ["An unknown warning."]) + f" ({reported.strip()})"


def camera_ready(roots, cameras=None):
    """Whether this Pi could learn and check a face at all: (ready, why not). Looks at files only; the camera is never opened.
    The same lines are in pi/bench.py for the tester; a test keeps the two the same."""
    root = next((Path(r) for r in roots if (Path(r) / "verify.py").is_file()), None)
    if root is None:
        return False, "the face program was never installed on this Pi"
    if not (root / "session.py").is_file():
        return False, "the face program on this Pi is the old one, from before Welcome could use it"
    if not all((root / "models" / name).is_file() for name in ("yunet.onnx", "sface.onnx")):
        return False, "the two face models are missing on this Pi"
    if not (root / ".venv" / "bin" / "python").is_file():
        return False, "the camera tools (OpenCV) are not installed on this Pi"
    if not (list(Path("/dev").glob("video*")) if cameras is None else cameras):
        return False, "no camera is plugged into this Pi"
    return True, ""


FACE_ROOTS = ("/var/lib/winston/face",)


SHARED = ("requests", "queue", "approvals", "replies")          # the same list as in update_winston.py; a test keeps the two the same


def group_of(number):
    try:
        import grp
        return grp.getgrgid(number).gr_name
    except (ImportError, KeyError):
        return str(number)


def yes_can_land(group="winston-jobs"):
    """Whether a yes from his PC can become a job: (fine, what is wrong). His PC's account and the gateway's own both write in these
    folders, so the group they share must own them and may write. Looks at the folders only."""
    wrong = []
    for name in SHARED:
        try:
            now = (JOBS / name).stat()
        except FileNotFoundError:
            wrong.append(f"{name} is missing")
            continue
        except OSError:
            wrong.append(f"{name} can't be looked at")
            continue
        if group_of(now.st_gid) != group:
            wrong.append(f"{name} belongs to the group {group_of(now.st_gid)}")
        elif now.st_mode & 0o2070 != 0o2070:
            wrong.append(f"{name} is closed to the group")
    return not wrong, "; ".join(wrong)


# ------------------------------------------------------------------ 1
def health():
    good = True
    for name in SERVICES:
        now = shell("systemctl", "is-active", name) or "unknown"
        good = good and (now == "active" or name == "winston-touch")          # the touch pad isn't wired in yet
        say(f"  {name}: {now}")
    heat = shell("vcgencmd", "measure_temp") or "unknown"
    degrees = re.search(r"([\d.]+)", heat)
    # A Pi 5 runs at 50 to 60 C when it is working and only slows itself at 80 C, so nothing is said below 65.
    say("  temperature:", heat + ("  (warm: worth a look if it stays above 65)" if degrees and float(degrees[1]) >= 65 else "  (normal)" if degrees else ""))
    say("  heat and power:", warnings(shell("vcgencmd", "get_throttled")))
    fine, wrong = yes_can_land()
    say("  a yes from his PC can start work:", "yes" if fine else f"NO, because {wrong}. Run the update again; it puts this right.")
    good = good and fine
    ready, why = camera_ready([os.environ["WINSTON_FACE_ROOT"]] if os.environ.get("WINSTON_FACE_ROOT") else FACE_ROOTS)
    say("  Camera for Welcome:", "ready (the face program, both models, OpenCV and a camera are here)" if ready else f"not ready, because {why}.")
    say("  memory:", next((" of ".join((p[6] + " MB free", p[1] + " MB")) for line in shell("free", "-m").splitlines() if (p := line.split()) and p[0] == "Mem:"), "unknown"))
    out = shell("wpctl", "status")
    sinks = [line.strip(" │├└─") for line in out[out.find("Sinks:"):out.find("Sources:")].splitlines()[1:] if line.strip(" │├└─")] if "Sinks:" in out else []
    say("  sound goes to:", "; ".join(sinks) or "nothing found")
    if not sinks or all("dummy" in s.lower() for s in sinks):
        say("  PROBLEM: no speaker is connected, so he can't be heard.")
        good = False
    state = read(JOBS / "talk" / "state.json")
    if state:
        say(f"  listening: {state.get('state')} ({time.time() - state.get('at', 0):.0f} s ago) | voice problem: {state.get('voice') or 'none'} | microphone problem: {state.get('mic') or 'none'}")
        good = good and not state.get("voice") and not state.get("mic")
    return good


# ------------------------------------------------------------------ 2
def sides(quiet, first, second) -> str:
    """What the three recordings say about the wiring. Each is samples by 2: silence, taps on his left microphone, taps on the right."""
    import numpy as np

    def peak(sound):
        return np.sqrt(np.mean(np.square(sound - sound.mean(axis=0)), axis=0)) if len(sound) else np.zeros(2)
    everything = np.concatenate([quiet, first, second])
    alive = np.abs(everything - everything.mean(axis=0)).max(axis=0) > 1e-6
    if not alive.any():
        return "PROBLEM: both microphones are silent. Check 3.3 V (pin 17), ground, and the data wire (pin 38)."
    if not alive.all():
        return f"PROBLEM: only the {'left' if alive[0] else 'right'} channel has sound. Usually both L/R pads are on the same level: one belongs on ground, the other on VDD."
    if abs(np.corrcoef(everything[:, 0], everything[:, 1])[0, 1]) > .9995:
        return "PROBLEM: both channels are the same sound. Usually both L/R pads are on the same level, or one microphone isn't answering."
    a, b, floor = peak(first), peak(second), peak(quiet)
    if (a.max() < floor.max() * 2) or (b.max() < floor.max() * 2):
        return "UNCLEAR: the taps were hardly louder than the room. Tap closer to the little hole and try again."
    left, right = a[0] / a[1], b[0] / b[1]
    if left > 1.25 and right < .8:
        return "GOOD: both work, and left is left."
    if left < .8 and right > 1.25:
        return "SWAPPED: both work, but left and right have changed places. Nothing is wrong; tell Claude, or swap which L/R pad is on VDD."
    return f"UNCLEAR: both work, but I can't tell which is which ({left:.2f}, {right:.2f}). Tap one at a time, close to its hole."


def microphones():
    import numpy as np
    import winston_voiceid

    def record(source, seconds):
        return np.concatenate([next(source) for _ in range(round(seconds * 10))])
    ask("  When I say TAP, tap gently next to that microphone's hole, over and over. Left and right as you look at Winston's face. Press Enter to start.")
    source = winston_voiceid.pieces()
    try:
        record(source, .5)
        say("  Quiet, please...")
        quiet = record(source, 2)
        say("  TAP the LEFT one now...")
        record(source, 1)
        first = record(source, 3)
        say("  TAP the RIGHT one now...")
        record(source, 1)
        second = record(source, 3)
    finally:
        source.close()
    result = sides(quiet, first, second)
    say(" ", result)
    return result.startswith(("GOOD", "SWAPPED"))


# ------------------------------------------------------------------ 3
def score(said, heard) -> int:
    """Words that came through, out of 100."""
    import winston_voiceid
    said, heard = (winston_voiceid.plain(t) for t in (said, heard))
    row = list(range(len(heard) + 1))
    for i, a in enumerate(said, 1):
        last, row[0] = row[0], i
        for j, b in enumerate(heard, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (a != b))
    return max(0, round(100 - 100 * row[-1] / max(1, len(said))))


def ears():
    import numpy as np
    import winston_ears
    import winston_voiceid
    began = time.time()
    listener = winston_ears.Ears()
    listener._start()
    say(f"  Whisper is ready after {time.time() - began:.1f} s.")
    marks, slow = [], []
    for sentence in SENTENCES:
        ask(f"  Press Enter, wait a second, then say: {sentence}")
        heard = winston_voiceid.hear()
        if heard is None:
            say("  I heard nobody.")
            marks.append(0)
            continue
        both, began = heard[0], time.time()
        louder = int(np.argmax(np.sqrt(np.mean(np.square(both - both.mean(axis=0)), axis=0))))
        sound = winston_voiceid.tidy(both[:, louder])
        words = listener.words(sound)
        marks.append(score(sentence, words["text"]))
        say(f"  I heard: \"{words['text']}\" ({words['status']}, {marks[-1]}% right, {time.time() - began:.1f} s for {len(both) / winston_voiceid.RATE:.1f} s of sound)")
        began = time.time()
        careful = listener.words(sound, beams=5)
        slow.append(score(sentence, careful["text"]))
        say(f"  Listening more carefully: \"{careful['text']}\" ({slow[-1]}% right, {time.time() - began:.1f} s)")
    say(f"  More carefully: {sum(slow) / max(1, len(slow)):.0f}% right.")
    say(f"  Speech to words: {sum(marks) / len(marks):.0f}% of the words right.")
    return sum(marks) / len(marks) >= 80


def elevenlabs(sound) -> dict:
    """What ElevenLabs makes of it, asked through the running service, which holds the key: {"text", "seconds"} or {"error"}."""
    import numpy as np
    talk, mark = JOBS / "talk", uuid.uuid4().hex
    file, began = talk / f"listen-{mark}.pcm", time.time()
    try:
        with open(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
            out.write((np.clip(sound, -1, 1) * 32767).astype("<i2").tobytes())
        write(talk / "listen.json", {"id": mark, "at": time.time()})
        while time.time() - began < 15:
            found = read(talk / "listened.json")
            if found.get("id") == mark:
                return found
            time.sleep(.1)
        return {"error": "Winston's talking part doesn't know this yet. Run \"Let Winston talk\" once, then try again."}
    finally:
        file.unlink(missing_ok=True)


def voices_ask(do, wait, **more) -> dict:
    """Asks the running service, which holds the ElevenLabs key, about the voices made for him. Says how it is going while it waits."""
    talk, mark, began, last = JOBS / "talk", uuid.uuid4().hex, time.time(), ""
    write(talk / "voices-ask.json", {"id": mark, "do": do, "at": time.time(), **more})
    while time.time() - began < wait:
        found = read(talk / "voices-answer.json")
        if found.get("id") == mark:
            if "ok" in found:
                return found
            if found.get("line") and found["line"] != last:
                last = found["line"]
                say("   ", last)
        time.sleep(.2)
    return {"ok": False, "error": "no answer in time; the talking part may be busy or not running"}


def make_voices():
    """The six voices he chooses from in Welcome, made once with ElevenLabs. Running it again makes only the ones that are missing."""
    state = read(JOBS / "talk" / "state.json")
    if not state or time.time() - state.get("at", 0) > 90:
        say("  PROBLEM: the talking part isn't running.")
        return False
    say("  This makes up to six voices in the ElevenLabs account. Each one costs credit, once. It takes a few minutes.")
    if not ask("  Type y to make them, then Enter. Anything else leaves it.").lower().startswith("y"):
        return False
    found = voices_ask("six", 600)
    if not found.get("ok"):
        say("  PROBLEM:", found.get("error"))
        return False
    names = [v["name"] for v in found.get("voices", [])]
    say(f"  He has {len(names)} voice{'s' * (len(names) != 1)} to choose from: {', '.join(names) or 'none'}.")
    while names:
        which = ask("  Type a number to hear one (1 is the first), or just Enter to finish.")
        if not which.strip().isdigit() or not 1 <= int(which) <= len(names):
            break
        heard = voices_ask("play", 60, voice=found["voices"][int(which) - 1]["id"])
        if not heard.get("ok"):
            say("  PROBLEM:", heard.get("error"))
    return len(names) >= 6


def compare():
    """Whisper on the Pi and ElevenLabs online, on the same sentences, and then the choice."""
    import numpy as np
    import winston_ears
    import winston_voiceid
    say("  This sends the five sentences you say now to ElevenLabs. It costs less than a cent.")
    listener = winston_ears.Ears()
    listener._start()
    ways = {"Whisper": lambda s: listener.words(s), "Whisper, careful": lambda s: listener.words(s, beams=5), "ElevenLabs": elevenlabs}
    marks, times = {name: [] for name in ways}, {name: [] for name in ways}
    for sentence in SENTENCES:
        ask(f"  Press Enter, wait a second, then say: {sentence}")
        heard = winston_voiceid.hear()
        if heard is None:
            say("  I heard nobody, so this one doesn't count.")
            continue
        both = heard[0]
        sound = winston_voiceid.tidy(both[:, int(np.argmax(np.sqrt(np.mean(np.square(both - both.mean(axis=0)), axis=0))))])
        for name, listen in ways.items():
            began = time.time()
            found = listen(sound)
            if found.get("error"):
                say(f"    {name}: PROBLEM: {found['error']}")
                continue
            marks[name].append(score(sentence, found["text"]))
            times[name].append(time.time() - began)
            say(f"    {name}: \"{found['text']}\" ({marks[name][-1]}% right, {times[name][-1]:.1f} s)")
    for name in ways:
        say(f"  {name}: " + (f"{sum(marks[name]) / len(marks[name]):.0f}% right, {sum(times[name]) / len(times[name]):.1f} s a sentence" if marks[name] else "no result"))
    if not marks["ElevenLabs"]:
        return False
    now = read(JOBS / "talk" / "hearing.json").get("online") is True
    say(f"  Winston now listens with {'ElevenLabs, and Whisper when the internet is off' if now else 'Whisper only'}.")
    say("  With ElevenLabs, Whisper still waits for his name on the Pi. Only what is said to Winston goes to ElevenLabs.")
    choice = ask("  Type e for ElevenLabs, w for Whisper only, or just Enter to leave it. Then Enter.").lower()
    if choice in ("e", "w"):
        write(JOBS / "talk" / "hearing.json", {"online": choice == "e", "at": time.time()})
        say("  Done. It counts from the next thing you say.")
    return True


# ------------------------------------------------------------------ 4
def write(path, data):
    part = Path(path).with_name(f".{uuid.uuid4().hex[:8]}.tmp")
    part.write_text(json.dumps(data), encoding="utf-8")
    os.replace(part, path)


def voice():
    """Through the running service, which holds the ElevenLabs key. One short greeting."""
    talk = JOBS / "talk"
    state = read(talk / "state.json")
    if not state or time.time() - state.get("at", 0) > 90:
        say("  PROBLEM: the talking part isn't running.")
        return False
    if state.get("state") == "closed":
        say("  His microphones are closed, or he is to be quiet. This opens them, as a tap would.")
    began = time.time()
    if "telling" in state:
        walk = uuid.uuid4().hex
        write(talk / "tell.json", {"walk": walk, "lines": ["Good day. This is Winston, testing my voice."], "anyway": True, "at": time.time()})
        ended = lambda s: (s.get("telling") or {}).get("walk") == walk and s["telling"]["state"] not in ("speaking", "waiting")
    else:
        write(talk / "ask.json", {"id": uuid.uuid4().hex, "do": "wake", "at": time.time()})
        ended = lambda s: time.time() - began > 8
    while time.time() - began < 25 and not ended(state := read(talk / "state.json")):
        time.sleep(.2)
    if state.get("voice"):
        say("  PROBLEM:", state["voice"])
        return False
    say(f"  He says he spoke ({time.time() - began:.1f} s).")
    heard = ask("  Did you hear him? Type y or n, then Enter.").lower().startswith("y")
    if not heard:
        say("  He made the sound but it didn't reach you: check the speaker (test 1 shows where sound goes).")
    return heard


# ------------------------------------------------------------------ 5
def local_model():
    import brain_trial
    import winston_brain
    if not _up():
        say("  PROBLEM: the local model isn't answering.")
        return False
    brain = winston_brain.Brain(brain_trial.TOOLS, winston_brain.Local())
    began = time.time()
    brain.plan("what's on today")
    say(f"  First answer after {time.time() - began:.1f} s (it reads its instructions then).")
    right, times = 0, []
    cases = brain_trial.HELD_OUT[::4]
    for said, wanted, _ in cases:
        began = time.time()
        plan = brain.plan(said)
        times.append(time.time() - began)
        if "no usable answer" in plan.get("why", ""):          # would otherwise pass for a choice to ask Claude
            plan = {"tool": "nothing"}
        got = plan.get("tool") or plan.get("do") or "ask"
        got = {"hand_to_claude": "claude"}.get(got, got)
        right += got == wanted
        say(f"  {'ok ' if got == wanted else 'NO '} {times[-1]:4.1f} s  \"{said}\" -> {got}")
    say(f"  Local model: {right} of {len(cases)} right, usually {sorted(times)[len(times) // 2]:.1f} s.")
    return right >= len(cases) * .8


def _up() -> bool:
    try:
        with urllib.request.urlopen("http://127.0.0.1:8791/health", timeout=5) as reply:
            return reply.status == 200
    except OSError:
        return False


# ------------------------------------------------------------------ 6
def mind():
    """Claude and the web search, asked the way a voice asks. The running service holds the key. He may say the answers out loud."""
    import winston_talk
    line, good = winston_talk.Mind(), True
    for question, seconds in (("In one sentence, what does a heat pump do?", 60), ("Look up what the South African repo rate is now.", 150)):
        line.news()
        began = time.time()
        if not line.say(question, False):
            say("  PROBLEM: he didn't take the question.")
            return False
        answers = []
        while time.time() - began < seconds:
            time.sleep(.4)
            found = line.news()
            for item in found["items"]:
                answers.append(item)
                say(f"  {time.time() - began:5.1f} s  {question}\n           -> {item[:500]}")
            if answers and not found["thinking"]:
                if len(answers) > 1 or time.time() - began > 12 or "look" not in question.lower():
                    break
        if not answers:
            say(f"  PROBLEM: no answer to \"{question}\" within {seconds} s.")
            good = False
    say("  Read the answers: this checks that they came, not that they are right.")
    return good


# ------------------------------------------------------------------ 9 and 0
def hardware(part):
    """The touch pad or the camera, with hardware_check.py. Its spoken steps are read here, and its photo isn't kept."""
    import hardware_check as h
    h.results.clear()
    h.show = lambda text: say("  " + text)
    h.send = lambda name, data: None

    def step(text, wait=True):
        say("  >> " + text)
        if wait:
            time.sleep(1.2 + len(text) * .075)
    h.say = step
    h.touch(None) if part == "touch" else h.camera()
    return bool(h.results) and not [name for name, ok, _ in h.results if ok is False]


# ------------------------------------------------------------------ b: nothing to do or watch
def about_him():
    """What can be seen without anybody: which version runs, room on the card, services that failed, and complaints since it started."""
    good = True
    for what, file, mark in (("online listening", "/opt/winston/talk/current/winston_talk.py", "_listen_check"), ("the words he mishears", "/opt/winston/whatsapp/current/winston_whatsapp.py", "mishears")):
        try:
            there = mark in Path(file).read_text(encoding="utf-8")
        except OSError:
            there = False
        good = good and there
        say(f"  newest version, {what}: {'yes' if there else 'NO, run Let Winston talk'}")
    say("  room on the card:", next((p[3] + " free of " + p[1] for line in shell("df", "-h", "/").splitlines()[1:] if len(p := line.split()) > 4), "unknown"), "| up", shell("uptime", "-p").removeprefix("up ") or "unknown")
    failed = [line.split()[0] for line in shell("systemctl", "--failed", "--no-legend", "--plain").splitlines() if line.strip()]
    say("  services that failed:", ", ".join(failed) or "none")
    trouble = [line[:200] for name in SERVICES for line in shell("journalctl", "-b", "-u", name, "-p", "warning", "-o", "cat", "-n", "4").splitlines() if line.strip() and "No entries" not in line]
    for line in trouble:
        say("    complaint:", line)
    return good and not failed


def way_in():
    """Whether WhatsApp's messages can reach him: the gateway here, and the same page from outside."""
    good = True
    addresses = [("on the Pi", "http://127.0.0.1:8787/healthz")]
    try:
        import winston_phone
        outside = winston_phone.address(str(JOBS))
        if outside:
            addresses.append(("from the internet", outside.rstrip("/").removesuffix("/app") + "/healthz"))
    except Exception:
        say("  I can't see his public address from this account.")
    for where, address in addresses:
        try:
            with urllib.request.urlopen(address, timeout=15) as reply:
                fine = reply.read() == b"ok"
        except OSError as error:
            fine = False
            say(f"  {where}: {type(error).__name__}")
        good = good and fine
        say(f"  WhatsApp gateway {where}: {'answers' if fine else 'NOT ANSWERING'}")
    return good


def background():
    """Everything that needs nobody, one after the other. He may say an answer or two out loud."""
    say("  Nothing to do for you. It takes about five minutes, and he may speak.")
    results = {}
    for name, test in (("services and speaker", health), ("version and complaints", about_him), ("WhatsApp's way in", way_in), ("Claude and the web", mind), ("local model", local_model), ("services, after all that", health)):
        say(f"\n  -- {name}")
        try:
            results[name] = bool(test())
        except Exception as error:
            results[name] = False
            say(f"  PROBLEM: {type(error).__name__}: {str(error)[:200]}")
    say("\n  " + "; ".join(f"{name}: {'good' if good else 'LOOK AT THIS'}" for name, good in results.items()))
    return all(results.values())


# ------------------------------------------------------------------ x: everything that can be tried in silence, changing nothing
PIPER_ROOT = Path(os.environ.get("WINSTON_PIPER_DIR", "/var/lib/winston/piper"))
PRACTICE_LINE = "Sixty tenants sent their rent to the bank, but six bills are still pending."


def result(tool, route, status, detail=""):
    """One line Nathan's laptop gathers into the overnight report: PASS, NOT READY, FAIL or SKIPPED."""
    say(f"RESULT|{tool}|{route}|{status}|{str(detail)[:240]}")


def piper_sound(line=PRACTICE_LINE, root=None, run=subprocess.run):
    """Piper says the line into memory, never a speaker: (samples as bytes, sample rate), or raises."""
    root = Path(root or PIPER_ROOT)
    rate = int(((read(root / "voice.onnx.json") or {}).get("audio") or {}).get("sample_rate", 0))
    made = run([str(root / ".venv" / "bin" / "python"), "-m", "piper", "--model", str(root / "voice.onnx"), "--output-raw"],
               input=line.encode(), capture_output=True, timeout=90)
    if made.returncode or not made.stdout or not rate:
        raise RuntimeError((made.stderr or b"no sound came out").decode("utf-8", "replace")[-160:])
    return made.stdout, rate


class Heat:
    """The tests themselves must not overheat him: on 29 December Piper, Whisper and Qwen one after the other did. The heat is read
    first, a heavy test waits until he has cooled down, and above 75 C the rest is left out."""
    COOL, HOT = 62.0, 75.0

    def __init__(self, reader=None, sleep=time.sleep, wait=150):
        self.reader, self.sleep, self.wait = reader or (lambda: shell("vcgencmd", "measure_temp")), sleep, wait
        self.highest, self.over = 0.0, threading.Event()

    def now(self):
        found = re.search(r"([\d.]+)", self.reader() or "")
        value = float(found[1]) if found else None
        self.highest = max(self.highest, value or 0.0)
        return value

    def watch(self):
        """Also while a test runs, for the highest figure."""
        def run():
            while not self.over.wait(2):
                self.now()
        threading.Thread(target=run, daemon=True).start()
        return self

    def may(self, tool, route) -> bool:
        """Before a heavy test. False, and said so, when he stays too warm."""
        waited, value = 0, self.now()
        while value is not None and value > self.COOL and waited < self.wait:
            self.sleep(5)
            waited += 5
            value = self.now()
        if value is not None and value > self.HOT:
            result(tool, route, "SKIPPED", f"{value:.0f} C after waiting {waited} s: too warm to test this now")
            return False
        return True


def exercise(warm=None):
    """Every part that can be tried with nobody there and no sound, changing nothing. Asking him a question is left out on
    purpose: he would answer out loud and act on it."""
    good = True
    for name in SERVICES:
        now = shell("systemctl", "is-active", name) or "unknown"
        result("service " + name, "desk unit", "PASS" if now == "active" else "FAIL", now)
        good = good and now == "active"
    fine, wrong = yes_can_land()
    result("a yes from his PC can start work", "all routes", "PASS" if fine else "FAIL", wrong or "both accounts can write in the job folders")
    good = good and fine
    warm = warm or Heat().watch()
    before = warm.now()
    result("heat before the tests", "desk unit", "PASS" if before is not None and before < 65 else "NOT READY", f"{before} C" if before is not None else "unknown")
    state = read(JOBS / "talk" / "state.json") or {}
    age = time.time() - state.get("at", 0)
    result("desk microphones", "tap and voice", "PASS" if state and age < 90 and state.get("state") != "off" and not state.get("mic") else "FAIL",
           f"{state.get('state', 'no state')}, told {age:.0f} s ago" + (f", {state['mic']}" if state.get("mic") else ""))
    trouble = str(state.get("voice") or "")
    result("his own voice (ElevenLabs)", "voice", "NOT READY" if trouble else "PASS", trouble or "no trouble reported; not spoken, it is night")
    try:
        fine = way_in()
        result("WhatsApp's way in", "WhatsApp", "PASS" if fine else "FAIL", "the gateway answers here and from outside" if fine else "see the lines above")
    except Exception as error:
        result("WhatsApp's way in", "WhatsApp", "FAIL", type(error).__name__)
    ready, why = camera_ready([os.environ["WINSTON_FACE_ROOT"]] if os.environ.get("WINSTON_FACE_ROOT") else FACE_ROOTS)
    result("camera for Welcome and taps", "face", "PASS" if ready else "NOT READY", why or "program, models, OpenCV and a camera are here")
    if ready:
        try:
            import hardware_check as h
            seen = hardware("camera")
            bad = [name for name, fine, _ in h.results if fine is False]
            if seen:
                result("camera opens", "face", "PASS", "opened and closed, no picture kept")
            elif bad == ["picture"] and any(name == "picture" and "dark" in str(text) for name, _, text in h.results):     # at night the room is dark; the camera itself answered
                result("camera opens", "face", "PASS", "it opened and gave pictures; they are dark, as the room is at night. No picture kept")
            else:
                result("camera opens", "face", "FAIL", "not right: " + ", ".join(bad or ["no answer"]))
        except Exception as error:
            result("camera opens", "face", "FAIL", f"{type(error).__name__}: {error}")
    out = shell("wpctl", "status")
    sinks = [line.strip(" │├└─") for line in out[out.find("Sinks:"):out.find("Sources:")].splitlines()[1:] if line.strip(" │├└─")] if "Sinks:" in out else []
    chosen = next((line for line in sinks if line.startswith("*")), "")
    if not sinks:
        result("speaker", "voice", "FAIL", "no sound output at all")
    elif "built-in" in chosen.lower() or len(sinks) == 1 and "built-in" in sinks[0].lower():
        result("speaker", "voice", "NOT READY", "his speaker is not connected (off, asleep or out of reach): sound would go to the Pi's own socket, where nobody hears it")
    else:
        result("speaker", "voice", "PASS", "sound goes to " + re.sub(r"\s*\[vol.*$", "", chosen.lstrip("* ").strip()))
    sound = None
    try:
        if not (PIPER_ROOT / "voice.onnx").is_file():
            result("Piper, the stand-in voice", "voice", "NOT READY", "her voice file is not on this desk unit (the update installs it)")
        elif warm.may("Piper, the stand-in voice", "voice"):
            began = time.time()
            sound = piper_sound()
            result("Piper, the stand-in voice", "voice", "PASS", f"{len(sound[0]) / 2 / sound[1]:.1f} s of speech made in {time.time() - began:.1f} s, not played")
    except PermissionError:
        result("Piper, the stand-in voice", "voice", "SKIPPED", "this account may not read her folder")
    except Exception as error:
        result("Piper, the stand-in voice", "voice", "FAIL", f"{type(error).__name__}: {error}")
    if sound and not warm.may("speech to words (Whisper)", "voice"):
        pass
    elif sound:
        try:
            import numpy as np
            import winston_ears
            samples = np.frombuffer(sound[0], dtype="<i2").astype("float32") / 32768
            wanted = int(len(samples) * 16000 / sound[1])
            samples = np.interp(np.linspace(0, len(samples) - 1, wanted), np.arange(len(samples)), samples).astype("float32")
            began = time.time()
            heard = winston_ears.Ears().words(samples)
            marks = score(PRACTICE_LINE, heard["text"])
            result("speech to words (Whisper)", "voice", "PASS" if marks >= 70 else "FAIL", f"{marks}% of Piper's practice sentence right in {time.time() - began:.1f} s")
        except Exception as error:
            result("speech to words (Whisper)", "voice", "FAIL", f"{type(error).__name__}: {error}")
    else:
        result("speech to words (Whisper)", "voice", "SKIPPED", "needs Piper's practice sentence")
    try:
        if warm.may("local model (Qwen)", "all routes"):
            fine = local_model()
            result("local model (Qwen)", "all routes", "PASS" if fine else "FAIL", "see the lines above")
    except Exception as error:
        result("local model (Qwen)", "all routes", "FAIL", f"{type(error).__name__}: {error}")
    try:
        fine = about_him()
        result("newest version and no failed services", "desk unit", "PASS" if fine else "FAIL", "see the lines above")
    except Exception as error:
        result("newest version and no failed services", "desk unit", "FAIL", type(error).__name__)
    rehearsal()
    warm.now()
    warm.over.set()
    result("highest heat during the tests", "desk unit", "PASS" if warm.highest <= warm.HOT else "NOT READY",
           (f"{warm.highest:.0f} C" if warm.highest else "unknown") + "; " + warnings(shell("vcgencmd", "get_throttled")))
    return good


# Practice words and the tool he should reach for. He decides and does nothing: see "rehearse" in winston_whatsapp.py.
PRACTICE = (("Look at my screen and tell me what this error means.", ("look_at_screen",), "looking at his screen"),
            ("Read me the latest email from Antonio.", ("read_email",), "reading his email"),
            ("Read my fuzio mail from today.", ("read_email",), "reading the fuzio mailbox"),
            ("What is in my calendar tomorrow morning?", ("read_calendar",), "reading his calendar"),
            ("Look up what the repo rate is at the moment.", ("look_up_online",), "looking something up"),
            ("Draft an email to Zerilda saying the geyser at unit twelve is fixed.", ("write_email",), "drafting an email"),
            ("Find the garden service contract for Genesis.", ("search_files",), "finding a file"),
            ("Print the levy statement for unit four.", ("print_document", "search_files"), "printing"),
            ("Sign the lease renewal that is in my Documents folder.", ("sign_document",), "signing a PDF"),
            ("Is my Wi-Fi all right? The PC feels slow.", ("check_pc",), "checking his PC"),
            ("Just let Nate know that the printer keeps jamming.", ("get_help",), "a note to Nate"),
            ("Please speak a little slower from now on.", ("change_preference",), "changing how he behaves"))


def rehearsal(ask=None):
    """What he would do with each practice request, asked of the running service, which holds Claude's key. Nothing is done."""
    if ask is None:
        import winston_talk
        ask = winston_talk.Mind()._ask
    for spoken, route in ((True, "voice"), (False, "typed and WhatsApp")):
        for words, wanted, what in PRACTICE if spoken else PRACTICE[::3]:
            try:
                answer = ask({"op": "rehearse", "text": words, "spoken": spoken})
            except (OSError, ValueError, KeyError) as error:
                result("what he does with a request", route, "SKIPPED", f"I couldn't ask the service ({type(error).__name__})")
                return
            if not answer.get("ok"):
                if answer.get("error") in ("ValueError", "KeyError"):
                    result("what he does with a request", "voice, typed, WhatsApp", "SKIPPED", "this desk unit is from before the silent rehearsal (it comes with build four)")
                    return
                result(what, route, "FAIL", f"no decision: {answer.get('error')}")
                continue
            result(what, route, "PASS" if answer.get("tool") in wanted else "FAIL",
                   f"he would use {answer.get('tool')}" + ("" if answer.get("tool") in wanted else f", not {' or '.join(wanted)}"))



# ------------------------------------------------------------------ 7
def live(seconds=1800):
    """Follows him while Nathan uses him: what the services report, what he is doing, and what he answers at the desk."""
    say("  Use him as usual. Everything he does shows here. Press Enter to stop (it stops by itself after half an hour).")
    over = threading.Event()
    threading.Thread(target=lambda: (sys.stdin.readline(), over.set()), daemon=True).start()
    follow = subprocess.Popen(["journalctl", "-f", "-n", "0", "-o", "short", *(x for s in SERVICES for x in ("-u", s))], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    threading.Thread(target=lambda: [say("  log ", line.rstrip()[:300]) for line in follow.stdout], daemon=True).start()
    line = None
    try:
        import winston_talk
        line = winston_talk.Mind()
        line.news()
    except (OSError, ValueError, KeyError, ImportError):
        say("  (His answers can't be followed: the WhatsApp service isn't answering.)")
        line = None
    end, last, hot = time.time() + seconds, None, 0
    try:
        while not over.wait(.4) and time.time() < end:
            state = read(JOBS / "talk" / "state.json")
            now = tuple(json.dumps(state.get(k)) for k in ("state", "voice", "mic", "heard", "telling"))
            if now != last:
                last, heard = now, state.get("heard") or {}
                say(f"  {time.strftime('%H:%M:%S')} {state.get('state', 'not running')}" + (f" | last heard {time.time() - heard['at']:.0f} s ago, {'his name' if heard.get('name') else 'not his name'}{'' if heard.get('clear') else ', unclear'}" if heard.get("at") else "")
                    + (f" | voice: {state['voice']}" if state.get("voice") else "") + (f" | microphone: {state['mic']}" if state.get("mic") else ""))
            if line:
                try:
                    for item in line.news()["items"]:
                        say(f"  {time.strftime('%H:%M:%S')} Winston: {item[:500]}")
                except (OSError, ValueError, KeyError):
                    pass
            if time.time() - hot > 60:
                hot = time.time()
                say(f"  {time.strftime('%H:%M:%S')} {shell('vcgencmd', 'measure_temp')}, load {os.getloadavg()[0]:.1f}")
    finally:
        follow.terminate()
        if not over.is_set():
            say("  Half an hour is up. Press Enter once to go on.")
            over.wait()
    return True


TESTS = {"1": ("Is everything running, and is there a speaker", health), "2": ("The two microphones, and which is left", microphones),
         "3": ("Speech to words (Whisper)", ears), "4": ("His voice (ElevenLabs)", voice), "5": ("The local model (Qwen)", local_model),
         "6": ("Claude and the web search", mind), "7": ("Watch him live while you use him", live),
         "8": ("Whisper against ElevenLabs, on the same sentences", compare),
         "9": ("The touch pad", lambda: hardware("touch")), "0": ("The webcam", lambda: hardware("camera")),
         "v": ("Make the six voices he chooses from (ElevenLabs)", make_voices),
         "b": ("Everything that needs nobody, in the background", background),
         "x": ("Everything that can be tried in silence, changing nothing", exercise)}


def run(which) -> bool:
    what, test = TESTS[which]
    say(f"\n== {which}. {what}  [{time.strftime('%H:%M:%S')}]")
    try:
        good = test()
    except Exception as error:               # one broken part must not hide the others
        good = False
        say(f"  PROBLEM: {type(error).__name__}: {str(error)[:300]}")
    say(f"== {which}. {'PASSED' if good else 'NOT RIGHT YET'}")
    return good


def main():
    sys.path[:0] = [str(HERE), "/opt/winston/talk/current", "/opt/winston/whatsapp/current"]
    sys.path.append(str(Path(os.environ.get("WINSTON_EARS_ROOT", "/opt/winston/ears")) / "packages"))
    while True:
        say("\nWhat shall I test?")
        for key, (what, _) in TESTS.items():
            say(f"  {key}  {what}")
        choice = ask("Type a number, a for 1 to 6 in a row, or q to stop. Then Enter.").lower()
        if choice in ("q", "quit", ""):
            return 0
        if choice == "a":
            results = {key: run(key) for key in "123456"}
            say("\n== ALL: " + ", ".join(f"{key} {'passed' if good else 'NOT RIGHT YET'}" for key, good in results.items()))
        elif choice in TESTS:
            run(choice)


if __name__ == "__main__":
    raise SystemExit(main())
