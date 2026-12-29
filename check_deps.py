"""Pre-flight dependency check, run by run.sh/run.bat before app.py starts.

app.py imports Flask at module scope, so a missing dependency there is a raw
ModuleNotFoundError traceback instead of a clear message. This script is
stdlib-only (it can't assume anything it's checking for is installed) and
runs first so a fresh clone gets a plain-English fix instead of a stack trace.
"""
import importlib.metadata
import importlib.util
import subprocess
import sys
from pathlib import Path

MIN_PYTHON = (3, 11)
REQUIREMENTS = Path(__file__).resolve().parent / "requirements.txt"


def _missing_packages() -> list[str]:
    missing = []
    for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        pkg = line.split(">=")[0].split("==")[0].strip()
        # Check the installed distribution, the name pip uses: an import name
        # can differ (pyzmq is imported as zmq), and guessing it made the
        # launcher ask to install pyzmq on every start though pip had it.
        try:
            importlib.metadata.distribution(pkg)
            found = True
        except importlib.metadata.PackageNotFoundError:
            try:
                found = importlib.util.find_spec(pkg.lower()) is not None
            except (ImportError, ValueError):
                found = False
        if not found:
            missing.append(line)
    return missing


def main() -> int:
    if sys.version_info < MIN_PYTHON:
        have = f"{sys.version_info[0]}.{sys.version_info[1]}"
        need = f"{MIN_PYTHON[0]}.{MIN_PYTHON[1]}"
        print(f"Raxxla Hunter needs Python {need}+ (tomllib) — this is Python {have}.")
        print("Install a newer Python from https://www.python.org/downloads/ and re-run.")
        return 1

    missing = _missing_packages()
    if not missing:
        return 0

    print("Missing Python package(s): " + ", ".join(missing))

    if not sys.stdin.isatty():
        # Launched non-interactively — e.g. the desktop-shortcut launcher runs
        # this minimized with output redirected to a log file. Never block on
        # a prompt nobody can see; fail loudly with the fix instead.
        print(f"Run this once, then relaunch: {sys.executable} -m pip install -r requirements.txt")
        return 1

    try:
        answer = input("Install now with pip? [y/N] ").strip().lower()
    except EOFError:
        answer = "n"
    if answer not in ("y", "yes"):
        print(f"Not installing. Run manually: {sys.executable} -m pip install -r requirements.txt")
        return 1

    try:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", str(REQUIREMENTS)])
    except subprocess.CalledProcessError:
        print("\npip install failed — often means this Python is 'externally managed'")
        print("(common on Linux distros). Use a venv instead:")
        print("  python3 -m venv .venv && .venv/bin/pip install -r requirements.txt")
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
