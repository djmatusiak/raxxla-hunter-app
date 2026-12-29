#!/usr/bin/env bash
# Desktop-shortcut entry point. Does NOT boot the app: it runs the dependency
# preflight, lands the browser on the launch page (a Start button, nothing
# more) if that passes, and opens a static notice instead if it doesn't.
# Pressing Start on the launch page is what actually brings app.py up —
# nothing here does that for you.
set -e
cd "$(dirname "$0")"

PY=python3
[ -x .venv/bin/python ] && PY=.venv/bin/python

read -r HOST PORT <<<"$("$PY" -c "from config import CFG; print(CFG.host, CFG.port)")"
URL="http://${HOST}:${PORT}/"

# Something already listening (either image) — just open the tab.
if curl -s -o /dev/null --max-time 1 "$URL"; then
  xdg-open "$URL" >/dev/null 2>&1 &
  exit 0
fi

# Nothing listening. Run the same stdlib-only preflight run.sh would run
# before touching Flask, so a missing dependency gets a plain-English notice
# instead of a browser tab that never comes up.
if ! DEPS_OUT="$("$PY" check_deps.py 2>&1)"; then
  mkdir -p cache
  NOTICE_FILE="cache/preflight-error.html"
  DEPS_OUT="$DEPS_OUT" python3 - static/preflight-error.html "$NOTICE_FILE" <<'PYEOF'
import html, os, sys
template, out = sys.argv[1], sys.argv[2]
notice = html.escape(os.environ["DEPS_OUT"]).replace("\n", "<br>")
text = open(template, encoding="utf-8").read().replace("__NOTICE__", notice)
open(out, "w", encoding="utf-8").write(text)
PYEOF
  xdg-open "$NOTICE_FILE" >/dev/null 2>&1 &
  exit 1
fi

# Preflight passed. Land on the launch page — Start is a click away, not
# automatic.
mkdir -p cache
nohup ./run.sh --standby >>cache/raxxla-hunter.log 2>&1 &
for _ in $(seq 1 30); do
  curl -s -o /dev/null --max-time 1 "$URL" && break
  sleep 0.5
done

xdg-open "$URL" >/dev/null 2>&1 &
