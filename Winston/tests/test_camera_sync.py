"""Pi consent convergence and zero-open enforcement across Windows requests."""
from __future__ import annotations

import importlib.util
import builtins
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "pi")]

spec = importlib.util.spec_from_file_location("camera_gate", ROOT / "pi" / "winston_job_gate.py")
camera_gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(camera_gate)
face_spec = importlib.util.spec_from_file_location(
    "camera_verify", ROOT / "pi" / "briefing_arrival" / "verify.py"
)
face = importlib.util.module_from_spec(face_spec)
face_spec.loader.exec_module(face)
sys.path.insert(0, str(ROOT / "Winston"))
import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston.worker import Worker  # noqa: E402
from winston.config import Config  # noqa: E402
sys.path.insert(0, str(ROOT / "pi"))
spec_touch = importlib.util.spec_from_file_location(
    "winston_touch_sync", ROOT / "pi" / "winston_touch.py"
)
winston_touch = importlib.util.module_from_spec(spec_touch)
spec_touch.loader.exec_module(winston_touch)

RESULTS = []


def check(name, value):
    RESULTS.append(bool(value))
    print(f"{'PASS' if value else 'FAIL'} {name}")


def main():
    state = Path(tempfile.mkdtemp(prefix="winston-camera-gate-"))
    face_root = state.parent / "face"
    face_root.mkdir(exist_ok=True)
    (face_root / "verify.py").write_bytes(
        (ROOT / "pi" / "briefing_arrival" / "verify.py").read_bytes()
    )
    gate = camera_gate.Gate(state, "win-camera")
    with patch.dict(os.environ, {
        "WINSTON_FACE_ROOT": str(face_root),
        "WINSTON_FACE_PROFILE": "temporary-test",
    }):
        enabled = gate.handle({
            "op": "camera_sync", "revision": 1, "enabled": True,
            "delete_profile": False,
        })
        check("Pi acknowledges actual enable state", enabled["applied"]
              and enabled["enabled"] and enabled["revision"] == 1)

        # A newer disable is durable even if an older enable arrives late.
        disabled = gate.handle({
            "op": "camera_sync", "revision": 3, "enabled": False,
            "delete_profile": False,
        })
        stale = gate.handle({
            "op": "camera_sync", "revision": 2, "enabled": True,
            "delete_profile": False,
        })
        check("latest disable wins; older enable cannot overtake it",
              disabled["applied"] and not disabled["enabled"]
              and stale["stale"] and not stale["enabled"])

        # A restart reads the same latest revision.
        restarted = camera_gate.Gate(state, "win-camera")
        replay = restarted.handle({
            "op": "camera_sync", "revision": 3, "enabled": False,
            "delete_profile": False,
        })
        check("restart keeps the acknowledged disable decision",
              replay["duplicate"] and replay["revision"] == 3
              and not replay["enabled"])

        profile = face_root / "private" / "temporary-test.npy"
        profile.parent.mkdir(mode=0o700, exist_ok=True)
        profile.write_bytes(b"private synthetic profile")
        opens = []
        with patch.object(
            face, "_open_camera",
            side_effect=lambda *_args, **_kwargs: opens.append(True),
        ):
            result = face.verify_once(
                profile="temporary-test",
                models=face_root / "models",
                private_dir=face_root / "private",
                purpose="touch_wake",
            )
        check("camera-off verification performs zero camera opens",
              result["status"] == "camera_unavailable" and not opens)
        actual_wake = None
        real_import = builtins.__import__
        with patch("builtins.__import__", side_effect=lambda name, *args, **kwargs: (
            (_ for _ in ()).throw(AssertionError("cv2 imported while camera off"))
            if name == "cv2" else real_import(name, *args, **kwargs)
        )):
            actual_wake = winston_touch._presence(
                ROOT / "pi" / "briefing_arrival",
                profile="temporary-test",
                root=face_root,
            )
        check("camera-off wake performs zero camera/open imports",
              actual_wake["status"] == "disabled"
              and actual_wake["wake_allowed"] is True)

        deleted = restarted.handle({
            "op": "camera_sync", "revision": 4, "enabled": False,
            "delete_profile": True,
        })
        check("deletion succeeds only after Pi confirms template absence",
              deleted["applied"] and deleted["deleted"] and not profile.exists())

        # USB reconnect cannot revive the disabled consent state.
        persisted = face.camera_consent(face_root / "private")
        check("USB reconnect/restart leaves Pi consent off",
              not persisted["enabled"] and persisted["version"] >= 2)

        with patch.dict(os.environ, {
            "WINSTON_HOME": str(state / "windows-profile")
        }):
            cfg = Config()
            cfg.set("camera_checks_enabled", True)
            cfg.set("camera_choice_revision", 7)
            cfg.set("camera_pi_status", "pending_enable")
            worker = Worker(cfg)

            class Connected:
                def request(self, request, timeout=15):
                    return restarted.handle(request)

            worker._sync_camera(Connected())
            check("Windows remains pending until the Pi acknowledges revision 7",
                  cfg.get("camera_pi_status") == "enabled"
                  and cfg.get("camera_choice_revision") == 7)
            cfg.set("camera_checks_enabled", False)
            cfg.set("camera_choice_revision", 8)
            cfg.set("camera_pi_status", "pending_disable")
            worker._sync_camera(Connected())
            check("packaged Windows choice applies only after Pi acknowledgement",
                  cfg.get("camera_pi_status") == "off"
                  and not face.camera_consent(face_root / "private")["enabled"])
            from winston.transport import TransportError
            cfg.set("camera_pi_status", "pending_disable")
            class LegacyGate:
                def request(self, *args, **kwargs):
                    raise TransportError("unsupported operation")
            worker._sync_camera(LegacyGate())
            check("a legacy gate keeps camera consent pending and lets the job poll continue",
                  cfg.get("camera_pi_status") == "pending_disable" and worker._camera_retry_after > 0)

    print(f"RESULTS: {sum(RESULTS)}/{len(RESULTS)}")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
