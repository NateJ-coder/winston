"""Welcome's camera session: the live picture for his PC and the poses of his face, from one open camera.

The camera can only be held by one program, so while Welcome shows the preview this is the program that holds it.
The job gate starts it when his PC opens the preview and stops it when the preview closes; it also stops by itself
when nobody has asked it anything for a while. It keeps no picture: frames live in memory only, and what is saved
is the one averaged template that verify.py reads (the same files, the same permissions).

    <root>/.venv/bin/python session.py --root <root> --profile craig --ticket <root>/private/session.json

It listens on this Pi only (127.0.0.1) and answers one JSON line per connection, when the line carries the ticket's
token:  {"do": "state"} {"do": "frame"} {"do": "pose", "pose": "front", "final": false} {"do": "stop"}
"""
from __future__ import annotations

import argparse
import base64
import importlib.util
import json
import math
import os
import secrets
import socketserver
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

POSES = ("front", "left", "right", "up")     # the same four as Welcome asks for; "front" is always first
IDLE_SECONDS = 40                            # nobody asked anything: the preview page has gone
LIFE_SECONDS = 300                           # and never longer than this, whatever happens
POSE_SECONDS = 6
POSE_FRAMES = 4                              # one-face frames a pose needs
ALIKE = 0.35                                 # a turned pose is only blended in when it still looks like the front shot


def mean(vectors):
    return [sum(column) / len(vectors) for column in zip(*vectors)]


def unit(vector):
    size = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / size for v in vector]


def cosine(a, b):
    a, b = unit(a), unit(b)
    return sum(x * y for x, y in zip(a, b))


class Session:
    """Everything except the camera itself, so it can be tried with a pretend one. `engine` gives:
    read() -> frame or None, faces(frame) -> [[x, y, w, h] as shares of the picture], feature(frame, face) -> numbers,
    jpeg(frame) -> bytes, save(template) -> None, close()."""

    def __init__(self, engine, clock=time.monotonic, sleep=time.sleep):
        self.engine, self.clock, self.sleep = engine, clock, sleep
        self.lock = threading.Lock()
        self.latest = {"n": 0, "frame": None, "faces": []}
        self.features = {}
        self.saved = False
        self.started = self.asked = clock()
        self.stopping = threading.Event()

    # ---- the camera, read in one place
    def watch(self):
        failed = 0
        try:
            while not self.stopping.is_set():
                now = self.clock()
                if now - self.asked > IDLE_SECONDS or now - self.started > LIFE_SECONDS:
                    break
                frame = self.engine.read()
                if frame is None:
                    failed += 1
                    if failed > 30:              # unplugged
                        break
                    self.sleep(0.1)
                    continue
                failed = 0
                faces = self.engine.faces(frame)
                with self.lock:
                    self.latest = {"n": self.latest["n"] + 1, "frame": frame, "faces": faces}
                self.sleep(0.05)
        finally:
            self.stopping.set()
            self.engine.close()

    def _now(self):
        with self.lock:
            return dict(self.latest)

    # ---- what the gate may ask
    def handle(self, msg):
        self.asked = self.clock()
        do = msg.get("do")
        if do == "stop":
            self.stopping.set()
            return {"active": False}
        if self.stopping.is_set():
            return {"active": False}
        if do in ("state", "frame"):
            now = self._now()
            faces = now["faces"]
            out = {"active": True, "exclusive": False, "faces": len(faces) if now["n"] else None}
            if len(faces) == 1:
                out["box"] = [round(float(v), 3) for v in faces[0][:4]]
            if do == "frame" and now["frame"] is not None:
                out["jpeg"] = base64.b64encode(self.engine.jpeg(now["frame"])).decode("ascii")
            return out
        if do == "pose":
            return self.pose(msg.get("pose"), msg.get("final") is True)
        return {"error": "unknown request"}

    def pose(self, pose, final):
        if pose not in POSES:
            return {"status": "inconclusive", "operation": "enroll", "reason": "That isn't one of the poses."}
        if self.saved:
            return {"status": "match", "operation": "enroll", "pose": pose, "saved": True, "reason": "Already saved; nothing was taken again."}
        if pose != "front" and "front" not in self.features:
            return {"status": "inconclusive", "operation": "enroll", "pose": pose, "reason": "The front shot comes first."}
        taken, none, many, seen = [], 0, 0, self._now()["n"]
        end = self.clock() + POSE_SECONDS
        while len(taken) < POSE_FRAMES and self.clock() < end and not self.stopping.is_set():
            now = self._now()
            if now["n"] == seen or now["frame"] is None:
                self.sleep(0.03)
                continue
            seen = now["n"]
            self.asked = self.clock()
            if not now["faces"]:
                none += 1
            elif len(now["faces"]) > 1:
                many += 1
            else:
                taken.append(self.engine.feature(now["frame"], now["faces"][0]))
        counts = {"one_face_frames": len(taken), "no_face_frames": none, "multiple_face_frames": many}
        if self.stopping.is_set() and len(taken) < POSE_FRAMES:
            return {"status": "camera_unavailable", "operation": "enroll", "pose": pose, "reason": "The camera stopped.", **counts}
        if many and len(taken) < POSE_FRAMES:
            return {"status": "multiple_faces", "operation": "enroll", "pose": pose, "reason": "More than one face was visible.", **counts}
        if not taken:
            return {"status": "no_face", "operation": "enroll", "pose": pose, "reason": "No face was visible.", **counts}
        if len(taken) < POSE_FRAMES:
            return {"status": "inconclusive", "operation": "enroll", "pose": pose, "reason": "Too few clear frames; keep still and retry.", **counts}
        self.features[pose] = [list(map(float, f)) for f in taken]
        if final:
            front = mean(self.features["front"])
            # The front shot is the template's core. A turned pose joins it only if it is still clearly the same face.
            kept = list(self.features["front"])
            for name in POSES[1:]:
                if name in self.features and cosine(mean(self.features[name]), front) >= ALIKE:
                    kept += self.features[name]
            self.engine.save(unit(mean(kept)))
            self.saved = True
        return {"status": "match", "operation": "enroll", "pose": pose, "saved": self.saved,
                "reason": "Template saved; no frames were retained." if self.saved else "Pose kept in memory; nothing is saved yet.", **counts}


class Camera:
    """The real camera and the two models, through the proven helpers in verify.py."""

    def __init__(self, verify, root, profile, camera=0):
        import cv2
        import numpy as np

        self.cv2, self.np, self.verify = cv2, np, verify
        self.private, self.profile, self.camera = root / "private", profile, camera
        self.info = verify._model_info(root / "models", cv2, np)
        self.capture = verify._open_camera(cv2, camera)
        if self.capture is None:
            raise OSError(f"Could not open capture device /dev/video{camera}")
        self.detector, self.recognizer = verify._face_models(root / "models", cv2)
        self.guard = threading.Lock()            # the recogniser is used from the pose, the detector from the watcher

    def read(self):
        ok, frame = self.capture.read()
        return frame if ok and frame is not None else None

    def faces(self, frame):
        height, width = frame.shape[:2]
        self.detector.setInputSize((width, height))
        _, found = self.detector.detect(frame)
        # Each row keeps YuNet's own numbers after the four shares, for the recogniser to line the face up with.
        return [] if found is None else [[row[0] / width, row[1] / height, row[2] / width, row[3] / height, row] for row in found]

    def feature(self, frame, face):
        with self.guard:
            return self.recognizer.feature(self.recognizer.alignCrop(frame, face[4])).copy().flatten().tolist()

    def jpeg(self, frame):
        small = self.cv2.resize(frame, (320, 240))
        ok, data = self.cv2.imencode(".jpg", small, [self.cv2.IMWRITE_JPEG_QUALITY, 70])
        return data.tobytes() if ok else b""

    def save(self, template):
        """The same two files verify.py's own enrolment writes, with the same permissions; and his consent, since he chose this."""
        np, verify = self.np, self.verify
        profile_path, metadata_path = verify._profile_paths(self.private, self.profile)
        self.private.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.private, 0o700)
        with tempfile.NamedTemporaryFile(dir=self.private, delete=False) as tmp:
            np.save(tmp, np.asarray([template], dtype=np.float32))
            staged = Path(tmp.name)
            os.chmod(staged, 0o600)
        os.replace(staged, profile_path)
        metadata = {"profile": self.profile, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "consent": "he chose Learn my face on his PC", "template_shape": [1, len(template)],
                    "template_sha256": verify._sha256(profile_path), "models": self.info, "camera": f"/dev/video{self.camera}"}
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.private, delete=False) as tmp:
            json.dump(metadata, tmp, indent=2)
            tmp.write("\n")
            staged = Path(tmp.name)
            os.chmod(staged, 0o600)
        os.replace(staged, metadata_path)
        verify.set_camera_consent(self.private, True, "he chose Learn my face on his PC")

    def close(self):
        self.capture.release()


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_ticket(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        json.dump(value, tmp)
        staged = Path(tmp.name)
    os.chmod(staged, 0o600)
    os.replace(staged, path)


def serve(session, ticket):
    token = secrets.token_hex(16)

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            try:
                msg = json.loads(self.rfile.readline(4096) or b"{}")
                reply = session.handle(msg) if isinstance(msg, dict) and secrets.compare_digest(str(msg.get("token", "")), token) else {"error": "refused"}
            except Exception as exc:                       # one bad request never ends the preview
                reply = {"error": type(exc).__name__}
            try:
                self.wfile.write((json.dumps(reply) + "\n").encode())
            except OSError:
                pass

    class Server(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    server = Server(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True).start()
    write_ticket(ticket, {"port": server.server_address[1], "token": token, "pid": os.getpid()})
    try:
        session.watch()                                    # returns when stopped, idle too long, or the camera has gone
    finally:
        ticket.unlink(missing_ok=True)
        time.sleep(0.2)                                    # let the answer to "stop" leave
        server.shutdown()
        server.server_close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--profile", default="craig")
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--ticket", type=Path, required=True)
    parser.add_argument("--engine", type=Path, help="for tests only: a file with make(root, profile) instead of the camera")
    args = parser.parse_args(argv)
    try:
        if args.engine:
            engine = load(args.engine, "winston_face_test_engine").make(args.root, args.profile)
        else:
            engine = Camera(load(Path(__file__).with_name("verify.py"), "winston_face_verify_session"), args.root, args.profile, args.camera)
    except Exception as exc:                               # no camera, no models, no OpenCV: say so and go
        write_ticket(args.ticket, {"error": str(exc)[:200] or type(exc).__name__})
        return 1
    serve(Session(engine), args.ticket)
    return 0


if __name__ == "__main__":
    sys.exit(main())
