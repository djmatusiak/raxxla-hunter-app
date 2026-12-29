"""Raxxla Hunter as an app: its own window, no terminal and no Python needed.

This is what the installed app runs, through shell.py. It serves the same pages as app.py on the same
address, only to this computer, and shows them in a window. Closing the window quits.

Only one runs at a time. Opening it again brings the window you have to the front. If
the part of Windows that draws the window (WebView2) is missing, the pages open in your
browser instead, and Hunter quits a while after the last tab is closed.
"""
from __future__ import annotations

import ctypes
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from dataclasses import replace
from pathlib import Path

import config
import server_control
import updates
import versions
from version import VERSION

TITLE = "Raxxla Hunter"
MUTEX = "RaxxlaHunterApp"       # the installer looks for this name, to ask you to close Hunter first
FOLDER = config._user_cache_dir().parent
LOG = FOLDER / "hunter.log"
PORTS = 10
WEBVIEW2 = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
STARTING = """<body style="margin:0;height:100vh;display:grid;place-items:center;background:#0a0e1a;color:#ff8c1a;
font:600 20px 'Segoe UI',sans-serif;letter-spacing:.25em">RAXXLA HUNTER</body>"""


def message(text: str) -> None:
    if sys.platform.startswith("win"):
        ctypes.windll.user32.MessageBoxW(None, text, TITLE, 0x40)
    else:
        print(text)


def log_to_file() -> None:
    """A windowed app has nowhere to print. Keep this run's output and the one before."""
    FOLDER.mkdir(parents=True, exist_ok=True)
    try:
        if LOG.exists():
            os.replace(LOG, LOG.with_suffix(".old.log"))
        sys.stdout = sys.stderr = open(LOG, "w", encoding="utf-8", errors="replace", buffering=1)
    except OSError:      # no log is better than no app
        sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")


_claimed = None


def claim(wait: float = 0) -> bool:
    """Be the only Hunter app running. After a restart, wait for the old one to go."""
    global _claimed
    if not sys.platform.startswith("win"):
        return True
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    until = time.time() + wait
    while True:
        handle = kernel.CreateMutexW(None, False, MUTEX)
        if ctypes.get_last_error() != 183:      # ERROR_ALREADY_EXISTS
            _claimed = handle                   # held until the process ends, or hand_over()
            return True
        kernel.CloseHandle(handle)
        if time.time() >= until:
            return False
        time.sleep(0.2)


def who(port: int) -> dict | None:
    """The Hunter answering on this port, if it is one."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/server", timeout=1) as r:
            found = json.load(r)
        return found if isinstance(found, dict) and "mode" in found else None
    except (OSError, ValueError):
        return None


def bring_to_front(first: int) -> bool:
    for port in range(first, first + PORTS):
        if (who(port) or {}).get("desktop"):
            try:
                urllib.request.urlopen(urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/window/show", method="POST", headers={"X-Raxxla-Control": "1"}), timeout=3).close()
                return True
            except OSError:
                return False
    return False


def free_port(first: int) -> int:
    for port in range(first, first + PORTS):
        with socket.socket() as s:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):      # or Windows shares a port that is in use
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise OSError(f"ports {first} to {first + PORTS - 1} are all in use")


def has_webview2() -> bool:
    if not sys.platform.startswith("win"):
        return True
    import winreg
    for root, key in ((winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\" + WEBVIEW2),
                      (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\" + WEBVIEW2), (winreg.HKEY_CURRENT_USER, "Software\\" + WEBVIEW2)):
        try:
            with winreg.OpenKey(root, key) as k:
                if winreg.QueryValueEx(k, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            continue
    return False


def hand_over(setup: Path) -> None:
    """Start the installer. The last thing this process does: it replaces the files we run from."""
    if sys.platform.startswith("win"):
        kernel = ctypes.WinDLL("kernel32")
        if _claimed:        # or the installer stops because Hunter is open
            kernel.CloseHandle(ctypes.c_void_p(_claimed))
        kernel.SetDllDirectoryW(None)       # a packed app passes its own folder on, which would lock files in it
    try:
        # A progress bar and no questions; anything that goes wrong is still shown.
        subprocess.Popen([str(setup), "/SILENT", "/NORESTART", "/UPDATE=1"], cwd=setup.parent, close_fds=True,
                         env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
    except OSError as e:
        print(f"update could not start: {e!r}")
        message("Windows did not let the update start, so nothing was changed. Hunter opens again as it was.")
        versions.relaunch()


class Desktop:
    """What the server asks of the app around it (server_control.DESKTOP)."""

    def __init__(self):
        self.window = None
        self.setup: Path | None = None      # the update to install on the way out

    def install(self, setup: Path) -> None:
        self.setup = setup
        self.quit()

    def restart(self) -> None:
        versions.relaunch()
        self.quit()

    def quit(self) -> None:
        if self.window:
            self.window.destroy()       # main() goes on from there
        else:
            if self.setup:
                hand_over(self.setup)
            os._exit(0)

    def pick_folder(self) -> str | None:
        if not self.window:
            raise OSError("no window to ask from")
        import webview
        picked = self.window.create_file_dialog(webview.FileDialog.FOLDER)
        return str(picked[0]) if picked else None

    def show(self) -> None:
        if self.window:
            self.window.restore()
            self.window.show()
            self.window.on_top = True       # Windows won't let a background app take the front any other way
            self.window.on_top = False


def serve(desktop: Desktop, port: int) -> str:
    """Load Hunter and answer on this port. Returns the address."""
    server_control.DESKTOP = desktop
    config.CFG = replace(config.CFG, port=port, host="127.0.0.1")
    import app as hunter
    from flask import jsonify, request
    from werkzeug.serving import make_server

    @hunter.app.route("/api/window/show", methods=["POST"])
    def _show():
        if denial := server_control.control_denial(request, "127.0.0.1"):
            return jsonify({"error": denial}), 403
        desktop.show()
        return jsonify({"shown": True})

    hunter.prepare()
    updates.start()
    if not desktop.window:
        hunter._start_idle_watchdog_once()
    server = make_server("127.0.0.1", port, hunter.app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True, name="server").start()
    return f"http://127.0.0.1:{port}/"


def main() -> int:
    first = config.CFG.port
    if not claim(wait=20 if "--restarted" in sys.argv else 0):
        if not bring_to_front(first):
            message("Hunter is already open.")
        return 0
    log_to_file()
    print(f"Raxxla Hunter {VERSION}")
    versions.trying()
    other = who(first)
    if other:
        message("Another Hunter is already running on this computer, in your browser. Stop that one first: two at once would "
                "save over each other.")
        return 1

    desktop, failed = Desktop(), []

    def start() -> None:
        try:
            address = serve(desktop, free_port(first))
            if desktop.window:
                desktop.window.load_url(address)
            else:
                webbrowser.open(address)
        except BaseException as e:      # SystemExit too: prepare() raises it when saves can't be copied
            import traceback
            traceback.print_exc()
            failed.append(e)
            if versions.failed():       # an update that doesn't work: open the one before it
                versions.relaunch()
                return desktop.quit()
            message(f"Hunter could not start.\n\nWhat went wrong is in:\n{LOG}")
            desktop.quit()

    if not has_webview2():
        print("WebView2 is missing; using the browser")
        start()
        threading.Event().wait()
    import webview
    webview.settings["ALLOW_DOWNLOADS"] = True
    desktop.window = webview.create_window(TITLE, html=STARTING, width=1440, height=900, min_size=(800, 600), background_color="#0a0e1a")
    webview.start(start, gui="edgechromium" if sys.platform.startswith("win") else None,
                  private_mode=False, storage_path=str(FOLDER / "window"))
    if desktop.setup:
        hand_over(desktop.setup)
    return 1 if failed else 0


if __name__ == "__main__":
    code = main()
    sys.stdout and sys.stdout.flush()
    os._exit(code)      # the server's threads would hold the process open
