#!/usr/bin/env bash
# Start Raxxla Hunter. `--standby` lands on the launch page instead of booting
# straight into the app — the same page Stop drops you on, with a Start button.
# Either way this is the one step a browser can never do for you: nothing in a
# tab can start a process that isn't running.
cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 not found. Install Python 3.11+ from https://www.python.org/downloads/ and re-run."
  exit 1
fi

PY=python3
[ -x .venv/bin/python ] && PY=.venv/bin/python

"$PY" check_deps.py || exit 1

if [ "$1" = "--standby" ]; then
  exec "$PY" standby.py
fi
exec "$PY" app.py
