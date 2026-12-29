"""The launch page — Raxxla Hunter with the app unloaded.

What is left holding 127.0.0.1:8765 after you press Stop: a listener, a Start
button, and nothing else. No journals parsed, no watcher polling, no caches in
memory — those all went with the process image this one replaced.

It exists so the browser can start the app again. A page cannot reach a server
that isn't running, so the only way to offer Start in a tab (rather than in a
desktop window like EDCoPilot's controller) is for something to always be
listening. This is that something, and it is deliberately tiny: importing it
touches config.py and nothing else in the project.

Run directly (`python3 standby.py`, or `./run.sh --standby`) to land here instead
of booting straight into the app.
"""
from __future__ import annotations

import os
import time

from flask import Flask, jsonify, request, send_from_directory

import server_control
from config import CFG, plain_output

app = Flask(__name__, static_folder="static", static_url_path="")
server_control.install_guards(app, CFG.host)

_START_TIME = time.time()


@app.route("/")
def index():
    return send_from_directory("static", "standby.html")


@app.route("/api/server")
def api_server():
    """Same shape the app serves, so one poller handles both images.

    `mode` is what the front end switches on: the browser asks for a start, then
    waits for `mode == "running"` — and the app's Stop does the mirror image,
    waiting for `mode == "standby"` before landing you back on this page.
    """
    return jsonify({
        "mode": "standby",
        "pid": os.getpid(),
        "started_at": _START_TIME,
        "uptime": round(time.time() - _START_TIME, 1),
        "host": CFG.host,
        "port": CFG.port,
        "controls": CFG.host in server_control.LOOPBACK
                    and request.remote_addr in server_control.LOOPBACK,
    })


@app.route("/api/server/start", methods=["POST"])
def api_server_start():
    """Become the app. The port carries over; the tab stays on the same origin,
    so everything the app remembers in localStorage — including the tab you were
    on — survives the round trip."""
    denial = server_control.control_denial(request, CFG.host)
    if denial:
        return jsonify({"error": denial}), 403
    server_control.exec_after_response(server_control.python_cmd("app.py"))
    return jsonify({"starting": True})


# There is no /api/server/stop here: this image is the floor. Quitting for real
# is Ctrl-C in the terminal that launched it, which no page can do for you.


if __name__ == "__main__":
    plain_output()
    print(f"\n  Raxxla Hunter — stopped. Launch page at http://{CFG.host}:{CFG.port}")
    print("  Press Start there, or Ctrl-C here to quit for real.\n")
    app.run(host=CFG.host, port=CFG.port, debug=False, threaded=True)
