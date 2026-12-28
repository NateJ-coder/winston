"""A pretend GitHub on this machine, and a pretend signing key. The files are handed over from a second address, as GitHub does."""
import base64
import hashlib
import http.server
import io
import json
import re
import struct
import tarfile
import threading

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


def pack(*parts):
    return b"".join(struct.pack(">I", len(p)) + p for p in parts)


class Key:
    def __init__(self):
        self.private = Ed25519PrivateKey.generate()
        self.blob = pack(b"ssh-ed25519", self.private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
        self.public = "ssh-ed25519 " + base64.b64encode(self.blob).decode()

    def sign(self, data, namespace=b"winston-release"):
        proof = self.private.sign(b"SSHSIG" + pack(namespace, b"", b"sha512", hashlib.sha512(data).digest()))
        text = base64.b64encode(b"SSHSIG" + struct.pack(">I", 1) + pack(self.blob, namespace, b"", b"sha512", pack(b"ssh-ed25519", proof))).decode()
        return ("-----BEGIN SSH SIGNATURE-----\n" + "\n".join(text[i:i + 70] for i in range(0, len(text), 70)) + "\n-----END SSH SIGNATURE-----\n").encode()


def pi_files(names=("pi/update_winston.py", "pi/manifest.json", "talk/install_talk.py")) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name in names:
            info = tarfile.TarInfo(name)
            info.size = 2
            tar.addfile(info, io.BytesIO(b"{}"))
    return out.getvalue()


class GitHub:
    TOKEN = "github_pat_" + "r" * 30

    def __init__(self, test, repo="nate/winston-builds"):
        self.repo, self.releases, self.blobs, self.asked, self.cut = repo, {}, {}, [], set()
        self.latest = None
        fake = self

        class Files(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                fake.asked.append(("files", self.path, self.headers.get("Authorization")))
                number = int(self.path.strip("/"))
                data = fake.blobs[number]
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data[:len(data) // 2] if number in fake.cut else data)

            def log_message(self, *_):
                pass

        class Api(Files):
            def do_GET(self):
                fake.asked.append(("api", self.path, self.headers.get("Authorization")))
                if self.headers.get("Authorization") != "Bearer " + fake.TOKEN:
                    return self.send_error(401)
                if found := re.fullmatch(rf"/repos/{re.escape(fake.repo)}/releases/assets/(\d+)", self.path):
                    self.send_response(302)
                    self.send_header("Location", f"{fake.files}/{found[1]}")
                    return self.end_headers()
                found = re.fullmatch(rf"/repos/{re.escape(fake.repo)}/releases/(latest|tags/winston-([0-9a-f]+))", self.path)
                release = fake.releases.get(found[2] or fake.latest) if found else None
                if release is None:
                    return self.send_error(404)
                body = json.dumps({"assets": [{"name": n, "id": i} for n, i in release.items()]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        self.api, self.files = (self._serve(test, kind) for kind in (Api, Files))

    @staticmethod
    def _serve(test, kind):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), kind)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        test.addCleanup(server.server_close)
        test.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"

    def publish(self, key, version, number, pc=b"the PC app", pi=None, **change):
        """`change`: signature=…, manifest=… (after signing), swap={"pc": other bytes}, leave=("manifest.json.sig",)"""
        files = {f"winston-pc-{version}.zip": pc, f"winston-pi-{version}.tar.gz": pi_files() if pi is None else pi}
        manifest = json.dumps({"format": 1, "version": version, "number": number, "files": {
            n: {"sha256": hashlib.sha256(d).hexdigest(), "bytes": len(d)} for n, d in files.items()}}).encode()
        signature = change.get("signature", key.sign(manifest))
        for part, data in change.get("swap", {}).items():
            files[next(n for n in files if f"-{part}-" in n)] = data
        everything = {**files, "manifest.json": change.get("manifest", manifest), "manifest.json.sig": signature}
        self.releases[version] = {}
        for name, data in everything.items():
            if name not in change.get("leave", ()):
                self.blobs[len(self.blobs) + 1] = data
                self.releases[version][name] = len(self.blobs)
        self.latest = version
        return manifest

    def asset(self, version, part):
        return next(i for n, i in self.releases[version].items() if part in n)
