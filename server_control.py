"""Process control shared by the app and its launch page.

The app runs in one of two images on the same port:

    standby.py  — the launch page. A listener and a Start button, nothing else.
    app.py      — the whole thing.

They hand the port to each other with `os.execv`, so there is always something
answering on 127.0.0.1 and the browser tab never dies. That is the entire reason
this works from Chrome/Brave rather than needing a desktop window like
EDCoPilot's controller: a *page* cannot start a process that isn't there, so the
process is always there — Stop unloads the app, it does not quit the program.

`./run.sh` (or a desktop shortcut) is still what brings the listener up after a
real quit or a reboot. Nothing in a browser can do that, and the launch page says
so rather than pretending otherwise.
"""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent

# Set by desktop.py when Hunter runs as an app with its own window. That process has no
# Python to start scripts with and nobody to look at a launch page, so it restarts
# itself, picks folders with its own window, and closing the window quits it.
DESKTOP = None
LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def python_cmd(script: str) -> list[str]:
    """The argv to exec for one of our images.

    An absolute path rather than `sys.argv`, because these transitions cross
    scripts: standby has to name app.py and vice versa, and after one hop
    `sys.argv[0]` names whichever image happens to be running now.
    """
    return [sys.executable, str(HERE / script)]


def restart():
    """Start again once the current response has reached the browser."""
    if DESKTOP:
        threading.Timer(0.4, DESKTOP.restart).start()
    else:
        exec_after_response(python_cmd("app.py"))


def control_denial(request, host: str) -> str | None:
    """Why process control is refused for this request, or None if it's allowed.

    Two independent gates. The **bind address**: an install reachable from the
    LAN (`host = "0.0.0.0"`, which is what someone running this for a second
    machine will set) must not hand out process control to the network. The
    **caller**: even bound to loopback, any web page you have open can POST to
    127.0.0.1 — textbook CSRF against a localhost tool — so a custom header is
    required, which a cross-origin form cannot set without a CORS preflight this
    app never answers.
    """
    if host not in LOOPBACK:
        return (f"This install is bound to {host}, so it may be reachable from "
                "the network. Process control is offered only on a loopback bind.")
    if request.remote_addr not in LOOPBACK:
        return f"Refused: request came from {request.remote_addr}, not this machine."
    if request.headers.get("X-Raxxla-Control") != "1":
        return "Refused: missing the X-Raxxla-Control header (CSRF guard)."
    return None


UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

# Every script the app runs is a same-origin file (app.js, boxel3d.js, globe.js, galaxy.js, elite84.js, story.js); nothing
# inline, no eval. So any markup that slips through an unescaped innerHTML —
# another commander's name, EDDN-sourced body/station text, a shared plan file —
# renders as inert text instead of running. Inline *styles* are used all over
# the generated HTML, hence 'unsafe-inline' for styles only.
APP_CSP = ("default-src 'self'; script-src 'self' https://cdn.plot.ly; style-src 'self' 'unsafe-inline'; "
           "img-src 'self' data:; connect-src 'self'; object-src 'none'; "
           "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


def _hostname(netloc: str) -> str:
    """'127.0.0.1:8765' -> '127.0.0.1', '[::1]:8765' -> '::1'."""
    netloc = netloc.strip().lower()
    if netloc.startswith("["):
        return netloc[1:netloc.find("]")] if "]" in netloc else netloc
    return netloc.rsplit(":", 1)[0] if netloc.count(":") == 1 else netloc


def request_denial(request, host: str) -> str | None:
    """Why this request is refused at the door, or None if it may proceed.

    **DNS rebinding.** A web page can point its own hostname at 127.0.0.1 and
    then read this server as same-origin — the whole journal-derived dataset.
    The browser still sends the attacker's name in `Host`, so on a loopback
    bind only loopback names are served. (A deliberate LAN bind skips this:
    its users arrive by IP or hostname we can't enumerate.)

    **Cross-site writes.** Any page can blind-POST a form at localhost — enough
    to rebuild the catalog (losing visited checkmarks) or import plans. Browsers
    send `Origin` and `Sec-Fetch-Site` on such requests; a write is accepted only
    when they say it came from this app's own page. Non-browser callers (curl,
    tests) send neither and are unaffected.

    **Cross-site API reads.** Another page can't *see* an /api/ answer, but the
    request still runs: an <img> pointed at /api/spansh/system/Sol?refresh=1 would spend
    your EDSM/Spansh calls. So /api/ refuses other sites for every method. Plain
    pages stay reachable, so a link or bookmark to the app still works.
    """
    if host in LOOPBACK and _hostname(request.host) not in LOOPBACK:
        return f"Refused: unexpected Host '{request.host}'."
    if request.method in UNSAFE_METHODS or request.path.startswith("/api/"):
        if request.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
            return "Refused: cross-site request."
    if request.method in UNSAFE_METHODS:
        origin = request.headers.get("Origin")
        if origin is not None:
            netloc = origin.split("://", 1)[-1].rstrip("/")
            if netloc.lower() != request.host.lower():
                return f"Refused: request from origin '{origin}'."
    return None


def install_guards(app, host: str, csp: str | None = None):
    """Wire `request_denial` (and optionally a CSP) into a Flask app."""
    from flask import jsonify, request

    @app.before_request
    def _guard():
        denial = request_denial(request, host)
        if denial:
            return jsonify({"error": denial}), 403

    @app.after_request
    def _headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        if csp:
            resp.headers.setdefault("Content-Security-Policy", csp)
        else:
            resp.headers.setdefault("X-Frame-Options", "DENY")
        return resp


def seal_inherited_fds():
    """Make every inherited descriptor close-on-exec before we replace ourselves.

    Found by testing a restart rather than reasoning about it: the new image died
    with **"Address already in use"** on its own port, with no other process
    holding it. Werkzeug's `run_simple` calls `srv.socket.set_inheritable(True)`
    and publishes the number in `WERKZEUG_SERVER_FD` so its auto-reloader can
    hand the live socket to a child. We are not that child — `WERKZEUG_RUN_MAIN`
    is unset — so the new image tries to *bind* while still holding the inherited
    listening socket open, and loses the port to itself.

    The env var names the exact descriptor, so that one is handled by name; the
    sweep is the belt to those braces, covering any other launcher and any future
    werkzeug that renames the variable. Nothing that survives here matters — the
    process image is about to be discarded — and 0/1/2 are left alone so a server
    started by ./run.sh keeps its console.
    """
    server_fd = os.environ.pop("WERKZEUG_SERVER_FD", None)
    if server_fd is not None:
        try:
            os.set_inheritable(int(server_fd), False)
        except (OSError, ValueError):
            pass
    # Windows: a socket is a kernel SOCKET handle, not a CRT descriptor, so the
    # fd sweep below never reaches it — and execv there is spawn-then-exit, so
    # the new image inherits the old listener outright. Every connection then
    # queues on a socket nobody accepts on: the app prints "Running on" and
    # never logs a request (found on a laptop by hopping standby -> app on a spare
    # port). Reach the socket objects themselves instead.
    import gc
    import socket
    for obj in gc.get_objects():
        if isinstance(obj, socket.socket):
            try:
                obj.set_inheritable(False)
            except OSError:
                pass
    try:
        fds = [int(fd) for fd in os.listdir("/proc/self/fd")]   # Linux: exact
    except OSError:
        fds = range(3, 8192)                                    # elsewhere: bounded sweep
    for fd in fds:
        if fd < 3:
            continue
        try:
            os.set_inheritable(fd, False)
        except OSError:
            pass


def exec_after_response(argv: list[str]):
    """Become `argv` once the current response has had time to reach the browser.

    Werkzeug streams the response from this thread, so replacing the process
    image any earlier loses it — and the tab needs that acknowledgement before it
    starts polling for the other image to come up.
    """
    def go():
        time.sleep(0.4)
        try:
            seal_inherited_fds()
            os.execv(argv[0], argv)
        except Exception as exc:      # pragma: no cover — a successful exec never returns
            # flush=True: stdout is block-buffered once redirected to a log file
            # (nohup), and the process that would have flushed it on exit is the
            # same one still alive here because the exec failed — so without this
            # the one line explaining why sits in a buffer nobody ever reads.
            print(f"  [server control] exec failed: {exc!r}", flush=True)
    threading.Thread(target=go, daemon=True).start()
