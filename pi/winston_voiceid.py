"""Learns Craige's voice on the Pi, and tells it from other people's. Everything stays on the Pi.

He reads a few lines aloud in Welcome. Each one is turned into 256 numbers that describe a voice (sherpa-onnx, an open
toolkit, with WeSpeaker's model), and the sound is dropped at once: no recording is kept anywhere. His voice is the middle of
those numbers. A later line is his when it lies close enough to that.

Measured through this very file on 24 people from a public set of recordings, with room echo, noise and rumble added, on lines
of about 3 seconds: at 0.55 it knew the right person 95 times in 100 and took 1 other line in 900 for that person. It can't tell a
good recording or a copied voice from the real one, so it must never be the only check on money, passwords or papers.
"""
from __future__ import annotations

import difflib
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(os.environ.get("WINSTON_VOICEID_ROOT", "/opt/winston/voiceid"))
RATE = 48000
MATCH = 0.55               # see above
STEADY = 0.50              # how alike his own lines must be before they are kept
SAME_PERSON = 0.35         # while learning: a line below this against the others was somebody else, or a passing noise
NEEDED = 5
PIECE = RATE // 10
FAINTEST = 3e-8           # below this a microphone hears only itself
SPEECH_SECONDS, PAUSE_SECONDS, LONGEST, PATIENCE = 2.0, 0.9, 9.0, 6.0


class Unavailable(RuntimeError):
    pass


def microphone():
    listing = subprocess.run(["arecord", "-l"], capture_output=True, text=True, timeout=10).stdout
    found = re.search(r"^card (\d+): \S*(?:googlevoi|voicehat)\S*", listing, re.M | re.I)
    if not found:
        raise Unavailable("I can't find my microphones.")
    return f"plughw:{found[1]}"


WANTED = Path(os.environ.get("WINSTON_MIC_WANTED", "/var/lib/winston/jobs/mic-wanted"))


def _ask_for_them():
    """Winston's own listening (winston_talk.py) lets go of the microphones while this file is fresh."""
    try:
        WANTED.touch()
    except OSError:
        pass


def pieces(asking=True):
    """Both microphones, a tenth of a second at a time, for as long as someone listens."""
    import numpy as np

    size = PIECE * 2 * 4
    if asking:
        busy = WANTED.with_name("talk") / "state.json"
        _ask_for_them()
        try:
            time.sleep(1.2 if time.time() - busy.stat().st_mtime < 90 else 0)
        except OSError:
            pass
    recorder = subprocess.Popen(["arecord", "-q", "-D", microphone(), "-c2", "-r", str(RATE), "-f", "S32_LE", "-t", "raw"],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        read = 0
        while True:
            raw = recorder.stdout.read(size)
            read += 1
            if asking and read % 20 == 0:
                _ask_for_them()
            if len(raw) < size:
                raise Unavailable("My microphones are busy or not answering.")
            yield np.frombuffer(raw, "<i4").reshape(-1, 2).astype("float32") / 2 ** 31
    finally:
        recorder.kill()
        recorder.wait()


def _loud(piece):
    """How loud it is where voices are, 200 to 3,500 Hz. The slow rumble these microphones make doesn't count."""
    import numpy as np

    sound = np.abs(np.fft.rfft(piece * np.hanning(len(piece))[:, None], axis=0))
    per = RATE / len(piece)
    return float(np.sqrt(np.mean(np.square(sound[int(200 / per):int(3500 / per)]))) / len(piece))


def hear(source=None):
    """One spoken line, from its first word to the pause after it: (samples, seconds of speech), or None when nobody spoke."""
    import numpy as np

    source, floor, kept, spoken, silent, started = source or pieces(), None, [], 0, 0, False
    try:
        for at, piece in enumerate(source):
            if at < 2:
                continue                        # the microphones waking up
            loud = _loud(piece)
            floor = loud if floor is None else min(loud, floor * 1.01 + 1e-9)
            talking = loud > max(floor * 2.5, FAINTEST)
            kept.append(piece)
            if talking:
                spoken, silent, started = spoken + 1, 0, True
            else:
                silent += 1
            if not started:
                kept = kept[-1:]
                if at > PATIENCE * 10:
                    return None
            elif (spoken >= SPEECH_SECONDS * 10 and silent >= PAUSE_SECONDS * 10) or len(kept) >= LONGEST * 10:
                break
            elif silent >= 25:                  # a cough or a knock, then nothing
                kept, spoken, started = kept[-1:], 0, False
    finally:
        source.close() if hasattr(source, "close") else None
    return (np.concatenate(kept[:len(kept) - silent + 1]), spoken / 10) if started else None


def tidy(samples):
    """16 kHz, without the rumble below speech, at a steady loudness."""
    import numpy as np

    edge, fade = np.ones(len(samples)), np.hanning(RATE // 25)
    edge[:len(fade) // 2], edge[-(len(fade) // 2):] = fade[:len(fade) // 2], fade[-(len(fade) // 2):]
    sound = np.fft.rfft((samples - samples.mean()) * edge)
    sound[:int(80 * len(samples) / RATE)] = 0
    count = len(samples) // 3
    out = np.fft.irfft(sound[:count // 2 + 1], count)
    return (out / (np.abs(out).max() + 1e-9) * 0.7).astype("float32")


_UNITS = {word: n for n, word in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {word: 10 * n for n, word in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_NTH = {word: n for n, word in zip((1, 2, 3, 5, 8, 9, 12, 20, 30), "first second third fifth eighth ninth twelfth twentieth thirtieth".split())}


def plain(text) -> list:
    """The words of a line, with every number as digits, so "unit twelve" and "unit 12", or "four thousand five hundred rand"
    and "R4,500", count as the same. A number that really was misheard, thirteen as thirty, still shows."""
    text = re.sub(r"(?<=\d),(?=\d{3})", "", str(text).casefold().replace("\u2019", "'"))
    words = re.findall(r"[a-z0-9']+", re.sub(r"\br\s?(\d+)", r"\1 rand", text))
    out, total, now, last = [], 0, 0, ""

    def close(ending=""):
        nonlocal total, now, last
        if last:
            out.append(f"{total + now}{ending}")
        total, now, last = 0, 0, ""

    for at, word in enumerate(words):
        after = words[at + 1] if at + 1 < len(words) else ""
        nth = _NTH.get(word) or (_UNITS.get(word[:-2]) or _TENS.get(word[:-4] + "y") if word.endswith("th") else None)
        if word in _UNITS or word in _TENS:
            n = _UNITS.get(word, _TENS.get(word))
            if last in ("unit", "ten") and not (last == "ten" and n < 10):
                close()
            now, last = now + n, "unit" if word in _UNITS else "ten"
        elif word == "hundred" and last != "hundred":
            now, last = max(now, 1) * 100, "hundred"
        elif word == "thousand" and last != "thousand":
            total, now, last = total + max(now, 1) * 1000, 0, "thousand"
        elif word == "and" and last in ("hundred", "thousand") and (after in _UNITS or after in _TENS):
            continue
        elif word == "a" and after in ("hundred", "thousand"):
            continue
        elif nth and not word.isdigit():
            if last in ("unit", "hundred", "thousand") or (last == "ten" and nth >= 10):
                close()
            now, last = now + nth, "nth"
            close("th")
        else:
            close()
            out.append(re.sub(r"^(\d+)(?:st|nd|rd)$", r"\1th", word))
    close()
    return out


def apart(line, heard) -> tuple:
    """How much of a line came through, in percent, and the pieces that didn't: [[what he read, what was heard], ...]."""
    said, got = plain(line), plain(heard)
    steps = difflib.SequenceMatcher(None, said, got, autojunk=False).get_opcodes()
    right = sum(b - a for how, a, b, _, _ in steps if how == "equal")
    wrong = [[" ".join(said[a:b]), " ".join(got[c:d])] for how, a, b, c, d in steps if how == "replace" and b - a <= 4 and d - c <= 5]
    return round(100 * right / max(1, len(said))), wrong


class Voices:
    """One gate keeps one of these. The model takes about a second to start, so it is only started when it is needed."""

    def __init__(self, private, root=ROOT, source=pieces, describe=None, words=None):
        self.private, self.root, self.source = Path(private), Path(root), source
        self._describe, self._model, self._lock, self._lines = describe, None, threading.Lock(), []
        self._words, self._heard, self._hearing = words, [], []          # words: sound to text, when it isn't Whisper

    # ---- the model
    def ready(self) -> bool:
        return self._describe is not None or ((self.root / "model.onnx").is_file() and (self.root / "packages" / "sherpa_onnx").is_dir())

    def describe(self, samples):
        """What this voice is like, as one direction."""
        import numpy as np

        if self._describe is not None:
            found = np.array(self._describe(samples))
        else:
            if self._model is None:
                sys.path.append(str(self.root / "packages"))
                try:
                    import sherpa_onnx
                    self._model = sherpa_onnx.SpeakerEmbeddingExtractor(sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                        model=str(self.root / "model.onnx"), num_threads=3))
                except (ImportError, RuntimeError) as exc:
                    raise Unavailable("The part that knows voices doesn't start.") from exc
            stream = self._model.create_stream()
            stream.accept_waveform(16000, samples)
            stream.input_finished()
            found = np.array(self._model.compute(stream))
        return found / (np.linalg.norm(found) + 1e-9)

    def _voice(self, both):
        """Each microphone by itself, then the middle: one bad microphone or an echo then does less harm."""
        import numpy as np

        middle = np.mean([self.describe(tidy(both[:, side])) for side in range(both.shape[1]) if np.abs(both[:, side]).max() > 0], axis=0)
        return middle / (np.linalg.norm(middle) + 1e-9)

    # ---- his voice
    @property
    def file(self):
        return self.private / "voice.json"

    def profile(self):
        try:
            saved = json.loads(self.file.read_text(encoding="utf-8"))
            return saved if len(saved["voice"]) >= 64 else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def status(self):
        saved = self.profile()
        return {"available": self.ready(), "learned": bool(saved), "at": saved["at"] if saved else None, "lines": len(self._lines)}

    def begin(self):
        self._lines, self._heard, self._hearing = [], [], []
        return self.status()

    def _compare(self, line, both, heard):
        """What Whisper makes of a line he just read, while he reads the next one. It only helps, so any trouble is left at that."""
        import numpy as np

        try:
            if self._words is None:
                import winston_ears
                ears = winston_ears.Ears()
                ears._start()
                self._words = lambda sound: ears.words(sound)["text"]
            louder = int(np.argmax(np.sqrt(np.mean(np.square(both - both.mean(axis=0)), axis=0))))
            heard.append((line, self._words(tidy(both[:, louder]))))
        except Exception as error:
            print("Learning how he sounds:", type(error).__name__, file=sys.stderr, flush=True)

    def _keep_hearing(self) -> dict:
        """The words Winston mishears from him. winston_talk.py hands them to Claude with what he says. Only words, no sound."""
        for work in self._hearing:
            work.join(15)
        found = [apart(line, heard) for line, heard in list(self._heard)]
        found = [(right, wrong) for right, wrong in found if right >= 40]                 # less, and he said something else than the line
        self._hearing, self._heard = [], []
        if not found:
            return {}
        out = {"right": round(sum(right for right, _ in found) / len(found)), "lines": len(found), "at": time.time(),
               "pairs": [pair for _, wrong in found for pair in wrong][:20]}
        self._write("hearing.json", out)
        return {"heard_right": out["right"]}

    def _write(self, name, what):
        part = self.private / f".{name}.new"
        with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640), "w", encoding="utf-8") as out:
            json.dump(what, out)
        os.replace(part, self.private / name)

    def listen(self, line=""):
        """One of the lines he reads. Says how it went, in a word the page has a sentence for."""
        import numpy as np

        heard = hear(self.source())
        if heard is None:
            return {"status": "nothing"}
        both, seconds = heard
        if seconds < SPEECH_SECONDS:
            return {"status": "short"}
        if np.abs(both).max() > 0.98:
            return {"status": "loud"}
        voice = self._voice(both)
        if self._lines and float(voice @ (so_far := np.mean(self._lines, axis=0)) / np.linalg.norm(so_far)) < SAME_PERSON:
            return {"status": "different"}
        self._lines.append(voice)
        if line:
            before = self._hearing[-1] if self._hearing else None
            work = threading.Thread(target=lambda: (before and before.join(), self._compare(line, both, self._heard)), daemon=True)
            self._hearing.append(work)
            work.start()
        return {"status": "heard", "lines": len(self._lines)}

    def finish(self):
        """Keep his voice, if the lines agree with each other."""
        import numpy as np

        if len(self._lines) < NEEDED:
            return {"status": "more", "lines": len(self._lines)}
        lines = np.array(self._lines)
        agree = [float(line @ (rest := np.delete(lines, at, axis=0).mean(axis=0)) / np.linalg.norm(rest)) for at, line in enumerate(lines)]
        self._lines = []
        if sorted(agree)[1] < STEADY:             # one odd line is fine, two mean it wouldn't know him later
            return {"status": "unclear"}
        middle = lines.mean(axis=0)
        middle = middle / np.linalg.norm(middle)
        self.private.mkdir(mode=0o750, parents=True, exist_ok=True)
        os.chmod(self.private, 0o750)                 # the group may read it: that is how he is known when he talks at the desk
        self._write(self.file.name, {"voice": [round(float(v), 6) for v in middle], "lines": len(lines), "at": time.time()})
        return {"status": "learned", "score": round(min(agree), 2), **self._keep_hearing()}

    def forget(self):
        self._lines = []
        self.file.unlink(missing_ok=True)
        (self.private / "hearing.json").unlink(missing_ok=True)
        return self.status()

    def is_him(self, both, seconds) -> dict:
        """Whether this line is his. Too short is never a yes."""
        import numpy as np

        saved = self.profile()
        if not saved:
            return {"match": False, "why": "not_learned"}
        if seconds < SPEECH_SECONDS:
            return {"match": False, "why": "short"}
        score = float(self._voice(both) @ np.array(saved["voice"]))
        return {"match": math.isfinite(score) and score >= MATCH, "why": "", "score": round(score, 2)}

    def check(self):
        heard = hear(self.source())
        return {"match": False, "why": "nothing"} if heard is None else self.is_him(*heard)

    def do(self, what: str, line: str = "") -> dict:
        """What the gate may ask. One at a time: there is one pair of microphones."""
        if what == "status":
            return self.status()
        if what == "forget":
            return self.forget()
        if what not in ("begin", "listen", "finish", "check"):
            raise ValueError("unknown request")
        if not self.ready():
            raise Unavailable("I can't learn voices yet.")
        if not self._lock.acquire(blocking=False):
            return {"status": "busy", "match": False}
        try:
            return self.listen(line) if what == "listen" else getattr(self, what)()
        finally:
            self._lock.release()
