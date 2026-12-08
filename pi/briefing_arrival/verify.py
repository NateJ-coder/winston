"""Opt-in, one-shot local face enrollment and greeting verification."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import signal
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path


STATUSES = {
    "match",
    "no_match",
    "no_face",
    "multiple_faces",
    "inconclusive",
    "not_enrolled",
    "camera_unavailable",
}
DEFAULT_ROOT = Path("/home/winstonadmin/winston-acceptance-20261207/face")
ALLOWED_PURPOSES = {"enrollment", "touch_wake", "sensitive_request", "authorized_retest"}


def consent_path(private_dir: Path) -> Path:
    return private_dir / "camera-consent.json"


def camera_consent(private_dir: Path) -> dict:
    path = consent_path(private_dir)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"enabled": False, "version": 0, "reason": "not_set"}
    except (OSError, ValueError):
        return {"enabled": False, "version": 0, "reason": "invalid_state"}
    return {
        "enabled": value.get("enabled") is True,
        "version": int(value.get("version") or 0),
        "updated_at": value.get("updated_at"),
        "reason": value.get("reason", "saved"),
    }


def set_camera_consent(private_dir: Path, enabled: bool, reason: str) -> dict:
    private_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(private_dir, 0o700)
    current = camera_consent(private_dir)
    value = {
        "enabled": bool(enabled),
        "version": current["version"] + 1,
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "reason": str(reason)[:200],
    }
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=private_dir, delete=False
    ) as tmp:
        json.dump(value, tmp, indent=2)
        tmp.write("\n")
        staged = Path(tmp.name)
        os.chmod(staged, 0o600)
    os.replace(staged, consent_path(private_dir))
    return value


class ConsentRevoked(RuntimeError):
    pass


class OperationTimeout(RuntimeError):
    pass


def _profile_paths(private_dir: Path, profile: str) -> tuple[Path, Path]:
    if not profile or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for char in profile):
        raise ValueError("Profile must contain only letters, digits, '-' or '_'")
    return private_dir / f"{profile}.npy", private_dir / f"{profile}.json"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _alarm(seconds: float):
    class Timer:
        def __enter__(self):
            self.previous = signal.signal(
                signal.SIGALRM,
                lambda _signum, _frame: (_ for _ in ()).throw(OperationTimeout("operation timed out")),
            )
            signal.setitimer(signal.ITIMER_REAL, max(0.1, seconds))

        def __exit__(self, *_args):
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, self.previous)

    return Timer()


def _result(status: str, started: float, reason: str, **fields):
    if status not in STATUSES:
        raise ValueError(f"Unknown face-check status: {status}")
    return {
        "status": status,
        "occurred_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "duration_ms": round((time.monotonic() - started) * 1000),
        "reason": reason,
        **fields,
    }


def _model_info(models: Path, cv2, np) -> dict:
    paths = {
        "detector": models / "yunet.onnx",
        "recognizer": models / "sface.onnx",
    }
    missing = [str(path) for path in paths.values() if not path.is_file()]
    if missing:
        raise FileNotFoundError("Missing model file(s): " + ", ".join(missing))
    return {
        "opencv": cv2.__version__,
        "numpy": np.__version__,
        "detector": {
            "name": "YuNet 2023mar",
            "source": "https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet",
            "license": "MIT",
            "sha256": _sha256(paths["detector"]),
        },
        "recognizer": {
            "name": "SFace 2021dec",
            "source": "https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface",
            "license": "Apache-2.0",
            "sha256": _sha256(paths["recognizer"]),
        },
    }


def _open_camera(cv2, camera: int):
    capture = cv2.VideoCapture(camera, cv2.CAP_V4L2)
    if not capture.isOpened():
        capture.release()
        return None
    capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    capture.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    capture.set(cv2.CAP_PROP_FPS, 15)
    return capture


def _face_models(models: Path, cv2):
    detector = cv2.FaceDetectorYN.create(
        str(models / "yunet.onnx"), "", (640, 480), 0.7, 0.3, 5000
    )
    recognizer = cv2.FaceRecognizerSF.create(str(models / "sface.onnx"), "")
    return detector, recognizer


def _capture_burst(
    cv2, np, capture, detector, recognizer, *, timeout: float,
    private_dir: Path, consent_version: int,
):
    observations = []
    no_face = 0
    multiple = 0
    reads_failed = 0
    first = time.monotonic()
    # Let the normal loop finish and classify a burst before the hard guard fires.
    with _alarm(timeout + 1):
        while len(observations) < 6 and time.monotonic() - first < timeout:
            if (
                not camera_consent(private_dir)["enabled"]
                or camera_consent(private_dir)["version"] != consent_version
            ):
                raise ConsentRevoked("Camera consent was disabled or changed during the check")
            ok, frame = capture.read()
            if not ok or frame is None:
                reads_failed += 1
                time.sleep(0.1)
                continue
            detector.setInputSize((frame.shape[1], frame.shape[0]))
            _, faces = detector.detect(frame)
            count = 0 if faces is None else len(faces)
            if count == 0:
                no_face += 1
            elif count > 1:
                multiple += 1
            else:
                aligned = recognizer.alignCrop(frame, faces[0])
                feature = recognizer.feature(aligned).copy()
                observations.append(feature)
            time.sleep(0.1)
    return np.asarray(observations), {
        "one_face_frames": len(observations),
        "no_face_frames": no_face,
        "multiple_face_frames": multiple,
        "failed_reads": reads_failed,
    }


def enroll_once(
    *,
    profile: str,
    models: Path,
    private_dir: Path,
    camera: int = 0,
    timeout: float = 20,
    consent: bool = False,
    purpose: str = "enrollment",
) -> dict:
    """Capture a short consented burst and store only one averaged embedding."""
    started = time.monotonic()
    profile_path, metadata_path = _profile_paths(private_dir, profile)
    state = camera_consent(private_dir)
    if not consent or purpose not in ALLOWED_PURPOSES or not state["enabled"]:
        return _result(
            "camera_unavailable", started,
            "Camera use is disabled or was not explicitly authorized for enrollment.",
            operation="enroll", profile=profile, consent_enabled=state["enabled"],
        )
    capture = None
    try:
        import cv2
        import numpy as np

        model_info = _model_info(models, cv2, np)
        capture = _open_camera(cv2, camera)
        if capture is None:
            return _result(
                "camera_unavailable", started,
                f"Could not open capture device /dev/video{camera}; check the USB connection.",
                operation="enroll", profile=profile, camera=f"/dev/video{camera}",
            )
        detector, recognizer = _face_models(models, cv2)
        features, observations = _capture_burst(
            cv2, np, capture, detector, recognizer, timeout=timeout,
            private_dir=private_dir, consent_version=state["version"],
        )
        if observations["multiple_face_frames"]:
            return _result(
                "multiple_faces", started, "More than one face was visible; enroll with one person only.",
                operation="enroll", profile=profile, **observations,
            )
        if len(features) < 5:
            status = "no_face" if observations["one_face_frames"] == 0 else "inconclusive"
            reason = (
                "No face was visible during the consented burst."
                if status == "no_face"
                else "Too few stable one-face frames were captured; keep still and retry."
            )
            return _result(
                status, started, reason, operation="enroll", profile=profile,
                **observations,
            )
        template = np.mean(features, axis=0)
        template = template / np.linalg.norm(template)
        private_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(private_dir, 0o700)
        with tempfile.NamedTemporaryFile(dir=private_dir, delete=False) as tmp:
            np.save(tmp, template)
            temp_path = Path(tmp.name)
            os.chmod(temp_path, 0o600)
        os.replace(temp_path, profile_path)
        metadata = {
            "profile": profile,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "consent": "explicit CLI --consent",
            "template_shape": list(template.shape),
            "template_sha256": _sha256(profile_path),
            "models": model_info,
            "camera": f"/dev/video{camera}",
        }
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=private_dir, delete=False
        ) as tmp:
            json.dump(metadata, tmp, indent=2)
            tmp.write("\n")
            metadata_temp = Path(tmp.name)
            os.chmod(metadata_temp, 0o600)
        os.replace(metadata_temp, metadata_path)
        return _result(
            "match", started, "Temporary local enrollment template saved; no frames were retained.",
            operation="enroll", profile=profile, camera=f"/dev/video{camera}",
            consent_version=state["version"],
            samples=len(features), template_shape=list(template.shape), **observations,
        )
    except ConsentRevoked as exc:
        return _result(
            "inconclusive", started, str(exc), operation="enroll", profile=profile,
            consent_enabled=camera_consent(private_dir)["enabled"],
        )
    except OperationTimeout:
        return _result(
            "inconclusive", started, "Enrollment timed out; the camera was released.",
            operation="enroll", profile=profile,
        )
    except KeyboardInterrupt:
        return _result(
            "inconclusive", started, "Enrollment was cancelled; the camera was released.",
            operation="enroll", profile=profile,
        )
    except (ImportError, OSError, ValueError, FileNotFoundError) as exc:
        return _result(
            "camera_unavailable", started, str(exc),
            operation="enroll", profile=profile,
        )
    finally:
        if capture is not None:
            capture.release()


def verify_once(
    *,
    profile: str,
    models: Path,
    private_dir: Path,
    camera: int = 0,
    timeout: float = 8,
    threshold: float = 0.55,
    purpose: str = "touch_wake",
) -> dict:
    """Check one short burst against exactly one stored local template."""
    started = time.monotonic()
    profile_path, _ = _profile_paths(private_dir, profile)
    state = camera_consent(private_dir)
    if not profile_path.is_file():
        return _result(
            "not_enrolled", started, f"No local template exists for profile {profile!r}.",
            operation="verify", profile=profile,
        )
    if purpose not in ALLOWED_PURPOSES or purpose == "enrollment" or not state["enabled"]:
        return _result(
            "camera_unavailable", started,
            "Camera checks are disabled or the requested use is not authorized.",
            operation="verify", profile=profile, purpose=purpose,
            consent_enabled=state["enabled"],
        )
    capture = None
    try:
        import cv2
        import numpy as np

        _model_info(models, cv2, np)
        reference = np.load(profile_path, allow_pickle=False)
        capture = _open_camera(cv2, camera)
        if capture is None:
            return _result(
                "camera_unavailable", started,
                f"Could not open capture device /dev/video{camera}; check the USB connection.",
                operation="verify", profile=profile, camera=f"/dev/video{camera}",
            )
        detector, recognizer = _face_models(models, cv2)
        features, observations = _capture_burst(
            cv2, np, capture, detector, recognizer, timeout=timeout,
            private_dir=private_dir, consent_version=state["version"],
        )
        common = {
            "operation": "verify", "profile": profile, "camera": f"/dev/video{camera}",
            "threshold": threshold, **observations,
        }
        if observations["multiple_face_frames"]:
            return _result(
                "multiple_faces", started, "More than one face was visible during the check.",
                **common,
            )
        if len(features) == 0:
            if observations["failed_reads"] and not observations["no_face_frames"]:
                return _result(
                    "camera_unavailable", started, "The camera opened but returned no usable frames.",
                    **common,
                )
            return _result(
                "no_face", started, "No face was visible during the short burst.",
                **common,
            )
        similarities = [
            float(recognizer.match(reference, feature, cv2.FaceRecognizerSF_FR_COSINE))
            for feature in features
        ]
        best = max(similarities)
        median = sorted(similarities)[len(similarities) // 2]
        if len(features) < 3:
            return _result(
                "inconclusive", started, "Too few stable face frames were captured.",
                similarity_best=round(best, 4), similarity_median=round(median, 4),
                **common,
            )
        status = "match" if median >= threshold and best >= threshold else "no_match"
        reason = (
            "The observed face meets the temporary local-profile similarity threshold."
            if status == "match"
            else "The observed face does not meet the temporary local-profile threshold."
        )
        return _result(
            status, started, reason,
            similarity_best=round(best, 4), similarity_median=round(median, 4),
            **common,
        )
    except ConsentRevoked as exc:
        return _result(
            "inconclusive", started, str(exc), operation="verify", profile=profile,
            consent_enabled=camera_consent(private_dir)["enabled"],
        )
    except OperationTimeout:
        return _result(
            "inconclusive", started, "Verification timed out; the camera was released.",
            operation="verify", profile=profile,
        )
    except KeyboardInterrupt:
        return _result(
            "inconclusive", started, "Verification was cancelled; the camera was released.",
            operation="verify", profile=profile,
        )
    except (ImportError, OSError, ValueError, FileNotFoundError) as exc:
        return _result(
            "camera_unavailable", started, str(exc),
            operation="verify", profile=profile,
        )
    finally:
        if capture is not None:
            capture.release()


def delete_profile(*, profile: str, private_dir: Path) -> dict:
    started = time.monotonic()
    profile_path, metadata_path = _profile_paths(private_dir, profile)
    existed = profile_path.exists() or metadata_path.exists()
    profile_path.unlink(missing_ok=True)
    metadata_path.unlink(missing_ok=True)
    return _result(
        "not_enrolled", started,
        "The temporary local template was deleted."
        if existed else "No temporary local template existed.",
        operation="delete", profile=profile,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("enroll", "verify", "delete", "enable", "disable", "status"))
    parser.add_argument("--profile", default="nathan-test")
    parser.add_argument("--consent", action="store_true")
    parser.add_argument(
        "--purpose",
        choices=sorted(ALLOWED_PURPOSES),
        default="touch_wake",
    )
    parser.add_argument("--models", type=Path, default=DEFAULT_ROOT / "models")
    parser.add_argument("--private-dir", type=Path, default=DEFAULT_ROOT / "private")
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--timeout", type=float, default=8.0)
    parser.add_argument("--threshold", type=float, default=0.55)
    args = parser.parse_args(argv)
    if not 0 < args.timeout <= 60:
        parser.error("--timeout must be 0.1-60 seconds")
    if not 0 < args.threshold <= 1:
        parser.error("--threshold must be greater than 0 and at most 1")
    if args.mode == "enroll":
        if not args.consent:
            parser.error("Enrollment requires explicit --consent")
        result = enroll_once(
            profile=args.profile, models=args.models, private_dir=args.private_dir,
            camera=args.camera, timeout=args.timeout, consent=args.consent,
            purpose="enrollment",
        )
    elif args.mode == "verify":
        result = verify_once(
            profile=args.profile, models=args.models, private_dir=args.private_dir,
            camera=args.camera, timeout=args.timeout, threshold=args.threshold,
            purpose=args.purpose,
        )
    elif args.mode == "delete":
        result = delete_profile(profile=args.profile, private_dir=args.private_dir)
    elif args.mode == "enable":
        if not args.consent:
            parser.error("Enabling camera checks requires explicit --consent")
        result = set_camera_consent(args.private_dir, True, "enabled by trusted settings")
    elif args.mode == "disable":
        result = set_camera_consent(args.private_dir, False, "disabled by trusted settings")
    else:
        result = camera_consent(args.private_dir)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
