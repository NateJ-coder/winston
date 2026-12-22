"""Per-device configuration stored in the user's profile (config.json).

Pi address, worker account, folders and sender mailbox live here, never in code.
"""
from __future__ import annotations

import json
import threading
import uuid
from copy import deepcopy

from . import paths
from .touch import DEFAULT_SHORTCUTS, normalize_shortcuts

DEFAULTS = {
    "device_id": None,            # random, created on first run
    "mode": "demo",               # "demo" until a Pi is enrolled, then "pi"
    "paused": False,
    "desktop_notifications": True,
    "winston_muted": False,       # muted: what he would say shows on the activity card instead
    "typical_steps": {},          # job kind -> steps its last run took (the task runner's progress ring)
    "index_scope": "approved_roots",
    "ocr_enabled": True,
    "screen_analysis_enabled": False,
    "audio_input_mode": "follow",
    "audio_input_device_id": "",
    "audio_input_device_name": "",
    "camera_checks_enabled": False,
    "camera_pi_status": "off",
    "camera_choice_revision": 0,
    "listening_available": False,
    "meeting_prompt_pending": False,
    "meeting_recording": False,
    "idle_minutes": 15,
    "vision_provider_url": "",
    "screen_ai_enabled": False,   # he allows pictures of his screen to be sent to Claude (Anthropic)
    "screen_ai_model": "",        # empty for the built-in choice in screenvision.py
    "browser_sites": {},          # more websites for browser_task: key -> label, url, hosts, names
    "browser_ai_model": "",       # Claude model that helps on websites; empty for the built-in choice
    "helper_enabled": True,       # Claude may step in when Winston is stuck; does nothing until a key is saved
    "helper_model": "",           # empty for the built-in choice in helper.py
    "learn_day_enabled": False,   # he allows Winston to note which programs he uses, and when
    "start_at_sign_in": False,
    "setup_complete": False,
    "welcome_complete": False,
    "welcome_settings": {},
    "day_later": {},              # task ID -> the day it comes back to Today
    "touch_shortcuts": deepcopy(DEFAULT_SHORTCUTS),
    "preferences": {},            # preferences.py: key -> his choice, where it isn't one of the keys above
    "preference_changes": [],     # the last few, so a change can be undone
    "quiet_until": 0,             # he asked for quiet until this time
    "speak_until": 0,             # he asked Winston to speak although it's evening
    "pi": {                       # filled in during enrollment
        "host": "",
        "port": 22,
        "user": "",
        "host_key_fingerprint": "",   # SHA256:... confirmed by the user
        "enrolled": False,
        "identity_changed": False,
    },
    "roots": {},                  # root_id -> {"label":..., "path":...}
    "drafts_dir": "",
    "sender": {                   # demo default; real mailbox configured later
        "name": "Winston demo sender",
        "address": "demo.sender@example.invalid",
    },
}


class Config:
    def __init__(self):
        self._lock = threading.RLock()
        self._data = deepcopy(DEFAULTS)
        self.load()

    def load(self):
        with self._lock:
            f = paths.config_file()
            if f.exists():
                try:
                    stored = json.loads(f.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    stored = {}
                _merge(self._data, stored)
            self._data["touch_shortcuts"] = normalize_shortcuts(self._data.get("touch_shortcuts"))
            if not self._data.get("device_id"):
                self._data["device_id"] = "win-" + uuid.uuid4().hex[:12]
            if not self._data.get("drafts_dir"):
                self._data["drafts_dir"] = str(paths.default_drafts_dir())
            self.save()

    def save(self):
        with self._lock:
            f = paths.config_file()
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._data, indent=2), encoding="utf-8")
            tmp.replace(f)

    def get(self, key, default=None):
        with self._lock:
            return deepcopy(self._data.get(key, default))

    def set(self, key, value):
        with self._lock:
            self.load()  # another process (CLI tool / app) may have changed the file
            self._data[key] = normalize_shortcuts(value) if key == "touch_shortcuts" else value
            self.save()

    def save_welcome(self, settings: dict, complete=False):
        """Atomically save Welcome's choices. What this page didn't ask about stays as it was."""
        if not isinstance(settings, dict):
            raise ValueError("Welcome settings must be an object")
        with self._lock:
            self.load()
            shortcuts = self._data["touch_shortcuts"]
            if isinstance(settings.get("taps"), dict):
                shortcuts = normalize_shortcuts({**shortcuts, **{gesture: choice.get("action") if isinstance(choice, dict) else choice
                                                                for gesture, choice in settings["taps"].items()}})
            welcome = {**self._data["welcome_settings"], **{key: value for key, value in settings.items() if key not in ("taps", "help")}}
            if isinstance(settings.get("tools"), list):        # "Help me with" switches off the jobs behind it
                from .preferences import JOBS
                self._data["preferences"].update({key: "on" if jobs & set(settings["tools"]) else "off" for key, jobs in JOBS.items()})
            self._data["touch_shortcuts"] = shortcuts
            self._data["welcome_settings"] = welcome
            privacy = settings.get("privacy") or {}
            if "privacy" in settings:             # a page that didn't ask about the camera leaves it alone
                self._data["camera_checks_enabled"] = privacy.get("cameraChecks") is True
                self._data["camera_pi_status"] = (
                    "pending_enable" if self._data["camera_checks_enabled"] else "pending_disable"
                )
                self._data["camera_choice_revision"] = (
                    int(self._data.get("camera_choice_revision") or 0) + 1
                )
            wake = settings.get("wake") or {}
            idle = wake.get("idleMinutes")
            if isinstance(idle, int) and 2 <= idle <= 120:
                self._data["idle_minutes"] = idle
            if complete:
                self._data["welcome_complete"] = True
            self.save()
            return shortcuts

    def restart_welcome(self):
        with self._lock:
            self.load()
            self._data["welcome_complete"] = False
            self._data["welcome_progress"] = {"stage": "hello"}
            self.save()

    def update_pi(self, **kw):
        with self._lock:
            self.load()
            self._data["pi"].update(kw)
            self.save()

    def set_root(self, root_id: str, label: str, path: str):
        with self._lock:
            self.load()
            self._data["roots"][root_id] = {"label": label, "path": path}
            self.save()

    def snapshot(self):
        with self._lock:
            return deepcopy(self._data)


def _merge(base: dict, new: dict):
    for k, v in new.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict) and k != "roots":
            _merge(base[k], v)
        else:
            base[k] = v
