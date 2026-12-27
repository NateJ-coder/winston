"""Sending a build to his PC: nothing private goes along, and only plain words are passed on. Nothing is sent here."""
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import send_to_pc as send  # noqa: E402
import update_pi  # noqa: E402


class Sending(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app, self.zip = Path(folder.name) / "Winston", Path(folder.name) / "out.zip"
        (self.app / "_internal" / "certifi").mkdir(parents=True)
        (self.app / "Winston.exe").write_bytes(b"exe")
        (self.app / "_internal" / "_tcl_data" / "msgs").mkdir(parents=True)
        (self.app / "_internal" / "_tcl_data" / "msgs" / "id_id.msg").write_bytes(b"Indonesian")       # looks like a key's name, isn't
        (self.app / "_internal" / "certifi" / "cacert.pem").write_bytes(b"public")

    def test_the_package_holds_the_app(self):
        self.assertRegex(send.package(self.app, self.zip), r"^[0-9a-f]{64}$")
        self.assertEqual(sorted(zipfile.ZipFile(self.zip).namelist()), ["Winston/Winston.exe", "Winston/_internal/_tcl_data/msgs/id_id.msg", "Winston/_internal/certifi/cacert.pem"])

    def test_private_files_stop_it(self):
        for name in ("browser-ai-key.dpapi", "state.db", "config.json", "winston_craig_ed25519", "id_ed25519", ".env"):
            path = self.app / name
            path.write_bytes(b"x")
            with self.assertRaises(SystemExit, msg=name):
                send.package(self.app, self.zip)
            path.unlink()

    def test_only_plain_words_reach_his_pc(self):
        with self.assertRaises(ValueError):
            send.remote("host", "-Do", "look; whoami")

    def test_tailscale_knows_him_by_either_name(self):
        status = {"Peer": {"a": {"HostName": "CraigeTP", "DNSName": "craig-winston.tail.ts.net.", "Online": True, "TailscaleIPs": ["100.1.1.1"]}}}
        self.assertEqual(update_pi.tailscale_address(status, "craig-winston"), "100.1.1.1")
        status["Peer"]["a"]["Online"] = False
        self.assertEqual(update_pi.tailscale_address(status, "craig-winston"), "")


if __name__ == "__main__":
    unittest.main()
