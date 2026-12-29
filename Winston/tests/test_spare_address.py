"""When the desk unit got another number from the router: its own name is tried, and only with the key pinned at pairing."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("WINSTON_HOME", tempfile.mkdtemp(prefix="winston-spare-"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from winston import sshtools, transport  # noqa: E402
from winston.transport import AuthFailed, IdentityChanged, SshTransport, TransientError  # noqa: E402


class Spare(unittest.TestCase):
    def connect(self, host, answers):
        tried = []

        def one(_self, address, pinned_as=""):
            tried.append((address, pinned_as))
            answer = answers[len(tried) - 1]
            if isinstance(answer, Exception):
                raise answer
            return answer
        with patch.object(SshTransport, "_connect", one):
            try:
                return SshTransport(host, 22, "winston-job", "pc").connect(), tried
            except transport.TransportError as error:
                return error, tried

    def test_the_enrolled_address_is_first_and_enough(self):
        self.assertEqual(self.connect("192.168.1.42", [{"ok": True}]), ({"ok": True}, [("192.168.1.42", "")]))

    def test_then_its_name_with_the_same_pinned_key(self):
        for trouble in (TransientError("timed out"), IdentityChanged("another machine has that number now")):
            self.assertEqual(self.connect("192.168.1.42", [trouble, {"ok": True}]), ({"ok": True}, [("192.168.1.42", ""), ("winston.local", "192.168.1.42")]))
        args = sshtools.ssh_base_args("winston.local", 22, "winston-job", "192.168.1.42")
        self.assertIn("HostKeyAlias=192.168.1.42", args)
        self.assertIn("StrictHostKeyChecking=yes", args)
        self.assertFalse([a for a in sshtools.ssh_base_args("192.168.1.42", 22, "winston-job") if "HostKeyAlias" in a])

    def test_when_both_fail_the_first_trouble_is_the_one_he_hears_of(self):
        first = IdentityChanged("the key is not the one we know")
        self.assertIs(self.connect("10.0.0.5", [first, TransientError("no such name")])[0], first)

    def test_a_refused_key_or_a_name_or_a_far_address_is_not_tried_elsewhere(self):
        self.assertEqual(len(self.connect("192.168.1.42", [AuthFailed("refused")])[1]), 1)
        for host in ("winston.local", "100.125.28.105", "127.0.0.1", "8.8.8.8", "pi.example.com"):
            self.assertEqual(transport.spare_for(host), "", host)


if __name__ == "__main__":
    unittest.main()
