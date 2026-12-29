"""Talking with Winston at the desk: the Pi's microphones, words, the same mind as WhatsApp, and his voice.

    waiting    he hears "Winston", and nothing else goes any further
    open       after his name, or a tap: he can go on talking without the name until it has been quiet for a while
    closed     the microphones are off: he was told to be quiet, a tap closed them, or his voice is being learned

What is said is turned into words here (winston_ears.py). Sound is never kept, and never sent unless online listening was chosen;
then only a line meant for Winston goes to ElevenLabs. Without his name in it, a line is dropped
before anything else sees it. The words go to the WhatsApp gateway over a socket on this Pi, so every channel has one mind, one
memory and one set of rules. Answers are spoken by ElevenLabs: only the text of the answer goes there. Every line he says also
appears on the PC, so with the voice unavailable he is still understood.

How he puts things is in packs/, one file for each manner chosen in Welcome.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import queue
import random
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
JOBS = Path(os.environ.get("WINSTON_JOBS", "/var/lib/winston/jobs"))
OWN = Path(os.environ.get("WINSTON_TALK_DIR", "/var/lib/winston/talk"))
DESK = os.environ.get("WINSTON_DESK_SOCKET", "/var/lib/winston/whatsapp/desk.sock")
MIC_WANTED = Path(os.environ.get("WINSTON_MIC_WANTED", str(JOBS / "mic-wanted")))
VOICE_PROFILE = Path(os.environ.get("WINSTON_VOICE_PROFILE", "/var/lib/winston/voiceid"))
OPEN_SECONDS = 25           # after an answer he can go on without saying the name again
ANSWER_KEPT = 300           # an answer this long after he asked still counts as part of the conversation
ANSWER_SECONDS = 75         # the gateway tries Claude, then the model on the Pi
FILLER_SECONDS = 3.0        # silence longer than this gets a "one moment"
NAME = re.compile(r"\b(?:hey |hello |hi |okay |ok |excuse me,? )?(?:winston|winstan|winsten|winstone)\b[\s,.!?:]*", re.I)
ENOUGH = re.compile(r"\W*(?:that'?s? (?:is )?(?:all|enough)|that will be all|that'?ll be all|nothing(?: else)?|never ?mind|no,? thank(?:s| you)|thank(?:s| you)(?: very much)?|good ?(?:bye|night)|bye)\W*(?:winston)?\W*", re.I)
# The one question an update may ask, and what counts as its answer. The words are here, so nothing that reaches the Pi can change them.
UPDATE_ASK = "Nate has an update for me. It takes about two minutes. Shall I install it now?"
UPDATE_SECONDS = 30
_YES = r"(?:yes|yeah|yep|ja|sure|ok(?:ay)?|please|go ahead|do it|install (?:it|that|the update)|you (?:can|may)|now|thanks?|thank you|winston)"
UPDATE_YES = re.compile(rf"\W*(?=.*\b(?:yes|yeah|yep|ja|sure|ok(?:ay)?|go ahead|do it|install|you (?:can|may))\b){_YES}(?:\W+{_YES})*\W*", re.I)
UPDATE_TONIGHT = re.compile(r"\W*(?:(?:no|yes|ok(?:ay)?|do it|install it|rather|please|maybe)\W+)*(?:tonight|this evening)(?:\W+(?:please|rather|winston|instead))*\W*", re.I)
UPDATE_NO = re.compile(r"\W*(?:no|nope|nee|not (?:now|yet|today)|later|another time|don'?t|leave it)\b.{0,40}", re.I)
HUSH = re.compile(r"\W*(?:stop(?: talking| it)?|quiet|be quiet|hush|shush|shh+|shut up)\W*(?:winston)?\W*", re.I)
MIC_OFF = re.compile(r"\W*(?:(?:turn |switch )?(?:the |your )?(?:mic|microphone) off|(?:turn|switch) off (?:the |your )?(?:mic|microphone)|stop listening)\W*(?:winston)?\W*", re.I)


# ------------------------------------------------------------------ small things
def read(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write(path, data):
    path = Path(path)
    part = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.new")
    part.write_text(json.dumps(data), encoding="utf-8")
    os.chmod(part, 0o660)
    for attempt in range(20):
        try:
            return os.replace(part, path)
        except PermissionError:          # Windows test hosts only: the file is briefly open by a reader. Never on the Pi.
            if attempt == 19:
                raise
            time.sleep(0.05)


def log(*what):
    """What happened, never what was said."""
    print(*what, flush=True)


# ------------------------------------------------------------------ packs
class Pack:
    """How one manner puts things. A pack may be changed or added without touching the program: /etc/winston/packs wins."""

    def __init__(self, manner="butler", places=(Path("/etc/winston/packs"), HERE / "packs"), pick=random.choice, clock=time.time):
        data = {}
        for place in reversed([*places]):
            for name in ("butler", manner if re.fullmatch(r"[\w-]{1,40}", manner or "") else "butler"):
                found = read(place / f"{name}.json")
                if isinstance(found, dict):
                    data = {**data, **found, "lines": {**data.get("lines", {}), **found.get("lines", {})}}
        self.data, self.pick, self.clock, self._last = data, pick, clock, {}

    def line(self, scene, **facts) -> str:
        """One of the ways to say it, not the same one twice running. "" when this manner says nothing here."""
        ways = [w for w in self.data.get("lines", {}).get(scene, []) if isinstance(w, str)]
        fresh = [w for w in ways if w != self._last.get(scene)] or ways
        if not fresh:
            return ""
        chosen = self._last[scene] = self.pick(fresh)
        name = str(facts.pop("name", "") or "")
        said = chosen.replace(", {name}", f", {name}" if name else "").replace("{name}", name)
        for key, value in facts.items():
            said = said.replace("{" + key + "}", str(value))
        return re.sub(r"\s+", " ", said).strip()


class Judge:
    """When a dry little throat clear is in order. Rare on purpose, and never near anything serious."""

    SERIOUS = re.compile(r"\b(?:died?|death|funeral|sick|hospital|doctor|cancer|accident|police|lawyer|attorney|court|legal|sue|debt|money|pay|paid|bank|rand|levy|levies|arrears|sorry|sad|worried|help me|urgent|emergency)\b", re.I)
    RUDE = re.compile(r"\b(?:bloody|damn(?:ed)?|bugger|crap|idiots?|useless|stupid|hell|shit|fuck\w*|bastards?)\b", re.I)

    def __init__(self, pack: Pack, clock=time.time, chance=random.random):
        self.pack, self.clock, self.chance = pack, clock, chance
        self.asked, self.last = [], float("-inf")

    def scene(self, said) -> str:
        """The reason to disapprove, or "". Every line is remembered for a while, to notice him asking again."""
        now, words = self.clock(), " ".join(re.findall(r"\w+", said.casefold()))
        self.asked = [(at, was) for at, was in self.asked if now - at < 600]
        again = sum(was == words for _, was in self.asked) >= 1 and len(words) > 8
        self.asked.append((now, words))
        rules = self.pack.data.get("judging") or {}
        hour = dt.datetime.fromtimestamp(now).hour
        why = "rude" if self.RUDE.search(said) else "again" if again else "late" if hour >= 22 or hour < 5 else ""
        if (not why or self.SERIOUS.search(said) or now - self.last < 60 * rules.get("every_minutes", 60) or self.chance() >= rules.get("chance", 0)):
            return ""
        self.last = now
        return "judging_" + why


# ------------------------------------------------------------------ hearing
class Mic:
    """Cuts what the microphones hear into spoken lines. A thread keeps reading, so nothing said is missed while he thinks.
    While he speaks himself, or the microphones are wanted elsewhere, what they hear is thrown away."""

    PAUSE, LEAST, LONGEST, BEFORE = 7, 3, 150, 4            # tenths of a second

    def __init__(self, source=None, loud=None, wanted=MIC_WANTED):
        if source is None:
            import winston_voiceid
            source, loud = lambda: winston_voiceid.pieces(asking=False), winston_voiceid._loud
        self.source, self.loud, self.wanted = source, loud, wanted
        self.lines, self.deaf, self.closed, self.busy = queue.Queue(8), threading.Event(), threading.Event(), False
        self.closed.set()
        self.problem = ""
        self._stop = threading.Event()

    def start(self):
        threading.Thread(target=self._run, name="winston-mic", daemon=True).start()

    def lent(self) -> bool:
        try:
            return time.time() - self.wanted.stat().st_mtime < 6
        except OSError:
            return False

    def _run(self):
        while not self._stop.is_set():
            if self.closed.is_set() or self.lent():
                self._stop.wait(.2)
                continue
            try:
                self._listen()
                self.problem = ""
            except Exception as error:
                if self.problem != type(error).__name__:
                    log("Microphones:", type(error).__name__)
                self.problem = type(error).__name__
                self._stop.wait(3)

    def _listen(self):
        import numpy as np

        source, floor, kept, spoken, silent = self.source(), None, [], 0, 0
        try:
            for at, piece in enumerate(source):
                if self._stop.is_set() or self.closed.is_set() or self.lent():
                    return
                if at < 2:
                    continue
                if self.deaf.is_set():
                    kept, spoken, silent = [], 0, 0
                    continue
                loud = self.loud(piece)
                floor = loud if floor is None else min(loud, floor * 1.01 + 1e-9)
                talking = loud > max(floor * 2.5, 3e-8)
                kept.append(piece)
                if talking:
                    spoken, silent = spoken + 1, 0
                else:
                    silent += 1
                if not spoken:
                    kept = kept[-self.BEFORE:]
                elif silent >= self.PAUSE or len(kept) >= self.LONGEST:
                    if spoken >= self.LEAST:
                        try:
                            self.lines.put_nowait((np.concatenate(kept[:len(kept) - max(silent - 2, 0)]), spoken / 10))
                        except queue.Full:
                            pass
                    kept, spoken, silent = [], 0, 0
        finally:
            source.close() if hasattr(source, "close") else None

    def next(self, seconds):
        try:
            return self.lines.get(timeout=seconds)
        except queue.Empty:
            return None

    def forget(self):
        while not self.lines.empty():
            try:
                self.lines.get_nowait()
            except queue.Empty:
                break


# ------------------------------------------------------------------ speaking
class VoiceProblem(RuntimeError):
    pass


SOUND = re.compile(r"\[(?:clears throat|sighs|chuckles|coughs)\]\s*", re.I)
EXPRESSIVE = ("eleven_v4_turbo", "eleven_v4", "eleven_v3")          # these act out a sound written in brackets; the others would read it aloud
MODELS = ("eleven_v4_turbo", "eleven_flash_v2_5", "eleven_turbo_v2_5")
API = "https://api.elevenlabs.io/v1"
RATE = 22050
LEAD_MS = int(os.environ.get("WINSTON_VOICE_LEAD_MS", "400"))      # a Bluetooth speaker dozes between sentences; this much quiet wakes it before his first word
# Piper stands in when Winston's own voice can't be used: free, on this desk unit, and a different voice on purpose (a British woman),
# so nobody takes her for him. Put in place by the updater: a small Python of her own, and one voice file.
PIPER = Path(os.environ.get("WINSTON_PIPER_DIR", "/var/lib/winston/piper"))
OUT_OF_VOICE = re.compile(r"limit is used up|no credit|out of credit")
HER_HELLO = "Piper here. Winston's voice is resting for today, so I'm standing in."
HER_HELLO_AWAY = "Piper here. Winston's voice can't be reached just now, so I'm standing in."


def speakable(text: str, sounds: bool) -> str:
    """The answer as he would say it: no links, no marks from writing, and no stage directions from outside a pack."""
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*_`#>|]+", "", text).replace("&", " and ")
    text = re.sub(r"(?m)^\s*[-•]\s+", "", text)
    cues = SOUND.findall(text) if sounds else []
    text = re.sub(r"\[[^\]]{0,60}\]", "", text)
    text = re.sub(r"\bR\s?(\d[\d ,]*(?:\.\d+)?)", lambda m: m[1].replace(" ", "").replace(",", "") + " rand", text)
    return (cues[0].strip().lower() + " " if cues else "") + re.sub(r"\s+", " ", text).strip()


class Voice:
    """ElevenLabs. Set phrases are made once and kept, so they cost nothing after the first time."""

    def __init__(self, key, folder=OWN, limit=5000, opener=urllib.request.urlopen, player=None, clock=time.time, lead_ms=LEAD_MS, piper=PIPER, run=subprocess.Popen):
        self.key, self.folder, self.limit, self.open, self.clock = key, Path(folder), limit, opener, clock
        self.lead, self.piper, self.run = b"\0" * (RATE * 2 * max(0, lead_ms) // 1000), Path(piper), run
        self.player = player or self._player
        self.playing, self._lock, self._known = None, threading.Lock(), None
        self.cut = threading.Event()

    # ---- the account
    def _json(self, path):
        with self.open(urllib.request.Request(f"{API}/{path}", headers={"xi-api-key": self.key, "Accept": "application/json"}), timeout=15) as reply:
            return json.load(reply)

    def known(self) -> dict:
        """The model to use and the British voices this account can speak with. Looked up once a day; asking is free."""
        if self._known and self.clock() - self._known["at"] < 86400:
            return self._known
        try:
            listed = {m.get("model_id") for m in self._json("models") if isinstance(m, dict)}
            import winston_voicemaker
            import winston_voices
            account = self._json("voices")
            catalog = winston_voices.assign(account)["voices"]
            own = winston_voicemaker.made(account)                # the voices made for him: these are the ones Welcome offers
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            saved = read(self.folder / "voices.json")
            if saved:
                self._known = {**saved, "at": self.clock() - 86400 + 600}
                return self._known
            if getattr(error, "code", 0) in (400, 401):          # ElevenLabs says 400 to a key it no longer knows
                raise VoiceProblem("ElevenLabs doesn't accept the voice key") from None
            raise VoiceProblem(f"the voice account can't be read ({getattr(error, 'code', type(error).__name__)})") from None
        if not catalog and not own:
            raise VoiceProblem("the voice account has no English voices in it")
        self._known = {"at": self.clock(), "model": next((m for m in MODELS if m in listed), MODELS[1]),
                       "voices": {**{v["slot"]: v["id"] for v in catalog}, **own}, "made": own}
        write(self.folder / "voices.json", self._known)
        return self._known

    def forget(self):
        """A voice was made or kept: look at the account again next time."""
        self._known = None

    def made(self) -> dict:
        """The voices made for him, {name: ID}. Empty when the account can't be read."""
        try:
            return dict(self.known().get("made") or {})
        except VoiceProblem:
            return {}

    @property
    def maker(self):
        import winston_voicemaker
        return winston_voicemaker.Maker(self.key, self.folder, opener=self.open, clock=self.clock)

    def play_clip(self, clip) -> bool:
        """A sample of a voice that isn't kept yet, from its file."""
        self.cut.clear()
        try:
            sound = subprocess.run(["ffmpeg", "-v", "error", "-i", str(clip), "-f", "s16le", "-ac", "1", "-ar", str(RATE), "pipe:1"],
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=30).stdout
        except (OSError, subprocess.SubprocessError):
            raise VoiceProblem("the sample can't be played") from None
        return self._play(sound[at:at + 8192] for at in range(0, len(sound), 8192))

    def choose(self, wanted, usual) -> str:
        """His own choice, by name or ID; else the one that suits the manner; else the first."""
        voices = self.known()["voices"]
        return (wanted if wanted in voices.values() else voices.get(wanted) or voices.get(usual) or next(iter(voices.values())))

    # ---- the limit
    def used(self) -> int:
        spent = read(self.folder / "spent.json") or {}
        return int(spent.get("characters", 0)) if spent.get("day") == dt.date.fromtimestamp(self.clock()).isoformat() else 0

    def _spend(self, count):
        with self._lock:
            used = self.used()
            if used + count > self.limit:
                raise VoiceProblem("today's speaking limit is used up")
            write(self.folder / "spent.json", {"day": dt.date.fromtimestamp(self.clock()).isoformat(), "characters": used + count})

    # ---- saying it
    def _player(self):
        return subprocess.Popen(["pw-play", "--raw", "--format", "s16", "--rate", str(RATE), "--channels", "1", "-"],
                                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def say(self, text, voice="", usual="", settings=None, keep=False) -> bool:
        """Speaks until it is done or cut short. True when he said all of it. Raises VoiceProblem before a sound is made."""
        self.cut.clear()
        known = self.known()
        text = speakable(text, known["model"] in EXPRESSIVE)[:900]
        if not text:
            return True
        chosen = self.choose(voice, usual)
        mark = hashlib.sha256(json.dumps([chosen, known["model"], text, settings], sort_keys=True).encode()).hexdigest()[:32]
        kept = self.folder / "phrases" / f"{mark}.pcm"
        if kept.is_file():
            with open(kept, "rb") as sound:
                return self._play(iter(lambda: sound.read(8192), b""))
        self._spend(len(text))
        body = {"text": text, "model_id": known["model"], "language_code": "en", **({"voice_settings": settings} if settings else {})}
        request = urllib.request.Request(f"{API}/text-to-speech/{chosen}/stream?output_format=pcm_{RATE}", data=json.dumps(body).encode(),
                                         headers={"xi-api-key": self.key, "Content-Type": "application/json"})
        try:
            reply = self.open(request, timeout=20)
        except urllib.error.HTTPError as error:
            raise VoiceProblem({401: "the voice key isn't accepted", 402: "the voice account has no credit left", 429: "the voice account is busy or out of credit"}
                               .get(error.code, f"the voice service refused ({error.code})")) from None
        except (OSError, ValueError) as error:
            raise VoiceProblem(f"the voice service can't be reached ({type(error).__name__})") from None
        heard = []

        def pieces():
            with reply:
                while piece := reply.read(4096):
                    heard.append(piece)
                    yield piece
        done = self._play(pieces())
        if done and keep:
            kept.parent.mkdir(exist_ok=True)
            part = kept.with_suffix(".part")
            part.write_bytes(b"".join(heard))
            part.replace(kept)
        return done

    def _play(self, pieces) -> bool:
        if self.cut.is_set():
            return False
        try:
            player = self.playing = self.player()
        except OSError:
            raise VoiceProblem("the speaker can't be used") from None
        try:
            if self.lead:
                player.stdin.write(self.lead)
            for piece in pieces:
                if self.cut.is_set():
                    return False
                player.stdin.write(piece)
            player.stdin.close()
            while player.poll() is None:
                if self.cut.is_set():
                    return False
                time.sleep(.03)
            if player.returncode:
                raise VoiceProblem("the speaker isn't answering")
            return True
        except OSError:
            if self.cut.is_set():
                return False
            raise VoiceProblem("the sound was cut off") from None
        finally:
            if player.poll() is None:
                player.kill()
            player.wait()
            self.playing = None

    # ---- Piper, who stands in
    def stand_in_ready(self) -> bool:
        try:
            made_for = int(((read(self.piper / "voice.onnx.json") or {}).get("audio") or {}).get("sample_rate", 0))
        except (TypeError, ValueError):
            return False
        return made_for == RATE and (self.piper / "voice.onnx").is_file() and (self.piper / ".venv" / "bin" / "python").is_file()

    def say_stand_in(self, text) -> bool:
        """The same words in Piper's voice. True when she said all of it. Costs nothing and needs no internet."""
        self.cut.clear()
        text = speakable(text, False)[:900]
        if not text:
            return True
        try:
            maker = self.run([str(self.piper / ".venv" / "bin" / "python"), "-m", "piper", "--model", str(self.piper / "voice.onnx"), "--output-raw"],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            maker.stdin.write(text.encode() + b"\n")
            maker.stdin.close()
        except OSError:
            raise VoiceProblem("the stand-in voice can't be started") from None
        try:
            return self._play(iter(lambda: maker.stdout.read(4096), b""))
        finally:
            if maker.poll() is None:
                maker.kill()
            maker.wait()

    def stop(self):
        self.cut.set()
        player = self.playing
        if player is not None and player.poll() is None:
            player.kill()


# ------------------------------------------------------------------ the mind, shared with WhatsApp
class Mind:
    def __init__(self, path=DESK):
        self.path, self.after = path, None

    def _ask(self, request):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as line:
            line.settimeout(5)
            line.connect(self.path)
            line.sendall((json.dumps(request) + "\n").encode())
            with line.makefile("rb") as reply:
                return json.loads(reply.readline(200_000))

    def say(self, text, him) -> bool:
        return self._ask({"op": "say", "text": text, "him": him, "mishears": self.mishears()}).get("ok") is True

    @staticmethod
    def mishears(folder=VOICE_PROFILE) -> list:
        """The words Winston got wrong when he read the lines in Welcome: [[what he said, what was heard], ...]."""
        found = (read(Path(folder) / "hearing.json") or {}).get("pairs")
        return found[:20] if isinstance(found, list) else []

    def news(self) -> dict:
        """What he has to say since last time: {"items": [...], "thinking"}. What was there before this program started is old."""
        found = self._ask({"op": "news", "after": -1 if self.after is None else self.after})
        self.after = found["last"]
        return found


# ------------------------------------------------------------------ the conversation
class Talk:
    def __init__(self, mic, ears, mind, voice, verify=None, jobs=JOBS, packs=Pack, clock=time.time, say_on_pc=None, online=None):
        self.online, self.seen_check = online, None          # a second opinion on what was said, for the test and when it is chosen
        self.seen_voices, self._voices_work, self._voices_told = None, None, 0.0
        self.mic, self.ears, self.mind, self.voice, self.verify, self.jobs, self.clock = mic, ears, mind, voice, verify, Path(jobs), clock
        self.packs, self.pack, self.judge = packs, None, None
        self.open_until, self.asked_at, self.manner, self.unsure = 0.0, 0.0, None, 0
        self.wanted, self.seen_ask = True, (read(self.jobs / "talk" / "ask.json") or {}).get("id")
        self.on_pc = say_on_pc or self._on_pc
        self.trouble = ""
        self._cuts = set()
        # While Winston is hearing, thinking or speaking, a second small thread (pulse) keeps the PC told and acts on a tap.
        self.busy, self._tap_lock = False, threading.RLock()
        self.cut_at = float("-inf")                # when a tap last ended an explanation
        self.test_until = 0.0                      # "Listen to me now" in Settings: ten seconds of hearing, answering nothing
        self.seen_typed = (read(self.jobs / "talk" / "typed.json") or {}).get("id")
        self.seen_update, self.update_ask, self.update_until = (read(self.jobs / "talk" / "update.json") or {}).get("id"), None, 0.0
        self.who = {}                              # when he, and when somebody else, was last heard
        self.telling, self.seen_walk = None, (read(self.jobs / "talk" / "tell.json") or {}).get("walk")

    # ---- what he chose on the PC
    def prefs(self) -> dict:
        found = [p for path in (self.jobs / "preferences").glob("*.json") if isinstance(p := read(path), dict)]
        chosen = max(found, key=lambda p: p.get("at", 0), default={})
        if self.pack is None or chosen.get("manner") != self.manner:
            self.manner = chosen.get("manner")
            self.pack = self.packs(self.manner or "butler")
            self.judge = Judge(self.pack, self.clock)
        return chosen

    def _on_pc(self, text, done=False, first=True):
        """The same words on his screen. The PC decides whether to show them as speech or, when he is to be quiet, as a note."""
        event = f"said-{uuid.uuid4().hex}"
        try:
            write(self.jobs / "events" / f"{event}.json", {"id": event, "kind": "winston_said", "at": self.clock(), "device": None, "state": "pending",
                                                           "acked_by": [], "payload": {"text": text, "done": done, "first": first}})
        except OSError as error:
            log("His PC can't be told:", type(error).__name__)

    def state(self, name):
        """For the PC: whether the microphones are on, why the voice is silent if it is, and which line of an explanation he is on."""
        try:
            write(self.jobs / "talk" / "state.json", {"state": name, "at": self.clock(), "voice": self.trouble, "mic": self.mic.problem,
                                                          "heard": getattr(self, "last", None), "telling": self.telling, "who": self.who})
        except OSError:
            pass

    # ---- speaking
    def speak(self, text, keep=False, show=True, over=None, anyway=False) -> bool:
        """`anyway` when he asked for this himself and only the evening is quiet. `show=False` when the words are on his screen already. `over()` is asked while he talks, and True stops him."""
        prefs = self.prefs()
        shown = SOUND.sub("", text).strip()
        if not shown and not SOUND.search(text):
            return True
        if shown and show:
            self.on_pc(shown)
        if prefs.get("quiet") and not anyway:
            return True
        self.mic.deaf.set()
        watch = threading.Event()
        threading.Thread(target=self._watch_for_a_tap, args=(watch, over), daemon=True).start()
        try:
            said = self.voice.say(text, prefs.get("voice", ""), self.pack.data.get("voice", ""), self.pack.data.get("settings"), keep)
            self.trouble = ""
            return said
        except VoiceProblem as problem:
            if str(problem) != self.trouble:
                log("No voice:", problem)
            self.trouble = str(problem)
            return self._stand_in(text, str(problem))          # his words are on the screen either way
        finally:
            watch.set()
            time.sleep(.25)                      # the end of his own echo
            self.mic.forget()
            self.mic.deaf.clear()
            if shown and show:
                self.on_pc(shown, done=True, first=False)

    def _stand_in(self, text, why) -> bool:
        """Winston's own voice can't be used. Once a day Nate is told when it is the limit, and a note goes on his dad's screen once.
        Then Piper says it instead, and says who she is the first time that day and never again."""
        folder = getattr(self.voice, "folder", None)
        if not isinstance(folder, Path) or re.search(r"speaker|sound was cut|stand-in", why):
            return True                                      # a fault at the speaker silences her too
        day = dt.date.fromtimestamp(self.clock()).isoformat()
        told = read(folder / "standin.json") or {}
        ready = bool(getattr(self.voice, "stand_in_ready", lambda: False)())
        limit = bool(OUT_OF_VOICE.search(why))
        if limit and told.get("alerted") != day:
            told["alerted"] = day
            write(folder / "standin.json", told)
            try:
                passed = self.mind._ask({"op": "limit", "what": "speaking aloud"}).get("ok") is True
            except (OSError, ValueError, AttributeError, KeyError):
                passed = False
            self.on_pc("You've reached today's speaking limit." + (" I've WhatsApped Nate." if passed else "")
                       + (" Piper is standing in for my voice." if ready else " I'll answer on your screen until tomorrow."), done=True)
        if not ready:
            return True
        try:
            if told.get("introduced") != day:
                told["introduced"] = day
                write(folder / "standin.json", told)
                if not self.voice.say_stand_in(HER_HELLO if limit else HER_HELLO_AWAY):
                    return False
            return self.voice.say_stand_in(text)
        except VoiceProblem as problem:
            log("No stand-in voice:", problem)
            return True

    def _interrupts(self):
        return {p.name for p in (self.jobs / "events").glob("touch-*.json")}

    def _watch_for_a_tap(self, finished, over=None):
        """Touching Winston while he speaks stops him."""
        before = self._interrupts()
        while not finished.wait(.12):
            if over and over():
                self.voice.stop()                # again until it takes, in case the line was only just starting
                continue
            if new := self._interrupts() - before:
                before |= new
                if any((read(self.jobs / "events" / name) or {}).get("kind") in ("touch_interrupt", "touch_pressed") for name in new):
                    self.voice.stop()
                    return

    def phrase(self, scene, **facts):
        name = self.prefs().get("name", "")
        if line := self.pack.line(scene, name=name, **facts):
            self.speak(line, keep=not facts)
            return True
        return False

    # ---- one spoken line
    def heard(self, both, seconds):
        words = self.ears(both)
        testing = self.clock() < self.test_until
        if testing and words.get("status") == "nothing":
            return                               # a noise, not a voice: the test goes on
        if not self.wanted and not testing:
            return                               # he tapped the microphones closed while this was being worked out: unheard
        said, awake = words.get("text", "").strip(), self.clock() < self.open_until
        # when he last heard something and whether it was his name, for checking the microphones; never the words
        self.last, self._told = {"at": self.clock(), "name": bool(NAME.search(said)), "clear": words.get("status") not in ("nothing", "unsure")}, None
        if testing:
            self.test_until = 0.0                # one line is enough for the test, and it is not a request
            return
        if words.get("status") == "nothing" or not said:
            return
        called = NAME.search(said)
        if not awake and not called:
            return                               # not for him: gone, unread by anything else
        if self.online and (read(self.jobs / "talk" / "hearing.json") or {}).get("online") is True:
            try:
                better = self.online(both)
                if better["text"]:
                    words, said = better, better["text"]
                    called = NAME.search(said) or called
            except Exception as error:           # no internet, no credit: Whisper's words will do
                log("Online listening:", error if type(error).__name__ == "Unavailable" else type(error).__name__)
        if words.get("status") == "unsure" and not (called and len(said) < 25):
            self.unsure += 1
            if self.unsure == 1:
                self.phrase("say_again")
            self.stay()
            return
        self.unsure = 0
        rest = NAME.sub(" ", said).strip(" ,.!?") if called else said.strip()
        if not rest:
            self.stay()
            self.phrase(self._greeting())
            return
        if self._update_answer(rest, both, seconds):
            return
        if HUSH.fullmatch(rest):
            self.open_until = 0
            self.phrase("hush")
            return
        if MIC_OFF.fullmatch(rest):
            self.open_until, self.wanted = 0, False
            self.phrase("hush")
            return
        if awake and ENOUGH.fullmatch(rest):
            self.open_until = 0
            self.phrase("goodbye")
            return
        self.stay()
        self.asked_at = self.clock()
        him = bool(self.verify and self.verify(both, seconds))
        self.who["him" if him else "other"], self._told = self.clock(), None
        if scene := self.judge.scene(rest):
            self.phrase(scene)
        self.ask(rest, him)
        self.stay()

    def stay(self):
        self.open_until = self.clock() + OPEN_SECONDS

    def _greeting(self):
        """"Good morning" once in each part of the day, otherwise a short "yes?"."""
        now = dt.datetime.fromtimestamp(self.clock())
        part = "morning" if 4 <= now.hour < 12 else "afternoon" if now.hour < 18 else "evening"
        mark = f"{now.date()} {part}"
        if getattr(self, "_greeted", "") == mark:
            return "yes"
        self._greeted = mark
        return "good_" + part

    def ask(self, text, him):
        try:
            self.mind.news()                     # anything older is said first, or was said already
            if not self.mind.say(text, him):
                self.phrase("trouble")
                return
        except (OSError, ValueError, KeyError):
            self.phrase("trouble")
            return
        began, filled = self.clock(), False
        while self.clock() - began < ANSWER_SECONDS:
            time.sleep(.2)
            if not self.wanted:
                return                           # a tap closed the microphones: the answer is on his screen, and he hears no more
            try:
                found = self.mind.news()
            except (OSError, ValueError, KeyError):
                continue
            if found["items"]:
                for item in found["items"]:
                    if not self.speak(item):
                        self.open_until = 0      # he cut Winston off
                        return
                return
            if not filled and self.clock() - began > FILLER_SECONDS:
                filled = True
                self.phrase("one_moment")
        self.phrase("trouble")

    def _listen_check(self):
        """The Pi test sends one line it recorded, to hear what ElevenLabs makes of it. The key never leaves this program, and the sound is gone at once."""
        import numpy as np

        talk = self.jobs / "talk"
        ask = read(talk / "listen.json") or {}
        mark = str(ask.get("id") or "")
        if not re.fullmatch(r"[0-9a-f]{32}", mark) or mark == self.seen_check:
            return
        self.seen_check, file, began = mark, talk / f"listen-{mark}.pcm", self.clock()
        try:
            sound = np.frombuffer(file.read_bytes()[:16000 * 2 * 60], dtype="<i2").astype("float32") / 32768
            if self.clock() - ask.get("at", 0) > 30 or self.online is None:
                raise RuntimeError("too late" if self.online else "online listening isn't installed")
            out = {"text": self.online(sound)["text"]}
        except Exception as error:
            out = {"error": str(error)[:200] or type(error).__name__}
        finally:
            file.unlink(missing_ok=True)
        write(talk / "listened.json", {"id": mark, "seconds": round(self.clock() - began, 2), **out})

    # ---- voices made for him
    EXAMPLE = "Good morning, Craige. Shall we look at your day?"

    def _voices(self):
        """Welcome on the PC, or the Pi test, asks for voices to be made, played or kept, through a file. The key never leaves this program."""
        talk = self.jobs / "talk"
        if self.clock() - self._voices_told > 300:
            self._tell_voices()
        ask = read(talk / "voices-ask.json") or {}
        mark = str(ask.get("id") or "")
        if not re.fullmatch(r"[0-9a-f]{32}", mark) or mark == self.seen_voices:
            return
        self.seen_voices = mark
        if self.clock() - ask.get("at", 0) > 30:
            return
        if ask.get("do") == "stop":
            self.voice.stop()
            return write(talk / "voices-answer.json", {"id": mark, "ok": True})
        if self._voices_work is not None and self._voices_work.is_alive():
            return write(talk / "voices-answer.json", {"id": mark, "ok": False, "error": "I'm still busy with voices. Give me a minute."})
        self._voices_work = threading.Thread(target=self._voices_do, args=(mark, ask), daemon=True)
        self._voices_work.start()

    def _tell_voices(self):
        """For the PC: the voices he can choose from, by name. Only ones made for him."""
        self._voices_told = self.clock()
        made = self.voice.made() if hasattr(self.voice, "made") else {}
        if not isinstance(made, dict):
            made = {}
        path = self.jobs / "talk" / "voices-list.json"
        if not made:
            # The account couldn't be read just now, or has none yet. Look again in a minute, and until then
            # keep the list he already has: one bad moment must not empty the choice of voices on his PC.
            self._voices_told = self.clock() - 240
            if (read(path) or {}).get("voices"):
                return
        write(path, {"at": self.clock(), "voices": [{"id": voice, "name": name} for name, voice in made.items()]})

    def _voices_do(self, mark, ask):
        import winston_voicemaker
        answer, do, out = self.jobs / "talk" / "voices-answer.json", ask.get("do"), {}
        try:
            maker = self.voice.maker
            if do == "six":
                out = maker.six(lambda line: write(answer, {"id": mark, "state": "working", "line": line, "at": self.clock()}))
            elif do == "describe":
                out = maker.describe(ask.get("description"))
            elif do == "choose":
                out = {"voice": maker.choose(ask.get("voice"), str(ask.get("name") or "Your own")[:40])}
            elif do == "play":
                which = str(ask.get("voice") or "")
                self.mic.deaf.set()
                try:
                    if which.startswith("own-"):
                        self.voice.play_clip(maker.sample(which)["clip"])
                    elif which in self.voice.made().values():
                        self.voice.say(self.EXAMPLE, which, keep=True)
                    else:
                        raise winston_voicemaker.Problem("I don't have that voice")
                finally:
                    time.sleep(.25)
                    self.mic.forget()
                    self.mic.deaf.clear()
            elif do != "list":
                raise winston_voicemaker.Problem("unknown request")
            if do in ("six", "choose", "list"):
                self.voice.forget()                  # look at the account again, so the list is today's
            self._tell_voices()
            write(answer, {"id": mark, "ok": True, **out, "voices": read(self.jobs / "talk" / "voices-list.json").get("voices", []), "left": maker.left()})
        except (winston_voicemaker.Problem, VoiceProblem) as problem:
            write(answer, {"id": mark, "ok": False, "error": str(problem)[:240]})
        except Exception as error:
            log("Voices stumbled:", type(error).__name__)
            write(answer, {"id": mark, "ok": False, "error": f"that didn't work ({type(error).__name__})"})
    # ---- explaining what is on his screen (Lookup)
    def _explain(self):
        """Says the lines the PC sent, one by one, and keeps the page told which one. A tap, "stop" on the page or another
        explanation ends it. Without a voice the page is told so, and shows the rest by itself."""
        ask = read(self.jobs / "talk" / "tell.json") or {}
        walk = ask.get("walk")
        if walk in (None, self.seen_walk):
            return
        self.seen_walk = walk
        if self.clock() - ask.get("at", 0) > 15:
            return
        ended = lambda: (read(self.jobs / "talk" / "tell.json") or {}).get("walk") != walk

        def now(line, how):
            self.telling = {"walk": walk, "line": line, "state": how}
            self.state(self._name())
        lines = ask.get("lines") or []
        for n, line in enumerate(lines):
            if ended():
                return now(n, "cut")
            if self.prefs().get("quiet") and not ask.get("anyway"):
                return now(n, "silent")
            now(n, "speaking")
            if not self.speak(line, show=False, over=ended, anyway=ask.get("anyway") is True):
                if not ended():
                    self.cut_at = self.clock()
                return now(n, "cut")
            if self.trouble:
                return now(n, "silent")
        now(len(lines) - 1, "done")
        if self.wanted:
            self.stay()                          # "and what about flats?" needs no name

    # ---- an update Nate published
    def _update_question(self):
        """Ask him, once, when his PC says there is one and he is at his desk. Silence, or anything else he says, installs nothing."""
        ask = read(self.jobs / "talk" / "update.json") or {}
        key = ask.get("id")
        if key in (None, self.seen_update):
            return
        self.seen_update, self.update_ask = key, None
        if not re.fullmatch(r"[0-9a-f]{32}", str(key)) or not 0 <= self.clock() - ask.get("at", 0) <= 15:
            return
        if self.prefs().get("quiet") or not self.wanted or self.resting() or self.clock() < self.open_until:
            return                                           # quiet, or in the middle of a conversation: the card on his screen is enough
        if not self.speak(UPDATE_ASK, show=False) or self.trouble:
            return
        self.update_ask, self.update_until = key, self.clock() + UPDATE_SECONDS
        self.open_until = self.update_until

    def _update_answer(self, rest, both, seconds) -> bool:
        """The very next thing he says, and only that, can be the answer. A yes counts only in his own voice."""
        key, self.update_ask = self.update_ask, None
        if key is None or self.clock() - (seconds or 0) > self.update_until:
            return False
        answer = "tonight" if UPDATE_TONIGHT.fullmatch(rest) else "yes" if UPDATE_YES.fullmatch(rest) else "no" if UPDATE_NO.fullmatch(rest) else ""
        if not answer:
            return False                                     # he said something else: that is an ordinary request, and the card stays
        if answer != "no" and not (self.verify and self.verify(both, seconds)):
            answer = "unsure"
        event = f"update-{uuid.uuid4().hex}"
        try:
            write(self.jobs / "events" / f"{event}.json", {"id": event, "kind": "update_answer", "at": self.clock(), "device": None, "state": "pending",
                                                           "acked_by": [], "payload": {"ask": key, "answer": answer}})
        except OSError as error:
            log("His PC can't be told:", type(error).__name__)
            answer = "unsure"
        self.open_until = 0
        self.speak({"yes": "Thank you. I'm installing it now. I'll be back in about two minutes.", "tonight": "All right. I'll do it this evening.",
                    "no": "All right, not now.", "unsure": "I'm not certain that was you, so please press Install on the card."}[answer])
        return True

    # ---- the PC's taps, and what he told the PC
    def _asked_by_tap(self, busy=False):
        """A tap from the PC. `busy` is when the pulse sees it while Winston is in the middle of something: it then closes
        at once and stops his voice, or opens without a greeting, because he is already speaking or about to."""
        with self._tap_lock:
            ask = read(self.jobs / "talk" / "ask.json") or {}
            if ask.get("id") in (None, self.seen_ask):
                return
            self.seen_ask = ask["id"]
            if self.clock() - ask.get("at", 0) > 15:
                return
            if ask.get("do") == "hear":
                # The listening test in Settings. For ten seconds the microphones hear, whatever they were doing, and nothing
                # said is acted on; the PC is told only that something was heard and whether it was clear, never the words.
                self.test_until = self.clock() + 10
                self.mic.closed.clear()
                self.mic.forget()
                return
            # In the middle of an answer the microphones count as open, whatever the clock says.
            # The tap that ended an explanation reaches the PC too, and comes back as a toggle. It closes the microphones, as when he is cut off.
            if ask.get("do") == "close" or (ask.get("do") == "toggle" and self.clock() - self.cut_at < 5) or (
                    ask.get("do") == "toggle" and self.wanted and (busy or self.clock() < self.open_until)):
                self.open_until, self.wanted = 0, False          # off is off: he hears nothing until the next tap
                if busy:
                    self.mic.closed.set()
                    self.voice.stop()
                return
            self.wanted = True
            self.mic.closed.clear()
            self.stay()
        if not busy:
            self.phrase(self._greeting())
            self.stay()

    def _typed(self):
        """A line he typed in Ask Winston on his PC that the PC has no short command for. It goes to the same conversation
        as a spoken one; only his paired, signed-in PC can leave it here."""
        asked = read(self.jobs / "talk" / "typed.json") or {}
        if asked.get("id") in (None, self.seen_typed):
            return
        self.seen_typed = asked["id"]
        text = str(asked.get("text") or "").strip()
        if not text or len(text) > 600 or self.clock() - asked.get("at", 0) > 30:
            return
        self.busy = True
        try:
            self.ask(text, True)
        finally:
            self.busy = False

    def resting(self) -> bool:
        """Nobody has needed him for the time chosen on the PC (winston_touch.py keeps count): the microphones are closed and nothing
        is listened to or sent anywhere, so the desk unit runs cool. One touch on his case wakes him."""
        return (read(self.jobs / "talk" / "rest.json") or {}).get("resting") is True

    def _used(self):
        """Being spoken with keeps him awake, as a touch does."""
        if self.clock() - getattr(self, "_used_at", 0) > 20:
            self._used_at = self.clock()
            try:
                write(self.jobs / "talk" / "used.json", {"at": self.clock()})
            except OSError:
                pass

    def _name(self) -> str:
        if self.resting():
            return "resting"
        shut = bool(self.prefs().get("quiet")) or not self.wanted
        return "closed" if shut else "lent" if self.mic.lent() else "open" if self.busy or self.clock() < self.open_until else "waiting"

    def _tell(self, every=30):
        """Tell the PC how the microphones stand, when it changes and every half minute. The PC stops trusting anything older than 90 s."""
        told = (self._name(), self.trouble, self.mic.problem)
        if told != getattr(self, "_told", None) or self.clock() - getattr(self, "_told_at", 0) > every:
            self._told, self._told_at = told, self.clock()
            self.state(told[0])

    def pulse(self, over, every=.3):
        """Runs beside the loop for as long as the service does. The loop does one thing at a time, and hearing, thinking and
        speaking can each take many seconds; without this a tap in that time did nothing and the PC was told nothing."""
        while not over.wait(every):
            if not self.busy:
                continue                         # the loop itself is quick now, and greets him when a tap opens the microphones
            try:
                self._asked_by_tap(busy=True)
                self._tell()
            except Exception as error:
                log("Pulse stumbled:", type(error).__name__)

    def step(self, wait=.5):
        """One turn of the loop."""
        prefs = self.prefs()
        self._asked_by_tap()
        self._listen_check()
        self._typed()
        self._voices()
        self._explain()
        self._update_question()
        testing = self.clock() < self.test_until
        shut = not testing and (bool(prefs.get("quiet")) or not self.wanted or self.resting())
        if shut != self.mic.closed.is_set():
            self.mic.closed.set() if shut else self.mic.closed.clear()
            self.mic.forget()
        self._tell()
        line = self.mic.next(wait)
        try:
            items = [] if line and not shut else self.mind.news()["items"]       # a job that finished meanwhile
        except (OSError, ValueError, KeyError):
            items = []
        if not items and not (line and not shut):
            return
        if not testing:
            self._used()
        self.busy = True                                     # from here until he has his answer, the pulse answers taps and keeps the PC told
        try:
            if items:
                heard_out = all([self.speak(item) for item in items])
                # The answer to something he asked a moment ago: he can go on from it without saying the name again. Anything else
                # Winston says by himself leaves the microphones waiting for the name.
                if heard_out and self.wanted and not shut and self.clock() - self.asked_at < ANSWER_KEPT:
                    self.stay()
            else:
                self.heard(*line)
        finally:
            self.busy = False


# ------------------------------------------------------------------ starting
def credential(name) -> str:
    path = Path(os.environ.get("CREDENTIALS_DIRECTORY", "/nonexistent")) / name
    return path.read_text(encoding="utf-8").strip() if path.is_file() else ""


def listener():
    """Both microphones to words, from the louder of the two."""
    import winston_ears
    import winston_voiceid
    ears = winston_ears.Ears()
    ears._start()                                # the slow part, before he needs it

    def words(both):
        import numpy as np
        louder = int(np.argmax(np.sqrt(np.mean(np.square(both - both.mean(axis=0)), axis=0))))
        return ears.words(winston_voiceid.tidy(both[:, louder]))
    return words


def second_opinion(key, folder=OWN):
    """What ElevenLabs hears in a line from the microphones, or in one that is tidied already."""
    import winston_ears
    import winston_voiceid
    ears = winston_ears.Online(key, folder)

    def words(sound):
        import numpy as np
        if sound.ndim == 2:
            sound = winston_voiceid.tidy(sound[:, int(np.argmax(np.sqrt(np.mean(np.square(sound - sound.mean(axis=0)), axis=0))))])
        return ears.words(sound)
    return words


def recogniser(private=VOICE_PROFILE):
    """Whether this was his voice. Without a learned voice nobody is him, and what needs him stays a draft."""
    import winston_voiceid
    voices = winston_voiceid.Voices(private)

    def him(both, seconds):
        try:
            return voices.is_him(both, seconds).get("match") is True
        except Exception as error:
            log("Voice check:", type(error).__name__)
            return False
    return him


def main():
    sys.path.append(str(Path(os.environ.get("WINSTON_EARS_ROOT", "/opt/winston/ears")) / "packages"))
    for folder in (OWN, JOBS / "talk"):
        folder.mkdir(parents=True, exist_ok=True)
    words = listener()
    mic = Mic()
    mic.start()
    talk = Talk(mic, words, Mind(), Voice(credential("ELEVENLABS_API_KEY"), limit=int(os.environ.get("WINSTON_VOICE_DAILY", "5000"))), recogniser(),
                online=second_opinion(credential("ELEVENLABS_API_KEY")))
    over = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: (over.set(), talk.voice.stop()))
    threading.Thread(target=talk.pulse, args=(over,), name="winston-pulse", daemon=True).start()
    log("Winston is listening for his name")
    while not over.is_set():
        try:
            talk.step()
        except Exception as error:
            log("Talk stumbled:", type(error).__name__)
            over.wait(1)
    talk.state("off")


if __name__ == "__main__":
    main()
