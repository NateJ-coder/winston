"""Local, single-user webcam arrival source. Emits only briefing invitation events."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from datetime import datetime


class Arrival:
    def __init__(self):
        self.since = None
        self.last_seen = None
        self.offered = False

    def observe(self, matched, eligible, now):
        if self.last_seen is None or now - self.last_seen >= 30 or not eligible:
            self.offered = False
        if not matched or not eligible:
            self.since = None
            return False
        if self.last_seen is None or now - self.last_seen > 2:
            self.since = None
        self.last_seen = now
        if self.since is None:
            self.since = now
        if now - self.since >= 3 and not self.offered:
            self.offered = True
            return True
        return False


def run(args):
    path = args.profile
    if args.mode == "forget":
        path.unlink(missing_ok=True)
        return
    if args.mode == "enroll" and not args.consent:
        raise ValueError("Enrollment requires the participant's consent and --consent.")
    import cv2
    import numpy as np

    reference = None
    if args.mode == "watch":
        reference = np.load(path, allow_pickle=False)
    detector = cv2.FaceDetectorYN.create(str(args.models / "yunet.onnx"), "", (320, 320))
    recognizer = cv2.FaceRecognizerSF.create(str(args.models / "sface.onnx"), "")
    camera = cv2.VideoCapture(args.camera)
    gate = Arrival()
    samples = []
    started = time.monotonic()
    try:
        while camera.isOpened():
            if args.mode == "enroll" and time.monotonic() - started > 45:
                raise ValueError("Enrollment timed out. Sit alone in the chair and try again.")
            ok, frame = camera.read()
            if not ok:
                break
            detector.setInputSize((frame.shape[1], frame.shape[0]))
            _, faces = detector.detect(frame)
            feature = None
            if faces is not None and len(faces) == 1:
                feature = recognizer.feature(recognizer.alignCrop(frame, faces[0])).copy()
            if args.mode == "enroll":
                if feature is None:
                    samples.clear()
                else:
                    if samples and recognizer.match(samples[0], feature, cv2.FaceRecognizerSF_FR_COSINE) < args.threshold:
                        samples.clear()
                    samples.append(feature)
                if len(samples) == 5:
                    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
                        np.save(tmp, np.mean(samples, axis=0))
                    os.replace(tmp.name, path)
                    print("Enrollment saved.", file=sys.stderr)
                    return
            else:
                matched = feature is not None and recognizer.match(reference, feature, cv2.FaceRecognizerSF_FR_COSINE) >= args.threshold
                hour = datetime.now().hour
                if gate.observe(matched, args.start <= hour < args.end, time.monotonic()):
                    print(json.dumps({"action": "arrive", "period": "morning"}), flush=True)
            time.sleep(0.2)
        raise ValueError("Camera unavailable. Manual briefing remains available.")
    finally:
        camera.release()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["enroll", "watch", "forget"])
    parser.add_argument("--profile", type=Path, default=Path.home() / ".local/state/winston-arrival/profile.npy")
    parser.add_argument("--models", type=Path, default=Path.cwd())
    parser.add_argument("--consent", action="store_true")
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--threshold", type=float, default=0.55)
    parser.add_argument("--start", type=int, default=6)
    parser.add_argument("--end", type=int, default=12)
    args = parser.parse_args()
    if not (0 <= args.start < args.end <= 24 and 0 < args.threshold <= 1):
        parser.error("Check morning hours and similarity threshold.")
    try:
        run(args)
    except KeyboardInterrupt:
        pass
    except (ImportError, ValueError, OSError) as exc:
        parser.exit(1, str(exc) + "\n")
