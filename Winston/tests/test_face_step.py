"""Welcome's face step, wired from the page to the camera on the desk unit, with a pretend camera.

The desk unit's part: one program holds the camera while the preview is open, takes the four poses from its own frames and
saves one template; the proven verifier does the fresh check with the camera to itself. The PC's part passes the picture to
the page and keeps nothing. Then the real page in Chrome: "You must be … Craige?", the preview with the mesh, the poses, and
"I recognise you."
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ["WINSTON_HOME"] = tempfile.mkdtemp(prefix="winston-face-step-")
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "Winston"), str(ROOT / "pi"), str(ROOT / "pi" / "briefing_arrival"), str(Path(__file__).parent)]

import face_fake_engine  # noqa: E402
import session as face_session  # noqa: E402
import winston_job_gate as gate_module  # noqa: E402
import unseen  # noqa: E402,F401 - nothing here is drawn on the real screen
from winston import browser as br  # noqa: E402
from winston.config import Config  # noqa: E402
from winston.server import App  # noqa: E402
from winston.transport import TransportError  # noqa: E402
from winston.worker import Worker  # noqa: E402


def face_root():
    """A desk unit with the face step installed, as the updater leaves it, and the pretend camera."""
    root = Path(tempfile.mkdtemp(prefix="winston-face-root-"))
    for name in ("verify.py", "session.py"):
        (root / name).write_bytes((ROOT / "pi" / "briefing_arrival" / name).read_bytes())
    (root / "models").mkdir()
    for name in ("yunet.onnx", "sface.onnx"):
        (root / "models" / name).write_text("")
    (root / ".venv" / "bin").mkdir(parents=True)
    (root / ".venv" / "bin" / "python").write_text("")
    return root


class Poses(unittest.TestCase):
    """The program that holds the camera, without a camera."""

    def session(self, **scene):
        self.root = Path(tempfile.mkdtemp(prefix="winston-face-session-"))
        (self.root / "scene.json").write_text(json.dumps({"faces": 1, **scene}))
        made = face_session.Session(face_fake_engine.Engine(self.root, "craig"))
        threading.Thread(target=made.watch, daemon=True).start()
        self.addCleanup(made.stopping.set)
        return made

    def scene(self, **scene):
        (self.root / "scene.json").write_text(json.dumps(scene))
        time.sleep(0.3)

    def test_four_poses_save_one_template_and_nothing_before_the_last(self):
        s = self.session()
        with patch.object(face_session, "POSE_SECONDS", 3):
            for pose in ("front", "left", "right"):
                done = s.handle({"do": "pose", "pose": pose})
                self.assertEqual((done["status"], done["saved"]), ("match", False), pose)
                self.assertFalse((self.root / "private").exists(), "nothing is saved until the last pose")
            last = s.handle({"do": "pose", "pose": "up", "final": True})
        self.assertEqual((last["status"], last["saved"]), ("match", True))
        self.assertIn("no frames were retained", last["reason"])
        kept = sorted(p.name for p in (self.root / "private").iterdir())
        self.assertEqual(kept, ["camera-consent.json", "craig.npy"], "one template and his choice; never a picture")
        again = s.handle({"do": "pose", "pose": "front"})
        self.assertIn("nothing was taken again", again["reason"])

    def test_the_preview_reports_one_face_and_where_for_the_mesh(self):
        s = self.session()
        time.sleep(0.4)
        now = s.handle({"do": "frame"})
        self.assertEqual((now["active"], now["faces"], now["box"]), (True, 1, face_fake_engine.BOX))
        self.assertTrue(now["jpeg"])
        self.assertNotIn("jpeg", s.handle({"do": "state"}))

    def test_what_can_go_wrong_with_a_pose(self):
        with patch.object(face_session, "POSE_SECONDS", 1):
            self.assertEqual(self.session(faces=0).handle({"do": "pose", "pose": "front"})["status"], "no_face")
            self.assertEqual(self.session(faces=2).handle({"do": "pose", "pose": "front"})["status"], "multiple_faces")
            self.assertEqual(self.session(unplugged=True).handle({"do": "pose", "pose": "front"})["status"], "no_face")
            s = self.session()
            self.assertEqual(s.handle({"do": "pose", "pose": "left"})["reason"], "The front shot comes first.")
            self.assertEqual(s.handle({"do": "pose", "pose": "sideways"})["status"], "inconclusive")

    def test_someone_else_in_a_later_pose_never_gets_into_the_template(self):
        s = self.session()
        with patch.object(face_session, "POSE_SECONDS", 3):
            s.handle({"do": "pose", "pose": "front"})
            self.scene(faces=1, alike=0.1)                # a different face for the turned poses
            s.handle({"do": "pose", "pose": "left"})
            self.scene(faces=1, alike=1.0)
            s.handle({"do": "pose", "pose": "up", "final": True})
        template = json.loads((self.root / "private" / "craig.npy").read_text())["template"]
        self.assertGreater(face_session.cosine(template, [1, 0, 0, 0]), 0.99)

    def test_it_lets_go_of_the_camera_when_told_and_when_nobody_asks(self):
        s = self.session()
        self.assertEqual(s.handle({"do": "stop"}), {"active": False})
        time.sleep(0.4)
        self.assertEqual((self.root / "closed").read_text(), "released")
        with patch.object(face_session, "IDLE_SECONDS", 0.3):
            self.session()
            time.sleep(1.0)
            self.assertTrue((self.root / "closed").exists(), "a preview nobody is watching closes itself")


class DeskUnit(unittest.TestCase):
    """The job gate, with the real camera program started beside it and the pretend camera inside that."""

    def setUp(self):
        self.root = face_root()
        state = Path(tempfile.mkdtemp(prefix="winston-face-gate-")) / "jobs"
        state.mkdir()
        env = patch.dict(os.environ, {"WINSTON_FACE_ROOT": str(self.root), "WINSTON_FACE_PYTHON": sys.executable,
                                      "WINSTON_FACE_ENGINE": str(Path(__file__).with_name("face_fake_engine.py"))})
        env.start()
        self.addCleanup(env.stop)
        self.gate = gate_module.Gate(state, "pc")
        self.addCleanup(lambda: self.gate.handle({"op": "camera_preview_stop"}))
        ready = patch.object(gate_module, "camera_ready", lambda roots, cameras=None: (True, ""))      # there is no /dev/video0 here
        ready.start()
        self.addCleanup(ready.stop)

    def test_the_desk_unit_says_when_welcome_can_use_the_camera(self):
        said = self.gate.handle({"op": "camera_status"})
        self.assertEqual((said["pi_ready"], said["preview"], said["preview_transport"], said["enroll"], said["verify"]), (True, True, "private_link", True, True))
        with patch.object(gate_module, "camera_ready", lambda roots, cameras=None: (False, "no camera is plugged into this Pi")):
            said = self.gate.handle({"op": "camera_status"})
            self.assertEqual((said["preview"], said["preview_transport"], said["why"]), (False, None, "no camera is plugged into this Pi"))
            refused = self.gate.handle({"op": "camera_preview_start"})
            self.assertEqual((refused["ok"], refused["error"]), (False, "My camera can't be used yet: no camera is plugged into this Pi"))

    def test_preview_poses_and_the_fresh_check(self):
        g = self.gate
        self.assertEqual(g.handle({"op": "face_enroll", "consent": True, "pose": "front"})["status"], "camera_unavailable", "no face is learned with the preview closed")
        self.assertEqual(g.handle({"op": "camera_preview_state"}), {"ok": True, "active": False})
        started = g.handle({"op": "camera_preview_start"})
        self.assertEqual((started["active"], started["transport"]), (True, "private_link"))
        self.assertEqual((self.root / "private" / "session.json").stat().st_mode & 0o077 if os.name == "posix" else 0, 0)
        time.sleep(0.5)
        frame = g.handle({"op": "camera_preview_frame"})
        self.assertEqual((frame["active"], frame["faces"], frame["box"]), (True, 1, face_fake_engine.BOX))
        self.assertTrue(frame["jpeg"])
        self.assertEqual(g.handle({"op": "camera_preview_start"})["active"], True, "opening it twice keeps the one preview")
        for bad in ({"pose": "front"}, {"consent": "yes", "pose": "front"}, {"consent": True, "pose": "profile"}):
            self.assertFalse(g.handle({"op": "face_enroll", **bad})["ok"], bad)
        for pose in ("front", "left", "right"):
            done = g.handle({"op": "face_enroll", "consent": True, "pose": pose})
            self.assertEqual((done["status"], done["saved"]), ("match", False), pose)
        last = g.handle({"op": "face_enroll", "consent": True, "pose": "up"})
        self.assertEqual((last["status"], last["saved"]), ("match", True))
        self.assertTrue((self.root / "private" / "craig.npy").is_file())
        self.assertFalse(any(p.suffix in (".jpg", ".jpeg", ".png") for p in self.root.rglob("*")), "no picture is ever written")
        # the fresh check: the preview lets go of the camera first, then the proven verifier runs alone
        asked = []

        def verifier(root, profile):
            asked.append(((root / "closed").exists(), (root / "private" / "session.json").exists(), profile))
            return {"status": "match", "operation": "verify", "reason": "ok", "similarity_median": 0.79, "camera": "/dev/video0"}
        with patch.object(g, "_verify", verifier):
            checked = g.handle({"op": "face_verify"})
        self.assertEqual(asked, [(True, False, "craig")])
        self.assertEqual(checked, {"ok": True, "status": "match", "operation": "verify", "reason": "ok"}, "only the outcome goes to the PC")
        self.assertEqual(g.handle({"op": "camera_preview_state"}), {"ok": True, "active": False})

    def test_every_outcome_of_the_check_reaches_the_pc_as_it_is(self):
        for status in ("no_match", "no_face", "multiple_faces", "inconclusive", "not_enrolled", "camera_unavailable"):
            with patch.object(self.gate, "_verify", lambda root, profile: {"status": status, "operation": "verify", "reason": "why"}):
                self.assertEqual(self.gate.handle({"op": "face_verify"})["status"], status)

    def test_a_verifier_that_does_not_finish_is_a_camera_that_cannot_be_used(self):
        with patch.object(gate_module.subprocess, "run", side_effect=gate_module.subprocess.TimeoutExpired("verify", 25)):
            self.assertEqual(self.gate.handle({"op": "face_verify"})["status"], "camera_unavailable")
        said = SimpleNamespace(stdout=json.dumps({"status": "no_match", "reason": "x", "operation": "verify"}))
        with patch.object(gate_module.subprocess, "run", return_value=said) as ran:
            self.assertEqual(self.gate.handle({"op": "face_verify"})["status"], "no_match")
        command = ran.call_args[0][0]
        self.assertEqual(command[1:7], [str(self.root / "verify.py"), "verify", "--profile", "craig", "--purpose", "authorized_retest"])

    def test_no_camera_and_two_faces(self):
        (self.root / "no-camera").write_text("")
        started = self.gate.handle({"op": "camera_preview_start"})
        self.assertEqual((started["active"], started["status"]), (False, "camera_unavailable"))
        self.assertFalse((self.root / "private" / "session.json").exists())
        (self.root / "no-camera").unlink()
        (self.root / "scene.json").write_text('{"faces": 2}')
        self.gate.handle({"op": "camera_preview_start"})
        time.sleep(0.5)
        self.assertEqual(self.gate.handle({"op": "camera_preview_state"})["faces"], 2)
        self.assertNotIn("box", self.gate.handle({"op": "camera_preview_state"}))
        self.assertEqual(self.gate.handle({"op": "face_enroll", "consent": True, "pose": "front"})["status"], "multiple_faces")

    def test_a_slow_or_dead_camera_program_is_not_waited_on_for_ever(self):
        self.gate.handle({"op": "camera_preview_start"})
        ticket = self.root / "private" / "session.json"
        real = json.loads(ticket.read_text())
        ticket.write_text(json.dumps({**real, "token": "wrong"}))
        self.assertEqual(self.gate.handle({"op": "camera_preview_state"}), {"ok": True, "active": False}, "a wrong ticket gets nothing")
        ticket.write_text(json.dumps(real))
        self.gate.handle({"op": "camera_preview_stop"})
        ticket.write_text(json.dumps({"port": 9, "token": "gone", "pid": 1}))          # left behind by a program that died
        self.assertEqual(self.gate.handle({"op": "camera_preview_stop"}), {"ok": True, "active": False})
        self.assertFalse(ticket.exists())

    def test_only_the_paired_pc_can_reach_the_camera(self):
        for name in ("whatsapp_dialogue.py", "winston_whatsapp.py", "winston_talk.py", "winston_jobs.py", "winston_phone.py"):
            text = (ROOT / "pi" / name).read_text(encoding="utf-8")
            for word in ("face_enroll", "face_verify", "camera_preview", "session.py"):
                self.assertNotIn(word, text, f"{name} must have no way to the camera")


class Bridge:
    """His PC's line to the desk unit, straight into the gate."""
    simulated = False

    def __init__(self, gate):
        self.gate, self.asked = gate, []

    def request(self, msg, timeout=40):
        self.asked.append(msg["op"])
        reply = self.gate.handle(dict(msg))
        if not reply.get("ok"):
            raise TransportError(reply.get("error", "Pi rejected the request"))
        return reply


class HisPc(unittest.TestCase):
    def app(self, reply=None, code="connected"):
        asked = []

        def request(msg, timeout=40):
            asked.append(msg)
            if isinstance(reply, Exception):
                raise reply
            return reply(msg) if callable(reply) else reply
        cfg = Config()
        app = App(cfg, Worker(cfg))
        app.worker.transport = SimpleNamespace(simulated=False, request=request)
        app.worker.state.update(code=code)
        return app, asked

    def test_the_page_gets_frames_and_only_what_it_needs(self):
        app, asked = self.app({"ok": True, "active": True, "transport": "private_link"})
        self.assertEqual(app.action("camera-preview-start", {}), {"frames": True, "transport": "private_link"})
        app, asked = self.app({"ok": True, "active": True, "faces": 1, "box": [0.1, 0.2, 0.3, 0.4], "jpeg": "AAAA", "exclusive": False, "rid": "x"})
        self.assertEqual(app.action("camera-preview-frame", {}), {"active": True, "faces": 1, "exclusive": False, "box": [0.1, 0.2, 0.3, 0.4], "jpeg": "AAAA"})
        self.assertNotIn("jpeg", app.action("camera-preview-state", {}))
        self.assertEqual([m["op"] for m in asked], ["camera_preview_frame", "camera_preview_state"])

    def test_learning_needs_his_yes_and_a_pose(self):
        app, asked = self.app({"ok": True, "status": "match", "operation": "enroll", "pose": "up", "saved": True, "reason": "saved", "one_face_frames": 4})
        for bad in ({}, {"consent": True, "purpose": "enrollment", "pose": "selfie"}, {"consent": True, "purpose": "greeting", "pose": "front"},
                    {"consent": "true", "purpose": "enrollment", "pose": "front"}):
            with self.assertRaises(ValueError, msg=bad):
                app.action("face-enroll", bad)
        self.assertEqual(asked, [])
        done = app.action("face-enroll", {"consent": True, "purpose": "enrollment", "pose": "up"})
        self.assertEqual(done, {"status": "match", "operation": "enroll", "pose": "up", "saved": True, "reason": "saved"})
        self.assertEqual({k: asked[0][k] for k in ("op", "consent", "pose")}, {"op": "face_enroll", "consent": True, "pose": "up"})
        self.assertEqual(app.FACE_POSES, gate_module.FACE_POSES)
        self.assertEqual(app.FACE_POSES, face_session.POSES)
        flow = (ROOT / "desk" / "Welcome UI" / "welcome-flow.js").read_text(encoding="utf-8")
        self.assertEqual(["front", *__import__("re").findall(r'\{ id: "(\w+)", title:', flow)], list(app.FACE_POSES), "the page asks for the same poses")

    def test_when_the_desk_unit_cannot_be_asked_he_is_told_plainly(self):
        app, _ = self.app({"ok": True}, code="reconnecting")
        with self.assertRaisesRegex(RuntimeError, "can’t reach my camera"):
            app.action("camera-preview-start", {})
        app, _ = self.app(TransportError("unsupported operation"))
        with self.assertRaisesRegex(RuntimeError, "needs its update"):
            app.action("face-verify", {})
        app, _ = self.app(TransportError("My camera can't be used yet: no camera is plugged into this Pi"))
        with self.assertRaisesRegex(RuntimeError, "no camera is plugged in"):
            app.action("camera-preview-start", {})
        app, _ = self.app({"ok": True, "active": False, "status": "camera_unavailable"})
        with self.assertRaisesRegex(RuntimeError, "couldn’t open my camera"):
            app.action("camera-preview-start", {})
        self.assertEqual(app.action("camera-preview-stop", {}), {"active": False})
        slow, _ = self.app(TransportError("Pi did not answer in time"))
        self.assertEqual(slow.action("camera-preview-stop", {}), {"active": False}, "closing never fails; the preview closes itself")
        with self.assertRaises(RuntimeError):
            slow.action("face-verify", {})

    def test_status_tells_welcome_the_camera_is_there(self):
        app, _ = self.app({"ok": True, "pi_ready": True, "preview": True, "preview_transport": "private_link", "enroll": True, "verify": True, "why": ""})
        said = app.action("camera-refresh", {})
        self.assertEqual((said["preview"], said["preview_transport"], said["enroll"], said["verify"], said["pi_ready"]), (True, "private_link", True, True, True))
        self.assertEqual(app.status()["welcome_runtime"]["camera"]["preview"], True)


def chrome_here():
    try:
        return bool(br.chrome_path())
    except Exception:
        import shutil
        return bool(shutil.which("google-chrome"))


@unittest.skipUnless(chrome_here(), "Chrome isn't installed")
class ThePage(unittest.TestCase):
    """Welcome in Chrome, from "You must be … Craige?" to "I recognise you.", against the gate and the pretend camera."""

    def test_you_must_be_craige_to_i_recognise_you(self):
        from playwright.sync_api import sync_playwright
        root = face_root()
        state = Path(tempfile.mkdtemp(prefix="winston-face-page-")) / "jobs"
        state.mkdir()
        with patch.dict(os.environ, {"WINSTON_FACE_ROOT": str(root), "WINSTON_FACE_PYTHON": sys.executable,
                                     "WINSTON_FACE_ENGINE": str(Path(__file__).with_name("face_fake_engine.py"))}), \
                patch.object(gate_module, "camera_ready", lambda roots, cameras=None: (True, "")):
            gate = gate_module.Gate(state, "pc")
            verified = []

            def verifier(where, profile):
                verified.append((where / "private" / f"{profile}.npy").is_file() and not (where / "private" / "session.json").exists())
                return {"status": "match", "operation": "verify", "reason": "ok"}
            gate._verify = verifier
            cfg = Config()
            cfg.set("mode", "pi")
            cfg.set("welcome_settings", {"name": "Craige"})
            app = App(cfg, Worker(cfg))
            app.worker.state.update(code="connected", label="Connected")
            bridge = app.worker.transport = Bridge(gate)
            app.worker._ask_camera(bridge)
            app.action("welcome-progress", {"stage": "intro", "settings": {"personality": {"id": "butler"}}})
            port = app.serve()
            with sync_playwright() as play:
                chrome = play.chromium.launch(channel="chrome")
                try:
                    page = chrome.new_page(viewport={"width": 1280, "height": 650})
                    errors = []
                    page.on("pageerror", lambda e: errors.append(str(e)))
                    page.goto(f"http://127.0.0.1:{port}/Welcome%20UI/welcome.html#t={app.token}")
                    page.wait_for_selector("text=You must be", timeout=15000)
                    self.assertIn("Craige", page.inner_text("#title"))
                    page.get_by_role("button", name="Open camera preview", exact=True).click()
                    page.get_by_role("button", name="Open the preview", exact=True).click()
                    page.wait_for_selector('#feedImage[src^="data:image/jpeg;base64,"]', timeout=15000)
                    page.wait_for_selector(".readout[data-phase=found]", timeout=8000)
                    self.assertTrue(page.is_visible("canvas.mesh"), "the mesh is over his face in the live picture")
                    self.assertEqual(page.get_attribute(".readout", "data-phase"), "found")
                    self.assertFalse((root / "private" / "craig.npy").exists(), "opening the preview saves nothing")
                    page.get_by_role("button", name="Learn my face", exact=True).click()
                    page.wait_for_selector(".readout[data-phase=learning]", timeout=8000)
                    page.wait_for_selector("text=Turn a little to your left", timeout=30000)
                    self.assertTrue(page.is_visible("canvas.mesh"), "and stays on while he turns")
                    page.wait_for_selector("text=I recognise you.", timeout=60000)
                    self.assertEqual(errors, [])
                finally:
                    chrome.close()
                    app.server.shutdown()
                    gate.handle({"op": "camera_preview_stop"})
        self.assertEqual(verified, [True], "one fresh check, after the face was saved and the preview had let go of the camera")
        self.assertEqual([op for op in bridge.asked if op == "face_enroll"], ["face_enroll"] * 4)
        self.assertTrue((root / "closed").exists())


if __name__ == "__main__":
    unittest.main(verbosity=1)
