"""LOOPBACK TEST SERVER — not the Pi.

A minimal SSH server on 127.0.0.1 (paramiko) that behaves like the Pi's
worker account: public-key auth for one device key only, and every session
runs the restricted job gate. Lets the real Windows OpenSSH client be tested
(host-key pinning, changed host key, refused auth, outage and retry) on this
laptop before the Pi exists.
"""
import argparse
import socket
import sys
import threading
from pathlib import Path

import paramiko

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pi"))
from winston_job_gate import Gate  # noqa: E402


class Server(paramiko.ServerInterface):
    def __init__(self, authorized: Path):
        self.authorized = authorized
        self.exec_event = threading.Event()

    def check_auth_publickey(self, username, key):
        if not self.authorized.exists():
            return paramiko.AUTH_FAILED
        for line in self.authorized.read_text().splitlines():
            parts = line.split()
            for i, part in enumerate(parts[:-1]):
                if part.startswith("ssh-") and parts[i + 1] == key.get_base64():
                    return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def get_allowed_auths(self, username):
        return "publickey"

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED if kind == "session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_exec_request(self, channel, command):
        self.exec_event.set()  # the requested command is ignored, like a forced command
        return True

    def check_channel_pty_request(self, *a):
        return False


def handle(client, hostkey, authorized, state, device):
    t = paramiko.Transport(client)
    t.add_server_key(hostkey)
    srv = Server(authorized)
    try:
        t.start_server(server=srv)
        chan = t.accept(20)
        if chan is None:
            return
        srv.exec_event.wait(10)
        Gate(state, device).serve(chan.makefile("rb"), chan.makefile("wb"))
        chan.send_exit_status(0)
        chan.close()
    except Exception:
        pass
    finally:
        t.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--hostkey", required=True)
    ap.add_argument("--authorized", required=True)
    ap.add_argument("--state", required=True)
    ap.add_argument("--device", default="test-device")
    a = ap.parse_args()
    hostkey = paramiko.Ed25519Key.from_private_key_file(a.hostkey)
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", a.port))
    s.listen(5)
    print("loopback ssh server ready", flush=True)
    while True:
        c, _ = s.accept()
        threading.Thread(target=handle, args=(c, hostkey, Path(a.authorized), Path(a.state), a.device),
                         daemon=True).start()


if __name__ == "__main__":
    main()
