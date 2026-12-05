"""Per-device configuration stored in the user's profile (config.json).

Pi address, worker account, folders and sender mailbox live here, never in code.
"""
from __future__ import annotations

import json
import threading
import uuid
from copy import deepcopy

from . import paths

DEFAULTS = {
    "device_id": None,            # random, created on first run
    "mode": "demo",               # "demo" until a Pi is enrolled, then "pi"
    "paused": False,
    "start_at_sign_in": False,
    "setup_complete": False,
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
            self._data[key] = value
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
