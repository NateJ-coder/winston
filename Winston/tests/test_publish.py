"""Publishing: signed with a key that has a passphrase, never half offered, and what was published can be taken. No real GitHub."""
import http.server
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "tools"), str(Path(__file__).resolve().parents[1])]
import publish_build as publish  # noqa: E402
import update_pi  # noqa: E402
from winston import release  # noqa: E402

TOKEN = "github_pat_" + "w" * 30


class Hub:
    def __init__(self, test):
        self.private, self.drafts, self.files, self.breaks = True, {}, {}, ""
        hub = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def answer(self, value, code=200):
                body = value if isinstance(value, bytes) else json.dumps(value).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if found := re.search(r"/assets/(\d+)$", self.path):
                    return self.answer(hub.files[int(found[1])][1])
                if self.path.endswith("/releases/latest"):
                    live = [d for d in hub.drafts.values() if not d["draft"]]
                    return self.answer({"assets": [{"name": hub.files[i][0], "id": i} for i in live[-1]["files"]]}) if live else self.answer({}, 404)
                self.answer({"private": hub.private})

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                if found := re.search(r"/releases/(\d+)/assets\?name=(.+)$", self.path):
                    if hub.breaks and hub.breaks in found[2]:
                        return self.answer({}, 502)
                    hub.files[len(hub.files) + 1] = (found[2], body)
                    hub.drafts[int(found[1])]["files"].append(len(hub.files))
                    return self.answer({})
                hub.drafts[len(hub.drafts) + 1] = {**json.loads(body), "files": []}
                self.answer({"id": len(hub.drafts)})

            def do_PATCH(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                hub.drafts[int(self.path.rsplit("/", 1)[1])].update(body)
                self.answer({})

            def log_message(self, *_):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        test.addCleanup(server.server_close)
        test.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}"


@unittest.skipUnless(shutil.which("ssh-keygen"), "ssh-keygen isn't here")
class Publishing(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.key = self.base / "key"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "t", "-f", str(self.key)], check=True)
        self.where = {"repo": "nate/winston-builds", "key": " ".join(self.key.with_suffix(".pub").read_text().split()[:2])}
        self.version = update_pi.git("rev-parse", "HEAD").decode().strip()[:12]
        self.app = self.base / "build" / "App" / "Winston"
        inside = self.app / "_internal" / "winston"
        inside.mkdir(parents=True)
        (self.app / "Winston.exe").write_bytes(b"exe")
        (inside / "build.json").write_text(json.dumps({"version": self.version, "number": 500}))
        (inside / "release.json").write_text(json.dumps(self.where))
        source = release.source
        self.enterContext(patch.object(release, "source", side_effect=lambda path=None: source(path) if path else self.where))
        self.enterContext(patch("builtins.print"))
        self.hub = Hub(self)

    def signing(self, command, **more):
        """Like ssh-keygen with a key that has a passphrase: the empty one is refused, and Nate types it when it signs."""
        if "-P" in command:
            return subprocess.CompletedProcess(command, 255)
        return subprocess.run(command, capture_output=True, **more)

    def go(self, sign=None):
        original = publish.sign
        with patch.object(publish, "sign", side_effect=lambda folder, data, key: original(folder, data, key, run=sign or self.signing)):
            return publish.main([str(self.base / "build")], api=self.hub.url, uploads=self.hub.url, ask=lambda text: TOKEN, key=self.key)

    def test_what_is_published_is_signed_whole_and_can_be_taken(self):
        self.assertEqual(self.go(), 0)
        shelf = release.Shelf(self.where, TOKEN, api=self.hub.url)
        found = shelf.find()
        self.assertEqual((found["manifest"]["version"], found["manifest"]["number"]), (self.version, 500))
        self.assertIn("Winston/Winston.exe", zipfile.ZipFile(shelf.fetch(found, "pc", self.base)).namelist())
        with tarfile.open(fileobj=io.BytesIO(shelf.fetch(found, "pi", self.base).read_bytes())) as tar:
            names = set(tar.getnames())
        self.assertLessEqual({"pi/update_winston.py", "pi/manifest.json", "pi/winston_update.py", "pi/release.json", "talk/install_talk.py", "talk/winston_talk.py", "talk/butler.json"}, names)
        self.assertTrue(all(re.fullmatch(r"(?:pi|talk)/[A-Za-z0-9_.-]+", n) for n in names), "exactly what the Pi agrees to unpack")

    def refused(self, words, **more):
        with self.assertRaises(SystemExit) as said:
            self.go(**more)
        self.assertIn(words, str(said.exception))
        self.assertFalse([d for d in self.hub.drafts.values() if not d["draft"]], "nothing is offered to Winston")

    def test_a_key_without_a_passphrase_is_refused(self):
        self.refused("no passphrase", sign=subprocess.run)

    def test_another_key_a_public_repository_or_a_broken_upload_offers_nothing(self):
        self.where["key"] = "ssh-ed25519 " + "A" * 68
        self.refused("another repository or key")
        (self.app / "_internal/winston/release.json").write_text(json.dumps(self.where))
        self.refused("isn't the key Winston was built with")
        self.where["key"] = " ".join(self.key.with_suffix(".pub").read_text().split()[:2])
        (self.app / "_internal/winston/release.json").write_text(json.dumps(self.where))
        self.hub.private = False
        self.refused("isn't private")
        self.hub.private, self.hub.breaks = True, "manifest.json.sig"
        self.refused("502")


if __name__ == "__main__":
    unittest.main()
