"""The Pi updater against a stand-in Pi: a folder tree, a pretend systemctl and a real health address.

The part that runs on the Pi needs Linux, so on Windows only the laptop's half is tested.
"""
from __future__ import annotations

import http.server
import io
import json
import os
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "pi"), str(ROOT / "Winston" / "tools")]
import update_pi  # noqa: E402

SYSTEMCTL = """#!/bin/sh
echo "$@" >> "{log}"
last=""; for a in "$@"; do last="$a"; done
case "$1" in is-active) test ! -e "{down}/$last";; *) test ! -e "{breaks}/$last" || touch "{down}/$last";; esac
"""


class Laptop(unittest.TestCase):
    def test_the_bundle_is_what_is_committed(self):
        version, data = update_pi.bundle("HEAD")
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            names = set(tar.getnames())
            manifest = json.loads(tar.extractfile("manifest.json").read())
            self.assertNotIn(b"\r\n", tar.extractfile("winston_whatsapp.py").read())
        self.assertEqual(names, {*update_pi.FILES, "manifest.json"})
        self.assertEqual(manifest["version"], version)

    def test_finding_the_pi(self):
        def peers(online):
            return {"Peer": {"a": {"HostName": "minion", "Online": True, "TailscaleIPs": ["100.1.1.1"]},
                             "b": {"HostName": "winston-whatsapp", "Online": online, "TailscaleIPs": ["fd7a::1", "100.2.2.2"]}}}
        self.assertEqual(update_pi.tailscale_address(peers(True)), "100.2.2.2")
        self.assertEqual(update_pi.tailscale_address(peers(False)), "")

    def test_when_the_pi_is_off_nothing_is_sent(self):
        with patch.object(update_pi, "find_pi", return_value=""), patch.object(update_pi, "ssh") as ssh:
            self.assertEqual(update_pi.main([]), 1)
        ssh.assert_not_called()

    def test_check_never_installs(self):
        with patch.object(update_pi, "find_pi", return_value="pi"), patch.object(update_pi, "ssh", return_value=0) as ssh, \
                patch.object(update_pi, "bundle", return_value=("ab" * 20, b"")), patch.object(update_pi, "voice_files", return_value={}), \
                patch.object(update_pi, "face_files", return_value={}), patch.object(update_pi, "piper_files", return_value={}):
            self.assertEqual(update_pi.main(["--check"]), 0)
        self.assertFalse([c for c in ssh.call_args_list if "sudo" in c.args[1]])

    def test_pipers_voice_is_fetched_once_and_must_stay_the_same_file(self):
        """Piper stands in when Winston's own voice is out. Her voice file has no recorded fingerprint, so the first copy is remembered."""
        with tempfile.TemporaryDirectory() as folder:
            kept, asked = Path(folder), []
            voice, about = b"v" * 20_000_001, json.dumps({"audio": {"sample_rate": 22050}}).encode()

            def fetch(source):
                asked.append(source)
                return about if source.endswith(".json") else voice
            got = update_pi.piper_files(kept, fetch)
            self.assertEqual((set(got), len(asked)), ({"piper-voice.onnx", "piper-voice.onnx.json"}, 2))
            self.assertEqual((update_pi.piper_files(kept, fetch) == got, len(asked)), (True, 2))        # kept: nothing is fetched twice
            (kept / "piper-voice.onnx").write_bytes(b"x" * 20_000_001)                                  # the kept copy was changed
            voice = b"w" * 20_000_001                                                                    # and what is offered now is another file
            self.assertEqual(update_pi.piper_files(kept, fetch), {})
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(update_pi.piper_files(Path(folder), lambda source: b"<html>not found</html>"), {})
            wrong = lambda source: json.dumps({"audio": {"sample_rate": 16000}}).encode() if source.endswith(".json") else b"v" * 20_000_001
            self.assertEqual(update_pi.piper_files(Path(folder), wrong), {})

    def test_the_face_models_only_go_when_they_are_the_proven_files(self):
        import hashlib
        kept = Path(tempfile.mkdtemp(prefix="winston-face-kept-"))
        good = {"face-yunet.onnx": b"yunet", "face-sface.onnx": b"sface"}
        named = {name: ("https://example.invalid/" + name, hashlib.sha256(data).hexdigest()) for name, data in good.items()}
        fetched = []

        def fetch(url, timeout=None):
            fetched.append(url)
            return io.BytesIO(good[url.rsplit("/", 1)[1]])
        with patch.object(update_pi, "FACE", named), patch.object(update_pi.urllib.request, "urlopen", fetch):
            self.assertEqual(update_pi.face_files(kept), good)
            self.assertEqual(update_pi.face_files(kept), good)
            self.assertEqual(len(fetched), 2, "fetched once, then kept on the laptop")
            (kept / "face-sface.onnx").write_bytes(b"tampered")
            with patch.object(update_pi.urllib.request, "urlopen", lambda url, timeout=None: io.BytesIO(b"not the model")):
                self.assertEqual(update_pi.face_files(kept), {}, "a file with the wrong fingerprint is never sent")
        self.assertEqual({d for _u, d in update_pi.FACE.values()}, {
            "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4", "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"},
            "the fingerprints recorded when the face check was proven on 7 December")
        self.assertTrue({"face_verify.py", "face_session.py", "requirements-face.txt"} <= set(update_pi.FILES))


@unittest.skipUnless(os.name == "posix", "the Pi's half needs Linux")
class Pi(unittest.TestCase):
    def setUp(self):
        import update_winston
        self.module = update_winston
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.root, self.stage = base / "pi", base / "stage"
        self.down, self.breaks, self.log = base / "down", base / "breaks", base / "log"
        for folder in (self.stage, self.down, self.breaks, self.root / "usr/local/lib/winston", self.root / "etc/winston",
                       self.root / "var/lib/winston/jobs/devices", self.root / "opt/winston/whatsapp/old1/packages/twilio/http"):
            folder.mkdir(parents=True)
        for name in ("__init__.py", "http/__init__.py"):
            (self.root / "opt/winston/whatsapp/old1/packages/twilio" / name).write_text("")
        (self.root / "opt/winston/whatsapp/old1/packages/twilio/http/http_client.py").write_text(
            "class TwilioHttpClient:\n    def __init__(self, timeout=None): pass\n")
        for name, path in update_pi.FILES.items():
            data = (ROOT / path).read_bytes()
            (self.stage / name).write_bytes(data if name.endswith(".png") else data.replace(b"\r\n", b"\n"))
        self.seal()
        self.tools = self.root / "usr/local/lib/winston"
        for name in ("winston-job-gate", "winston-touch"):
            (self.tools / name).write_text("old " + name)
            (self.tools / name).chmod(0o755)
        self.app = self.root / "opt/winston/whatsapp"
        (self.app / "old1/winston_whatsapp.py").write_text("old gateway")
        (self.app / "current").symlink_to(self.app / "old1")
        self.env = self.root / "etc/winston/whatsapp.env"
        self.env.write_text("WINSTON_WINDOWS_DEVICE=win-1\nWINSTON_WHATSAPP_ROOT=craig-documents\n")
        (self.root / "var/lib/winston/jobs/devices/win-1.json").write_text(json.dumps({"roots": ["craig-documents", "local-disk-c"]}))
        control = base / "systemctl"
        control.write_text(SYSTEMCTL.format(log=self.log, down=self.down, breaks=self.breaks))
        control.chmod(0o755)
        self.answer = b"ok"
        test = self

        class Health(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(test.answer)

            def log_message(self, *_):
                pass
        server = http.server.HTTPServer(("127.0.0.1", 0), Health)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.said = []
        self.updater = update_winston.Updater(self.stage, self.root, str(control), f"http://127.0.0.1:{server.server_port}/",
                                              patience=2, say=self.said.append)

    def seal(self):
        self.stage.joinpath("manifest.json").write_text(json.dumps({"version": "f" * 40, "files": {
            n: self.module.sha(self.stage / n) for n in update_pi.FILES}}))

    def state(self):
        return {"gate": (self.tools / "winston-job-gate").read_text(), "touch": (self.tools / "winston-touch").read_text(),
                "jobs": (self.tools / "winston_jobs.py").exists(), "current": (self.app / "current").resolve().name,
                "env": self.env.read_text()}

    def test_the_fetcher_is_put_in_place_and_the_version_is_known(self):
        installed = self.root / "var/lib/winston-update/installed.json"
        self.updater.apply("local-disk-c")
        place = self.root / "usr/local/lib/winston-update"
        self.assertEqual({p.name for p in place.iterdir()}, set(self.module.FETCHER))
        for unit in self.module.FETCHER_UNITS:
            self.assertTrue((self.root / "etc/systemd/system" / unit).is_file())
        self.assertIn("enable --now winston-update.path", self.log.read_text())
        command = self.root / "usr/local/sbin/winston-update"
        self.assertEqual(command.stat().st_mode & 0o777, 0o755)
        self.assertTrue((self.root / "var/lib/winston/jobs/release").is_dir())
        self.assertEqual(json.loads(installed.read_text())["version"], "f" * 12)
        self.assertNotIn("signed updates", self.updater._around())
        self.updater.rollback()
        self.assertEqual(json.loads(installed.read_text()), {})

    def test_update_then_nothing_left_to_do_then_back(self):
        before = self.state()
        self.updater.apply("local-disk-c")
        after = self.state()
        self.assertIn("_forget_old_events", after["gate"])
        self.assertEqual((self.tools / "winston-job-gate").stat().st_mode & 0o777, 0o755)
        self.assertTrue(after["jobs"] and after["current"] != "old1")
        self.assertTrue((self.app / "current/packages/twilio/__init__.py").is_file())
        self.assertIn("SEARCH_TOOL=filepath_search\nWINSTON_WHATSAPP_SEARCH_ROOT=local-disk-c", after["env"])
        self.assertIn("restart winston-whatsapp.service", self.log.read_text())
        self.updater.apply("local-disk-c")
        self.assertIn("already has this version", self.said[-1])
        self.updater.rollback()
        self.assertEqual(self.state(), before)
        with self.assertRaises(self.module.UpdateProblem):
            self.updater.rollback()

    def test_the_gates_own_modules_go_beside_the_real_file(self):
        """On his Pi the gate is a link into another folder, and Python looks there."""
        real = self.root / "opt/winston/development/touch-event"
        real.mkdir(parents=True)
        (self.tools / "winston-job-gate").rename(real / "winston_job_gate.py")
        (self.tools / "winston-job-gate").symlink_to(real / "winston_job_gate.py")
        (real / "winston_jobs.py").write_text("old jobs")
        self.updater.apply()
        self.assertIn("submit_email", (real / "winston_jobs.py").read_text())
        for name in ("winston_phone.py", "winston_voiceid.py", "passkey.py", "asks.py"):
            self.assertTrue((real / name).is_file(), name)
        self.assertTrue((self.tools / "winston-job-gate").is_symlink())
        self.updater.rollback()
        self.assertEqual((real / "winston_jobs.py").read_text(), "old jobs")
        self.assertFalse((real / "winston_phone.py").exists())

    def test_a_strict_umask_shuts_nobody_out_and_is_put_right(self):
        old = os.umask(0o077)
        self.addCleanup(os.umask, old)
        self.updater.apply()
        updater = self.updater
        folder = updater.drop_in.parent
        self.assertEqual(folder.stat().st_mode & 0o777, 0o755)
        self.assertNotIn("phone page", updater._around())
        os.chmod(folder, 0o700)                    # as it is on his Pi now
        self.assertIn("phone page", updater._around())
        real = Path.is_file

        def refused(path, **more):
            if path == updater.drop_in:
                raise PermissionError(13, "Permission denied")
            return real(path, **more)
        with patch.object(Path, "is_file", refused):
            self.assertIn("phone page", updater._around(), "the look beforehand goes on without being let in")
        time.sleep(1.1)                            # backups are named by the second
        updater.apply()
        self.assertEqual(folder.stat().st_mode & 0o777, 0o755)

    def test_the_phone_page_gets_its_folder_and_its_permission(self):
        self.updater.apply()
        self.assertTrue((self.root / "var/lib/winston/jobs/phone").is_dir())
        self.assertIn("/var/lib/winston/jobs/phone", self.updater.drop_in.read_text())
        self.assertIn("daemon-reload", self.log.read_text())
        self.assertTrue((self.app / "current/phone.html").is_file())
        self.updater.rollback()
        self.assertFalse(self.updater.drop_in.exists())

    def test_whatsapp_that_does_not_answer_is_undone(self):
        before, self.answer = self.state(), b"message loop stalled"
        with self.assertRaises(self.module.UpdateProblem) as told:
            self.updater.apply("local-disk-c")
        self.assertIn("undone", str(told.exception))
        self.assertEqual(self.state(), before)

    def test_a_touch_service_that_stops_is_undone(self):
        before = self.state()
        (self.breaks / "winston-touch.service").touch()
        with self.assertRaises(self.module.UpdateProblem):
            self.updater.apply()
        self.assertEqual(self.state(), before)

    def test_a_service_that_was_off_stays_off(self):
        (self.down / "winston-whatsapp.service").touch()
        self.answer = b"no"
        self.updater.apply()
        self.assertNotIn("restart winston-whatsapp.service", self.log.read_text())

    def test_damaged_or_broken_files_change_nothing(self):
        before = self.state()
        (self.stage / "winston_touch.py").write_text("changed on the way")
        with self.assertRaises(self.module.UpdateProblem):
            self.updater.apply()
        self.seal()
        with self.assertRaises(self.module.UpdateProblem) as told:
            self.updater.apply()
        self.assertIn("has a fault", str(told.exception))
        (self.stage / "winston_touch.py").write_bytes((ROOT / "pi/winston_touch.py").read_bytes())
        self.stage.joinpath("winston_whatsapp.py").write_text("import nothing_like_this\n")
        self.seal()
        with self.assertRaises(self.module.UpdateProblem) as told:
            self.updater.apply()
        self.assertIn("doesn't load", str(told.exception))
        self.assertEqual(self.state(), before)

    def test_the_face_step_is_put_in_place_and_his_template_is_kept(self):
        import hashlib
        face = self.root / "var/lib/winston/face"
        self.updater.apply()
        self.assertFalse(face.exists())
        self.assertTrue(any("face models didn't come along" in line for line in self.said), "without the models it waits, and says so")
        self.assertTrue((self.tools / "winston-job-gate").read_text() != "old winston-job-gate", "and the rest of the update still went on")
        # the models arrive (here: stand-ins with their own fingerprints), and the camera tools start
        models = {"face-yunet.onnx": b"yunet stand-in", "face-sface.onnx": b"sface stand-in"}
        for name, data in models.items():
            (self.stage / name).write_bytes(data)
        named = {staged: (name, hashlib.sha256(models[staged]).hexdigest()) for staged, (name, _digest) in self.module.FACE_MODELS.items()}
        time.sleep(1.1)                                             # each update keeps its backup under the second it ran
        (face / "private").mkdir(parents=True)                      # he had learned his face before this update
        (face / "private" / "craig.npy").write_text("his template")
        with patch.object(self.module, "FACE_MODELS", named), patch.object(self.updater, "_face_tools", lambda python, where: True):
            self.updater.apply()
            self.assertIn("Installed the face step", self.said)
            self.assertEqual({p.name for p in face.iterdir()}, {"verify.py", "session.py", "models", ".venv", "private", "version"})
            self.assertEqual((face / "session.py").read_bytes(), (self.stage / "face_session.py").read_bytes())
            self.assertEqual(sorted(p.name for p in (face / "models").iterdir()), ["sface.onnx", "yunet.onnx"])
            self.assertTrue((face / ".venv" / "bin" / "python").exists())
            self.assertEqual((face / "private" / "craig.npy").read_text(), "his template")
            self.assertEqual((face / "private").stat().st_mode & 0o777, 0o700)
            self.assertEqual((face.stat().st_mode & 0o777, (face / "verify.py").stat().st_mode & 0o777), (0o755, 0o644))
            time.sleep(1.1)
            self.updater.apply()
            self.assertIn("already has this version", self.said[-1])
            sys.path.insert(0, str(ROOT / "pi"))
            import winston_job_gate as gate
            self.assertEqual(gate.camera_ready([face], cameras=["/dev/video0"]), (True, ""), "and the gate finds it ready")
        # camera tools that don't start leave Welcome waiting, and nothing else undone
        (face / "version").write_text("older")
        time.sleep(1.1)
        with patch.object(self.module, "FACE_MODELS", named), patch.object(self.updater, "_face_tools", lambda python, where: False), \
                patch.object(self.module.subprocess, "run", wraps=self.module.subprocess.run) as ran:
            self.updater.apply()
        self.assertTrue(any("camera tools (OpenCV) don't start" in line for line in self.said))
        self.assertEqual((face / "private" / "craig.npy").read_text(), "his template")
        self.assertTrue(any("pip" in str(call) and "requirements-face.txt" in str(call) for call in ran.call_args_list), "it tried to fetch the proven versions")

    def test_an_unapproved_search_folder_is_not_set(self):
        self.updater.apply("somewhere-else")
        self.assertNotIn("SEARCH", self.env.read_text())


if __name__ == "__main__":
    unittest.main()
