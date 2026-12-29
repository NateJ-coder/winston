"""Run every offline test. None of these needs an account, the Pi, or the installed app.

Each test file gets its own empty WINSTON_HOME, so a test can never register a folder or change a setting
in the Winston that is installed on this PC.

Not included: lifecycle_demo, worker_docsearch_demo and ssh_loopback_test. They drive the app itself,
and lifecycle_demo needs Winston to be quit first.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TESTS = (
    sorted((ROOT / "core" / "tests").glob("test_*.py"))
    + sorted((ROOT / "Winston" / "tests").glob("test_*.py"))
    + sorted((ROOT / "Winston").glob("test_*.py"))
    + [ROOT / "Winston" / "tests" / "pi_jobs_test.py"]
)


def main() -> int:
    env = {k: v for k, v in os.environ.items() if not k.startswith("WINSTON_")}
    env.update(PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1",
               WINSTON_IGNORE_CALLS="1")      # a call on this PC must not change what the tests see
    failed = 0
    for test in TESTS:
        started = time.monotonic()
        home = tempfile.mkdtemp(prefix="winston-test-home-")
        try:
            run = subprocess.run([sys.executable, str(test)], capture_output=True, text=True, encoding="utf-8",
                                 env=env | {"WINSTON_HOME": home})
        finally:
            shutil.rmtree(home, ignore_errors=True)
        lines = run.stdout.splitlines()
        # Some suites print their results twice; the names make the count honest.
        passed = len({line for line in lines if line.startswith("PASS ")})
        if not passed:     # unittest suites report "Ran N tests" instead
            ran = re.search(r"^Ran (\d+) tests?", run.stderr, re.M)
            passed = int(ran[1]) if ran and run.returncode == 0 else 0
        print(f"{'ok  ' if run.returncode == 0 else 'FAIL'} {test.name:34} {passed:3} checks "
              f"{time.monotonic() - started:5.1f}s", flush=True)
        if run.returncode:
            failed += 1
            print("\n".join([line for line in lines if line.startswith("FAIL")] + run.stderr.splitlines()[-15:]))
    print("ALL PASSED" if not failed else f"{failed} test file(s) FAILED")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
