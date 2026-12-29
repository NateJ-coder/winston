"""Only what Nate signed, whole and newer, is ever taken. A pretend GitHub on this machine stands in for the real one."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
from fake_releases import GitHub, Key  # noqa: E402
from winston import release  # noqa: E402

A, B = "a" * 12, "b" * 12


class Release(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder, self.key, self.hub = Path(folder.name), Key(), GitHub(self)
        self.shelf = release.Shelf({"repo": self.hub.repo, "key": self.key.public}, self.hub.TOKEN, api=self.hub.api, timeout=5)

    def test_a_good_one_is_found_and_fetched_and_the_key_stays_with_github(self):
        self.hub.publish(self.key, A, 5, pc=b"app" * 100000)
        found = self.shelf.find()
        self.assertEqual((found["manifest"]["version"], found["manifest"]["number"]), (A, 5))
        self.assertEqual(self.shelf.fetch(found, "pc", self.folder).read_bytes(), b"app" * 100000)
        self.assertEqual({who for kind, _, who in self.hub.asked if kind == "files"}, {None}, "his key isn't sent to the other address")
        self.assertTrue(release.newer(found["manifest"], {"number": 4}))
        for number in (5, 6):
            self.assertFalse(release.newer(found["manifest"], {"number": number}))

    def refused(self, words, part="pc", **change):
        self.hub.publish(self.key, A, 5, **change)
        with self.assertRaises(release.Refused) as said:
            self.shelf.fetch(self.shelf.find(), part, self.folder)
        self.assertIn(words, str(said.exception))
        self.assertEqual(list(self.folder.iterdir()), [], "nothing is left behind")

    def test_a_wrong_missing_or_borrowed_signature_is_refused(self):
        other = Key()
        manifest = self.hub.publish(self.key, A, 5)
        self.refused("isn't signed", signature=other.sign(manifest))
        self.refused("isn't signed", signature=self.key.sign(manifest, b"git"))          # his key, but for something else
        self.refused("isn't signed", signature=self.key.sign(manifest + b" "))
        self.refused("isn't signed", signature=b"nonsense")
        self.refused("isn't signed", manifest=manifest.replace(b'"number": 5', b'"number": 9'))
        self.refused("no signature", leave=("manifest.json.sig",))

    def test_a_tampered_file_is_refused(self):
        self.refused("isn't the file Nate signed", swap={"pc": b"THE pc app"})
        self.refused("isn't the size", swap={"pc": b"the PC app and more"})
        self.refused("isn't the file Nate signed", part="pi", swap={"pi": b"x" * len(__import__("fake_releases").pi_files())})

    def test_a_broken_download_leaves_nothing_and_works_the_next_time(self):
        self.hub.publish(self.key, A, 5, pc=b"app" * 100000)
        self.hub.cut.add(self.hub.asset(A, "-pc-"))
        found = self.shelf.find()
        with self.assertRaises(release.ReleaseProblem) as said:
            self.shelf.fetch(found, "pc", self.folder)
        self.assertNotIsInstance(said.exception, release.Refused)
        self.assertEqual(list(self.folder.iterdir()), [])
        self.hub.cut.clear()
        self.assertTrue(self.shelf.fetch(found, "pc", self.folder).is_file())

    def test_a_release_can_not_pass_for_another_version(self):
        self.hub.publish(self.key, A, 5)
        self.hub.releases[B] = self.hub.releases[A]
        with self.assertRaises(release.Refused):
            self.shelf.find(B)
        for odd in ("../latest", "A" * 12, "latest"):
            with self.assertRaises(release.ReleaseProblem):
                self.shelf.find(odd)

    def test_an_expired_key_or_no_internet_is_said_plainly(self):
        self.hub.publish(self.key, A, 5)
        for shelf, words in ((release.Shelf(vars(self.shelf), "old", api=self.hub.api), "may have expired"),
                             (release.Shelf(vars(self.shelf), "x", api="http://127.0.0.1:9", timeout=2), "can't be reached")):
            with self.assertRaises(release.ReleaseProblem) as said:
                shelf.find()
            self.assertIn(words, str(said.exception))

    def test_without_a_repository_and_a_key_in_the_build_there_are_no_updates(self):
        path = self.folder / "release.json"
        for text in ("", "{}", '{"repo": "", "key": ""}', '{"repo": "nate/x", "key": "ssh-rsa AAAA"}', '{"repo": "https://evil", "key": "ssh-ed25519 AAAA"}'):
            path.write_text(text)
            self.assertEqual(release.source(path), {})
        path.write_text(json.dumps({"repo": "nate/x", "key": self.key.public + " nate@laptop"}))
        self.assertEqual(release.source(path), {"repo": "nate/x", "key": self.key.public})

    @unittest.skipUnless(shutil.which("ssh-keygen"), "ssh-keygen isn't here")
    def test_openssh_itself_signs_and_checks_the_same_thing(self):
        private = self.folder / "key"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "test", "-f", str(private)], check=True)
        public = " ".join(private.with_suffix(".pub").read_text().split()[:2])
        data = self.folder / "manifest.json"
        data.write_bytes(b'{"a": 1}')
        subprocess.run(["ssh-keygen", "-Y", "sign", "-f", str(private), "-n", "winston-release", str(data)], check=True, capture_output=True)
        signature = (self.folder / "manifest.json.sig").read_bytes()
        for check in (release._check_here, release._check_with_ssh):
            self.assertTrue(check(data.read_bytes(), signature, public), check.__name__)
            self.assertFalse(check(b'{"a": 2}', signature, public), check.__name__)
            self.assertFalse(check(data.read_bytes(), signature, self.key.public), check.__name__)
            self.assertTrue(check(b"mine", self.key.sign(b"mine"), self.key.public), check.__name__)


if __name__ == "__main__":
    unittest.main()
