"""Learns Craige's voice on the Pi, and tells it from other people's. Everything stays on the Pi.

He reads a few lines aloud in Welcome. Each one is turned into 256 numbers that describe a voice (sherpa-onnx, an open
toolkit, with WeSpeaker's model), and the sound is dropped at once: no recording is kept anywhere. His voice is the middle of
those numbers. A later line is his when it lies close enough to that.

Measured through this very file on 24 people from a public set of recordings, with room echo, noise and rumble added, on lines
of about 3 seconds: at 0.55 it knew the right person 95 times in 100 and took 1 other line in 900 for that person. It can't tell a
good recording or a copied voice from the real one, so it must never be the only check on money, passwords or papers.
"""
from __future__ import annotations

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


class Voices:
    """One gate keeps one of these. The model takes about a second to start, so it is only started when it is needed."""

    def __init__(self, private, root=ROOT, source=pieces, describe=None):
        self.private, self.root, self.source = Path(private), Path(root), source
        self._describe, self._model, self._lock, self._lines = describe, None, threading.Lock(), []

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
        self._lines = []
        return self.status()

    def listen(self):
        """One line of the six. Says how it went, in a word the page has a sentence for."""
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
        return {"status": "heard", "lines": len(self._lines)}

    def finish(self):
        """Keep his voice, if the lines agree with each other."""
        import numpy as np

        if len(self._lines) < NEEDED:
            return {"status": "more", "lines": len(self._lines)}
        lines = np.array(self._lines)
        apart = [float(line @ (rest := np.delete(lines, at, axis=0).mean(axis=0)) / np.linalg.norm(rest)) for at, line in enumerate(lines)]
        self._lines = []
        if sorted(apart)[1] < STEADY:             # one odd line is fine, two mean it wouldn't know him later
            return {"status": "unclear"}
        middle = lines.mean(axis=0)
        middle = middle / np.linalg.norm(middle)
        self.private.mkdir(mode=0o750, parents=True, exist_ok=True)
        os.chmod(self.private, 0o750)                 # the group may read it: that is how he is known when he talks at the desk
        part = self.file.with_name(".voice.new")
        with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640), "w", encoding="utf-8") as out:
            json.dump({"voice": [round(float(v), 6) for v in middle], "lines": len(lines), "at": time.time()}, out)
        os.replace(part, self.file)
        return {"status": "learned", "score": round(min(apart), 2)}

    def forget(self):
        self._lines = []
        self.file.unlink(missing_ok=True)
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

    def do(self, what: str) -> dict:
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
            return getattr(self, what)()
        finally:
            self._lock.release()
