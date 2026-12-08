"""Pi-local consent boundary tests for one-shot face verification."""
from __future__ import annotations

import importlib.util
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "face_verify", ROOT / "pi" / "briefing_arrival" / "verify.py"
)
face = importlib.util.module_from_spec(spec)
spec.loader.exec_module(face)
RESULTS = []


def check(name, value):
    RESULTS.append(bool(value))
    print(f"{'PASS' if value else 'FAIL'} {name}")


def main():
    private = Path(tempfile.mkdtemp(prefix="winston-face-policy-"))
    profile = "test-person"
    check("fresh privacy state is off", not face.camera_consent(private)["enabled"])

    # A stale local profile cannot bypass refusal, and cv2 is never imported.
    (private / f"{profile}.npy").write_bytes(b"not read while consent is off")
    denied = face.verify_once(
        profile=profile, models=private / "models", private_dir=private
    )
    check(
        "disabled camera refuses before opening or reading a profile",
        denied["status"] == "camera_unavailable"
        and denied["consent_enabled"] is False
        and "disabled" in denied["reason"],
    )
    denied_again = face.verify_once(
        profile=profile, models=private / "models", private_dir=private
    )
    check("restart/retry cannot silently re-enable the camera",
          denied_again["status"] == "camera_unavailable"
          and not denied_again["consent_enabled"])
    enabled = face.set_camera_consent(private, True, "trusted settings")
    revoked = face.camera_consent(private)
    disabled = face.set_camera_consent(private, False, "user turned off")
    check(
        "disablement increments an authoritative version",
        enabled["enabled"] and not disabled["enabled"]
        and disabled["version"] == revoked["version"] + 1,
    )
    deleted = face.delete_profile(profile=profile, private_dir=private)
    missing = face.verify_once(
        profile=profile, models=private / "models", private_dir=private
    )
    check(
        "deleted profile reports not_enrolled before any camera attempt",
        deleted["status"] == "not_enrolled"
        and missing["status"] == "not_enrolled"
        and not (private / f"{profile}.npy").exists(),
    )
    check(
        "only the bounded purposes are accepted",
        face.ALLOWED_PURPOSES
        == {"enrollment", "touch_wake", "sensitive_request", "authorized_retest"},
    )
    print(f"RESULTS: {sum(RESULTS)}/{len(RESULTS)}")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
