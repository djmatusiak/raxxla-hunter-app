#!/usr/bin/env bash
# Run the whole suite. Stdlib unittest, but the route tests import app.py,
# which needs Flask — run `pip install -r requirements.txt` first (a venv is
# recommended on distros that block system-wide pip installs).
#
# Every test is offline and touches only temp directories: the real cache/edsm/
# and your journals are never read or written.
cd "$(dirname "$0")" || exit 1

status=0
# python3 first (Linux); on Windows that name is often the Microsoft Store
# stub, which exists but can't run anything — so take the first that works.
PY=python3
for c in python3 python; do
  if "$c" -c "import sys" >/dev/null 2>&1; then PY=$c; break; fi
done
"$PY" -m unittest discover -s tests -p 'test_*.py' "$@" || status=1

# Frontend sort logic. Optional: node is not a requirement for running the app,
# so a missing runtime is reported, not fatal.
if command -v node >/dev/null 2>&1; then
  echo
  echo "--- frontend (node) ---"
  for f in tests/test_*.js; do node "$f" || status=1; done
  node --check static/globe.js && node --check static/galaxy.js && node --check static/elite84.js && node --check static/story.js && node --check static/app.js && node --check static/boxel3d.js && echo "syntax OK"
else
  echo
  echo "--- frontend (node) --- skipped: node not installed"
fi

exit $status
