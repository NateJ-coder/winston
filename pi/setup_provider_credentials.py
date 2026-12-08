"""Run interactively as root on Winston. Provision encrypted systemd credentials."""
import getpass
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import warnings


DIRECTORY = Path("/etc/winston/credentials.encrypted")
NAMES = ("ANTHROPIC_API_KEY", "ELEVENLABS_API_KEY")


def provision(name):
    destination = DIRECTORY / name
    if destination.exists():
        print(f"{name}: already installed; preserving it.", flush=True)
        return
    value = getpass.getpass(f"Paste {name} (hidden), then press Enter: ")
    if not value or any(character.isspace() for character in value):
        raise ValueError("Empty entry or whitespace. Run setup again.")
    with tempfile.TemporaryDirectory(dir=DIRECTORY) as staging:
        encrypted = Path(staging) / name
        subprocess.run(
            ["systemd-creds", "encrypt", "--with-key=host", f"--name={name}",
             "-", str(encrypted)],
            input=value.encode(), check=True,
        )
        del value
        subprocess.run(
            ["systemd-creds", "decrypt", f"--name={name}", str(encrypted), "-"],
            stdout=subprocess.DEVNULL, check=True,
        )
        encrypted.chmod(0o600)
        os.link(encrypted, destination)
    print(f"{name}: encrypted and tested for local decryption.", flush=True)


def main():
    if os.geteuid() != 0 or not sys.stdin.isatty():
        sys.exit("Open an interactive SSH terminal and run this helper with sudo.")
    os.umask(0o077)
    DIRECTORY.mkdir(mode=0o700, parents=True, exist_ok=True)
    if DIRECTORY.stat().st_uid != 0 or DIRECTORY.stat().st_mode & 0o077:
        sys.exit("Expected a root-owned private credential directory.")
    warnings.simplefilter("error", getpass.GetPassWarning)
    print("Winston provider setup. Key entry is hidden. Ctrl+C cancels.", flush=True)
    for name in NAMES:
        provision(name)
    print("Both credential files are present. Provider sign-in is a separate test.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError, getpass.GetPassWarning) as error:
        sys.exit(str(error))
