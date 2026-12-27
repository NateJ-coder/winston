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
                patch.object(update_pi, "bundle", return_value=("ab" * 20, b"")):
            self.assertEqual(update_pi.main(["--check"]), 0)
        self.assertFalse([c for c in ssh.call_args_list if "sudo" in c.args[1]])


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

    def test_an_unapproved_search_folder_is_not_set(self):
        self.updater.apply("somewhere-else")
        self.assertNotIn("SEARCH", self.env.read_text())


if __name__ == "__main__":
    unittest.main()
