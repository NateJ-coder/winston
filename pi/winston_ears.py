"""Turns what the Pi's microphones heard into words, on the Pi itself. No sound is stored. Whisper sends nothing anywhere; Online, which
is off until Nathan chooses it in the Pi test, sends the line Craige said to Winston to ElevenLabs.

Whisper (through faster-whisper) is told the names it should expect: people, buildings and property words. Without them it
hears "Azores" as "others". The names live in a file on the Pi (it starts as a copy of ears-names.json), so they can change without the program.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(os.environ.get("WINSTON_EARS_ROOT", "/opt/winston/ears"))
NAMES = Path(os.environ.get("WINSTON_EARS_NAMES", "/etc/winston/ears-names.json"))
UNSURE = -0.9              # average log-probability below this: ask him to say it again
NOBODY = 0.6               # how sure Whisper must be that nobody spoke


class Unavailable(RuntimeError):
    pass


ALSO = ("Obekeng", "Amos", "Yolanda", "bakkie", "rand", "arrears")      # added after the names file was first put on the Pi


def named(path=NAMES) -> list:
    """The names and words to listen for: the file's, then the ones above that it doesn't have yet."""
    try:
        names = json.loads(Path(path).read_text(encoding="utf-8"))
        words = [" ".join(str(n).split()) for part in ("people", "buildings", "words") for n in names.get(part, [])]
    except (OSError, ValueError, AttributeError, TypeError):
        return []
    return words + [word for word in ALSO if word.casefold() not in {w.casefold() for w in words}]


def expected(path=NAMES) -> str:
    """The names as a sentence. Whisper reads only the last couple of hundred words, so the list is kept short."""
    words = named(path)
    return f"Winston, {', '.join(words)}."[:600] if words else "Winston."


class Online:
    """ElevenLabs' speech to text (Scribe). `words()` answers in the same shape as Whisper, or raises Unavailable, and Whisper's words stand."""

    API, MODEL = "https://api.elevenlabs.io/v1/speech-to-text", "scribe_v2"
    DAILY, LONGEST = 45 * 60, 60             # seconds of sound: a day's limit, about 20 US cents, and the most for one line

    def __init__(self, key, folder, names=NAMES, opener=urllib.request.urlopen, clock=time.time):
        self.key, self.names, self.open, self.clock, self._lock = key, names, opener, clock, threading.Lock()
        self.spent = Path(folder) / "listened.json"

    def _count(self, seconds):
        today = dt.date.fromtimestamp(self.clock()).isoformat()
        with self._lock:
            try:
                found = json.loads(self.spent.read_text(encoding="utf-8"))
                used = float(found["seconds"]) if found["day"] == today else 0.0
            except (OSError, ValueError, KeyError, TypeError):
                used = 0.0
            if used + seconds > self.DAILY:
                raise Unavailable("today's limit for online listening is used up")
            self.spent.write_text(json.dumps({"day": today, "seconds": round(used + seconds, 1)}), encoding="utf-8")

    def _terms(self):
        found = named(self.names)
        return ["Winston", *(n for n in found if len(n) < 50 and len(n.split()) <= 5 and not set(n) & set("<>{}[]\\"))][:90]

    def words(self, samples) -> dict:
        """`samples` as for Ears.words."""
        import numpy as np

        if not self.key:
            raise Unavailable("there is no ElevenLabs key")
        samples = samples[:16000 * self.LONGEST]
        if len(samples) < 1600:
            return {"status": "nothing", "text": ""}
        self._count(len(samples) / 16000)
        mark = uuid.uuid4().hex
        fields = [("model_id", self.MODEL), ("language_code", "en"), ("file_format", "pcm_s16le_16"), ("tag_audio_events", "false"),
                  ("timestamps_granularity", "none"), *(("keyterms", term) for term in self._terms())]
        body = b"".join(f'--{mark}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode() for name, value in fields)
        body += f'--{mark}\r\nContent-Disposition: form-data; name="file"; filename="line.pcm"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()
        body += (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes() + f"\r\n--{mark}--\r\n".encode()
        request = urllib.request.Request(self.API, data=body, headers={"xi-api-key": self.key, "Content-Type": f"multipart/form-data; boundary={mark}"})
        try:
            with self.open(request, timeout=8) as reply:
                text = " ".join(str(json.load(reply)["text"]).split())
        except urllib.error.HTTPError as error:
            raise Unavailable({401: "the ElevenLabs key isn't allowed to listen. Give it Speech to Text on the ElevenLabs website", 402: "ElevenLabs has no credit left",
                               429: "ElevenLabs is busy or out of credit"}.get(error.code, f"ElevenLabs refused ({error.code})")) from None
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise Unavailable(f"ElevenLabs can't be reached ({type(error).__name__})") from None
        return {"status": "heard" if text else "nothing", "text": text}


class Ears:
    def __init__(self, root=ROOT, names=NAMES, model=None):
        self.root, self.names, self._model, self._lock = Path(root), names, model, threading.Lock()

    def ready(self) -> bool:
        return self._model is not None or ((self.root / "model" / "model.bin").is_file() and (self.root / "packages" / "faster_whisper").is_dir())

    def _start(self):
        if self._model is None:
            if not self.ready():
                raise Unavailable("I can't turn speech into words yet.")
            sys.path.append(str(self.root / "packages"))
            try:
                from faster_whisper import WhisperModel
                self._model = WhisperModel(str(self.root / "model"), device="cpu", compute_type="int8", cpu_threads=3, local_files_only=True)
            except (ImportError, RuntimeError, ValueError, OSError) as exc:
                raise Unavailable("The part that turns speech into words doesn't start.") from exc
        return self._model

    def words(self, samples, beams=1) -> dict:
        """{"status": "heard" | "unsure" | "nothing", "text"}. `samples`: 16 kHz, one channel, as `winston_voiceid.tidy` makes them."""
        with self._lock:
            pieces, _ = self._start().transcribe(samples, language="en", beam_size=beams, temperature=0, without_timestamps=True,
                                                 condition_on_previous_text=False, initial_prompt=expected(self.names))
            pieces = [p for p in pieces if p.no_speech_prob < NOBODY or p.avg_logprob > UNSURE / 2]
        text = " ".join(" ".join(p.text for p in pieces).split())
        if not text:
            return {"status": "nothing", "text": ""}
        sure = sum(p.avg_logprob for p in pieces) / len(pieces)
        return {"status": "heard" if math.isfinite(sure) and sure >= UNSURE else "unsure", "text": text}

    def listen(self, source=None) -> dict:
        """One spoken line, from the microphones to words."""
        import numpy as np
        import winston_voiceid

        try:
            heard = winston_voiceid.hear(source)
        except winston_voiceid.Unavailable as exc:
            raise Unavailable(str(exc)) from exc
        if heard is None:
            return {"status": "nothing", "text": ""}
        both = heard[0]
        louder = int(np.argmax(np.sqrt(np.mean(np.square(both - both.mean(axis=0)), axis=0))))
        return self.words(winston_voiceid.tidy(both[:, louder]))
