"""The Pi updater against a stand-in Pi: a folder tree, a pretend systemctl and a real health address.

The part that runs on the Pi needs Linux, so on Windows only the laptop's half is tested.
"""
from __future__ import annotations

import http.server
import io
import json
import os
import shutil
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

    def test_the_job_folders_are_opened_to_both_accounts(self):
        """On 29 December "requests" was closed to the group his PC's account is in, so every yes on his PC failed with Errno 13."""
        jobs = self.root / "var/lib/winston/jobs"
        for name in ("requests", "approvals"):
            (jobs / name).mkdir(exist_ok=True)
            os.chmod(jobs / name, 0o755)
        (jobs / "requests" / "old.json").write_text("{}")
        os.chmod(jobs / "requests" / "old.json", 0o640)
        self.assertIn("rights on the job folders", self.updater._around())
        self.updater.apply()
        for name in self.module.SHARED:
            self.assertEqual((jobs / name).stat().st_mode & 0o2070, 0o2070, name)
        self.assertEqual((jobs / "requests").stat().st_mode & 0o707, 0o705, "nobody else's rights change")
        self.assertEqual((jobs / "requests" / "old.json").stat().st_mode & 0o777, 0o640, "nor any file's")
        self.assertNotIn("rights on the job folders", self.updater._around())
        os.chmod(jobs / "queue", 0o755)                 # put right again by the next update, also when nothing else is new
        time.sleep(1.1)
        self.updater.apply()
        self.assertEqual((jobs / "queue").stat().st_mode & 0o2070, 0o2070)

    def test_the_test_of_the_pi_says_when_a_yes_can_not_land(self):
        import bench
        self.assertEqual(bench.SHARED, self.module.SHARED)
        jobs = Path(self.tmp.name) / "folders"
        for name in bench.SHARED:
            (jobs / name).mkdir(parents=True)
            os.chmod(jobs / name, 0o2770)
        ours = bench.group_of((jobs / "queue").stat().st_gid)
        with patch.object(bench, "JOBS", jobs):
            self.assertEqual(bench.yes_can_land(ours), (True, ""))
            self.assertFalse(bench.yes_can_land("some-other-group")[0])
            os.chmod(jobs / "requests", 0o755)
            (jobs / "replies").rmdir()
            self.assertEqual(bench.yes_can_land(ours), (False, "requests is closed to the group; replies is missing"))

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



@unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() == 0, "needs two real Linux accounts, so it runs as root on Linux only")
class TwoAccounts(unittest.TestCase):
    """WhatsApp's account files the request, the account his PC logs in with turns his yes into a job. Two users, one shared group.
    With the folder as it was on 29 December this fails with "Permission denied"; after the update it works."""
    GATEWAY, PC, GROUP = 47101, 47102, 47110

    def as_user(self, number, code):
        import subprocess
        def become():
            os.setgroups([self.GROUP])
            os.setgid(number)
            os.setuid(number)
            os.umask(0o027)
        done = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(ROOT / 'pi')!r})\n" + code], preexec_fn=become, cwd="/",
                              capture_output=True, text=True)
        return done.returncode, done.stdout.strip(), done.stderr

    def test_a_yes_on_his_pc_becomes_a_job(self):
        import update_winston
        place = Path(tempfile.mkdtemp(prefix="winston-two-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, place, True)
        os.chmod(place, 0o755)
        jobs = place / "var/lib/winston/jobs"
        jobs.mkdir(parents=True)
        code, _, trouble = self.as_user(self.GATEWAY, "")
        self.assertEqual(code, 0, trouble)
        sys.path.insert(0, str(ROOT / "pi"))
        import winston_jobs
        winston_jobs.add_device(jobs, "pc", ["work-documents"])
        for folder in [jobs, *jobs.rglob("*")]:
            os.chown(folder, self.GATEWAY, self.GROUP)
            os.chmod(folder, 0o2770 if folder.is_dir() else 0o660)
        for name in update_winston.SHARED:
            (jobs / name).mkdir(exist_ok=True)
            os.chown(jobs / name, self.GATEWAY, self.GROUP)
            os.chmod(jobs / name, 0o2755)                                    # readable for his PC's account, and closed to its writing
        ask = f"import winston_jobs as wj; print(wj.submit_call({str(jobs)!r}, 'pc', 'screen_observe', {{'question': 'What does it say?'}}, origin='craige')['approval_id'])"
        code, approval, trouble = self.as_user(self.GATEWAY, ask)
        self.assertEqual(code, 0, trouble)
        yes = (f"from winston_job_gate import Gate; g = Gate({str(jobs)!r}, 'pc')\n"
               f"try: print(g.handle({{'op': 'approval_confirm', 'id': {approval!r}}}))\nexcept OSError as e: print('ERRNO', e.errno)")
        _, said, trouble = self.as_user(self.PC, yes)
        self.assertNotIn("'ok': True", said, "the fault of 29 December is really there")
        self.assertIn("13", said + trouble)
        updater = update_winston.Updater(ROOT / "pi", place, say=lambda *_: None)
        self.assertEqual(updater._closed(), list(update_winston.SHARED))
        updater._open_folders()
        self.assertEqual(updater._closed(), [])
        _, approval, _ = self.as_user(self.GATEWAY, ask)
        _, said, trouble = self.as_user(self.PC, yes.replace(yes.split("'id': ")[1].split("}")[0], repr(approval)))
        self.assertIn("'ok': True", said, trouble)
        self.assertEqual(len(list((jobs / "queue").glob("*.json"))), 1, "and the job is there")

if __name__ == "__main__":
    unittest.main()
