"""Choosing a voice: when the desk unit doesn't answer with its voices, Welcome and Settings say so and offer to try again."""
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("WINSTON_HOME", tempfile.mkdtemp(prefix="winston-voice-choice-"))
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "Winston"), str(ROOT / "core")]

from winston.transport import TransportError  # noqa: E402
from winston.worker import Worker  # noqa: E402

SIX = [{"id": f"voice-{n}", "name": name, "playable": True} for n, name in enumerate(("Concierge", "Sommelier", "Tailor", "Doctor", "Manager", "Cleaner"))]


class Refresh(unittest.TestCase):
    def worker(self, answer, code="connected", simulated=False):
        self.asked = []

        def request(message, timeout=None):
            self.asked.append(message["op"])
            if isinstance(answer, Exception):
                raise answer
            return answer
        w = SimpleNamespace(transport=SimpleNamespace(simulated=simulated, request=request), state={"code": code}, _lock=threading.RLock(),
                            _voice_status={"say": False, "preview": False, "catalog": [], "reason": "old"})
        for name in ("refresh_voices", "voice_status", "_ask_voices"):
            setattr(w, name, getattr(Worker, name).__get__(w))
        return w

    def test_try_again_asks_the_desk_unit_now_and_gets_the_voices(self):
        w = self.worker({"ok": True, "catalog": SIX, "preview": True, "reason": None})
        found = w.refresh_voices()
        self.assertEqual((self.asked, [v["name"] for v in found["catalog"]], found["preview"]), (["voice_status"], [v["name"] for v in SIX], True))

    def test_when_it_does_not_answer_there_are_no_voices_and_a_reason(self):
        for answer in (TransportError("no reply from the Pi"), {"ok": False, "error": "My voice isn't running"}, RuntimeError("line dropped")):
            found = self.worker(answer).refresh_voices()
            self.assertEqual(found["catalog"], [], answer)
            self.assertTrue(found["reason"], answer)

    def test_not_connected_asks_nothing_and_says_so(self):
        w = self.worker({"ok": True, "catalog": SIX, "preview": True}, code="reconnecting")
        self.assertEqual((w.refresh_voices()["catalog"], self.asked), ([], []))
        self.assertIn("not connected", w.refresh_voices()["reason"])


class Camera(unittest.TestCase):
    """Welcome's face step: the desk unit says whether its camera can be used and why not, and that reason reaches the page."""

    def worker(self, answer, code="connected"):
        def request(message, timeout=None):
            if isinstance(answer, Exception):
                raise answer
            return answer
        w = SimpleNamespace(transport=SimpleNamespace(simulated=False, request=request), state={"code": code}, _camera={"reached": False, "why": ""})
        for name in ("camera_status", "_ask_camera"):
            setattr(w, name, getattr(Worker, name).__get__(w))
        return w

    def test_the_reason_comes_from_the_desk_unit(self):
        said = self.worker({"ok": True, "pi_ready": False, "preview": False, "why": "no camera is plugged into this Pi"}).camera_status(ask=True)
        self.assertEqual((said["reached"], said["preview"], said["pi_ready"], said["why"]), (True, False, False, "no camera is plugged into this Pi"))

    def test_no_answer_is_said_as_cannot_reach_and_never_as_nothing(self):
        self.assertEqual(self.worker(TransportError("no reply"))  .camera_status(ask=True)["why"], "I can’t reach my camera just now.")
        self.assertEqual(self.worker({}, code="reconnecting").camera_status()["why"], "I can’t reach my camera just now.")
        old = self.worker(TransportError("unsupported operation")).camera_status(ask=True)
        self.assertEqual((old["reached"], old["why"]), (True, "My desk unit needs its update before I can use my camera here."))

    def test_the_desk_unit_looks_at_what_is_installed_without_opening_the_camera(self):
        sys.path.insert(0, str(ROOT / "pi"))
        import bench
        import winston_job_gate as gate
        import inspect
        self.assertEqual(inspect.getsource(bench.camera_ready), inspect.getsource(gate.camera_ready))      # the tester says the same as the gate
        root = Path(tempfile.mkdtemp(prefix="winston-face-"))
        self.assertEqual(gate.camera_ready([root]), (False, "the face program was never installed on this Pi"))
        (root / "verify.py").write_text("")
        self.assertEqual(gate.camera_ready([root])[1], "the face program on this Pi is the old one, from before Welcome could use it")
        (root / "session.py").write_text("")
        self.assertEqual(gate.camera_ready([root])[1], "the two face models are missing on this Pi")
        (root / "models").mkdir()
        for name in ("yunet.onnx", "sface.onnx"):
            (root / "models" / name).write_text("")
        self.assertEqual(gate.camera_ready([root])[1], "the camera tools (OpenCV) are not installed on this Pi")
        (root / ".venv" / "bin").mkdir(parents=True)
        (root / ".venv" / "bin" / "python").write_text("")
        self.assertEqual(gate.camera_ready([root], cameras=[]), (False, "no camera is plugged into this Pi"))
        self.assertEqual(gate.camera_ready(["/nowhere", root], cameras=["/dev/video0"]), (True, ""))
        state = Path(tempfile.mkdtemp(prefix="winston-gate-"))
        (state / "devices").mkdir()
        (state / "devices" / "pc.json").write_text('{"device": "pc", "roots": []}')
        answer = gate.Gate(state, "pc").handle({"op": "camera_status"})
        self.assertEqual((answer["ok"], answer["preview"], answer["enroll"]), (True, False, False))
        self.assertTrue(answer["why"])                    # always a reason when it can't

    def test_settings_lets_him_hear_a_voice_before_choosing_it(self):
        settings = (ROOT / "Winston" / "winston" / "ui" / "app.js").read_text(encoding="utf-8")
        self.assertIn('data-voice-listen="${id}">Listen</button>', settings)
        self.assertIn('await api("voice-stop", {})', settings, "a sample that is playing stops when another is pressed")
        self.assertIn('await api("voice-preview", { voice })', settings)
        self.assertIn("I can’t reach my speaker just now.", settings)
        self.assertIn('button.textContent = "Try again"', settings)
        asked = []

        def request(message, timeout=None):
            asked.append(message)
            return {"ok": True}
        w = SimpleNamespace(transport=SimpleNamespace(simulated=False, request=request), state={"code": "connected"})
        Worker.voice_request(w, "stop")
        Worker.voice_request(w, "preview", "voice-123")
        self.assertEqual(asked, [{"op": "voice_stop"}, {"op": "voice_preview", "voice": "voice-123"}], "one fixed short line, said by the desk unit")
        w.state["code"] = "reconnecting"
        with self.assertRaises(RuntimeError):
            Worker.voice_request(w, "preview", "voice-123")

    def test_welcome_says_why_the_face_step_is_missing_and_settings_can_reopen_it(self):
        page = (ROOT / "desk" / "Welcome UI" / "welcome.js").read_text(encoding="utf-8")
        self.assertIn("!can && cameraNote(() => steps.intro())", page)
        self.assertIn('location.search === "?face"', page)
        self.assertIn('location.href = "/#camera"', page)
        settings = (ROOT / "Winston" / "winston" / "ui" / "app.js").read_text(encoding="utf-8")
        self.assertIn("welcome.html?face#t=", settings)
        self.assertIn('id="learnFace"', (ROOT / "Winston" / "winston" / "ui" / "index.html").read_text(encoding="utf-8"))


class Pages(unittest.TestCase):
    """The words and the button are in the pages he sees. How the pages look is checked by screenshot."""

    def test_welcome_says_it_cannot_reach_the_voices_and_offers_try_again(self):
        page = (ROOT / "desk" / "Welcome UI" / "welcome.js").read_text(encoding="utf-8")
        flow = (ROOT / "desk" / "Welcome UI" / "welcome-flow.js").read_text(encoding="utf-8")
        self.assertIn("I can't reach my voices on the desk just now.", flow)
        self.assertIn('action("Try again"', page)
        self.assertIn("R.voice.again()", page)
        self.assertIn("unreached.hidden = !R.connected || R.caps.voices.length > 0", page)       # shown exactly when the list is empty
        self.assertIn('api("voice-refresh"', (ROOT / "desk" / "Welcome UI" / "welcome-runtime.js").read_text(encoding="utf-8"))

    def test_settings_lists_the_made_voices_or_says_why_not(self):
        page = (ROOT / "Winston" / "winston" / "ui" / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("Not connected yet", page)
        self.assertIn("I can’t reach my voices on the desk just now.", page)
        self.assertIn("data-voice-again", page)
        self.assertIn('if name == "voice-refresh":', (ROOT / "Winston" / "winston" / "server.py").read_text(encoding="utf-8"))

    def test_welcome_fits_a_small_window_on_a_scaled_display(self):
        css = (ROOT / "desk" / "Welcome UI" / "welcome.css").read_text(encoding="utf-8")
        self.assertIn("--u: max(min(100cqw / 1376, 100cqh / 768), 0.02rem);", css)       # 0.0625rem stopped it shrinking below 1376 x 768
        self.assertNotIn("0.0625rem", css)

    def test_settings_gets_the_made_voices_as_choices(self):
        from winston import preferences
        app = SimpleNamespace(worker=SimpleNamespace(voice_status=lambda: {"catalog": SIX}))
        self.assertEqual(preferences._voices(app), [(v["id"], v["name"]) for v in SIX])


if __name__ == "__main__":
    unittest.main()
