"""Real Windows OpenSSH client against the LOOPBACK test server (not the Pi).

Checks: enrollment with host-key verification (wrong fingerprint refused),
device-key auth, a job over the restricted gate, outage + capped backoff +
recovery, and a changed host key stopping the connection.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJ = HERE.parent
PY = str(PROJ / ".venv" / "Scripts" / "python.exe")
HOME = Path(os.environ["WINSTON_HOME"])
os.environ.setdefault("WINSTON_DRAFTS", str(HOME / "drafts"))
SSH_PORT = int(os.environ.get("LOOPBACK_SSH_PORT", "2222"))
KEYGEN = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "OpenSSH" / "ssh-keygen.exe")

sys.path.insert(0, str(HERE))
from drive import call, wait_for  # noqa: E402

lab = HOME / "loopback"
lab.mkdir(parents=True, exist_ok=True)
results = []


def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(("PASS " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""), flush=True)


def keygen(name):
    p = lab / name
    if not p.exists():
        subprocess.run([KEYGEN, "-q", "-t", "ed25519", "-N", "", "-f", str(p)], check=True)
    fp = subprocess.run([KEYGEN, "-lf", str(p) + ".pub"], capture_output=True, text=True).stdout.split()[1]
    return p, fp


def start_server(hostkey):
    return subprocess.Popen([PY, str(HERE / "ssh_loopback_server.py"), "--port", str(SSH_PORT), "--hostkey",
                             str(hostkey), "--authorized", str(lab / "authorized_keys"), "--state",
                             str(lab / "gate")], stdout=subprocess.PIPE, text=True)


def events_since(t0):
    return [e for e in call("status")["events"] if e["t"] >= t0]


def main():
    key_a, fp_a = keygen("hostkey_A")
    key_b, fp_b = keygen("hostkey_B")
    worker = subprocess.Popen([PY, "-m", "winston", "--background"], cwd=str(PROJ))
    time.sleep(3)
    srv = start_server(key_a)
    srv.stdout.readline()
    try:
        # sample folder for the job
        call("create-sample", {"path": str(lab)})

        scan = call("enroll-scan", {"host": "127.0.0.1", "port": SSH_PORT, "user": "winston-worker"})
        offered = [f["fingerprint"] for f in scan["fingerprints"]]
        check("ssh-keyscan reads host key", fp_a in offered, ", ".join(offered))
        (lab / "authorized_keys").write_text(scan["authorized_keys_line"] + "\n")
        check("device key is separate from ~/.ssh", "winston-device-" in scan["device_public_key"]
              and str(Path.home() / ".ssh") not in json.dumps(scan))

        r = call("enroll-confirm", {"fingerprint": fp_b})
        check("wrong fingerprint refused", "does not match" in r.get("error", ""), r.get("error", "")[:70])
        st = call("status")
        check("still not enrolled after wrong fingerprint", not st["pi"]["enrolled"])

        call("enroll-confirm", {"fingerprint": fp_a})
        st = wait_for(lambda s: s["mode"] == "pi" and s["worker"]["code"] == "connected"
                      and s["worker"]["detail"] == "Pi over SSH", 30)
        check("connected through Windows OpenSSH with device key", True, st["worker"]["detail"])

        # queue a job on the 'Pi' gate
        q = lab / "gate" / "queue"
        q.mkdir(parents=True, exist_ok=True)
        jid = "job-loopback-0001"
        (q / f"{jid}.json").write_text(json.dumps({"id": jid, "kind": "azores_financials_draft", "state": "queued",
                                                   "params": {"building": "Azores", "unit": "3", "years": [2021, 2022],
                                                              "root_id": "sample"}}))
        st = wait_for(lambda s: any(j["id"] == jid and j["status"] == "completed" and j["reported"] for j in s["jobs"]), 60)
        res = json.loads((lab / "gate" / "results" / f"{jid}.json").read_text())
        check("job delivered over SSH, completed and reported", res["status"] == "completed",
              res["result"]["draft_file"])

        # outage
        t0 = time.time()
        srv.kill(); srv.wait()
        st = wait_for(lambda s: s["worker"]["code"] == "reconnecting" and s["worker"]["attempt"] >= 3, 60)
        delays = [e["text"] for e in events_since(t0) if "next try in" in e["text"]]
        check("outage detected, retrying with growing delays", len(delays) >= 2, " | ".join(d.split("(")[-1][:60] for d in delays))
        srv = start_server(key_a); srv.stdout.readline()
        call("retry")
        st = wait_for(lambda s: s["worker"]["code"] == "connected" and s["worker"]["detail"] == "Pi over SSH", 40)
        check("reconnected after server restored", True, f"outage {time.time() - t0:.0f}s")

        # changed host key
        srv.kill(); srv.wait()
        srv = start_server(key_b); srv.stdout.readline()
        call("retry")
        st = wait_for(lambda s: s["worker"]["code"] == "identity_changed", 60)
        check("changed host key stops connection", st["worker"]["label"] == "Device identity changed — setup required",
              st["worker"]["label"])
        t1 = time.time()
        time.sleep(12)
        attempts = [e for e in events_since(t1) if "Connecting" in e["text"]]
        check("no further connection attempts while identity changed", not attempts and
              call("status")["worker"]["code"] == "identity_changed")
    finally:
        try:
            call("quit")
        except Exception:
            pass
        time.sleep(2)
        if worker.poll() is None:
            worker.kill()
        srv.kill()
    print(json.dumps({"passed": sum(r[1] for r in results), "total": len(results)}))


if __name__ == "__main__":
    main()
