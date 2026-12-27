"""Turns what the Pi's microphones heard into words, on the Pi itself. No sound is stored or sent anywhere.

Whisper (through faster-whisper) is told the names it should expect: people, buildings and property words. Without them it
hears "Azores" as "others". The names live in a file on the Pi (it starts as a copy of ears-names.json), so they can change without the program.
"""
from __future__ import annotations

import json
import math
import os
import sys
import threading
from pathlib import Path

ROOT = Path(os.environ.get("WINSTON_EARS_ROOT", "/opt/winston/ears"))
NAMES = Path(os.environ.get("WINSTON_EARS_NAMES", "/etc/winston/ears-names.json"))
UNSURE = -0.9              # average log-probability below this: ask him to say it again
NOBODY = 0.6               # how sure Whisper must be that nobody spoke


class Unavailable(RuntimeError):
    pass


def expected(path=NAMES) -> str:
    """The names as a sentence. Whisper reads only the last couple of hundred words, so the list is kept short."""
    try:
        names = json.loads(Path(path).read_text(encoding="utf-8"))
        words = [" ".join(str(n).split()) for part in ("people", "buildings", "words") for n in names.get(part, [])]
    except (OSError, ValueError, AttributeError, TypeError):
        words = []
    return f"Winston, {', '.join(words)}."[:600] if words else "Winston."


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
