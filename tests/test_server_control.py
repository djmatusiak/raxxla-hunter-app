"""Process control: the gates, and the loop between the app and its launch page.

The app runs in one of two images on the same port — `app.py` and `standby.py` —
and hands the port to the other with `os.execv`. Stop does **not** exit: the
first version did, and it stranded the browser tab on a dead socket with no way
back except a terminal, which defeats the button. Something must always be
listening, because a page cannot start a server that isn't running.

Both control routes are gated twice:

* **the bind address** — an install reachable from the LAN (`host = "0.0.0.0"`,
  which is what someone running this for a second machine will set) must not
  hand out process control to the network;
* **the caller** — even bound to loopback, *any* web page open in your browser
  can POST to 127.0.0.1. That is textbook CSRF against a localhost tool, and the
  defence is a custom header, which a cross-origin form cannot set without a
  preflight this app never answers.

The most important assertion here is that a refused request never schedules the
exec. A test suite that could replace its own process image halfway through would
look like a passing run that quietly stopped early.
"""

from __future__ import annotations

import dataclasses
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as app_mod
import server_control
import standby as standby_mod
from tests.support import isolated_app

CONTROL = {"X-Raxxla-Control": "1"}


def bound(host: str):
    """Swap the bind address on the frozen config object."""
    return mock.patch.object(app_mod, "CFG", dataclasses.replace(app_mod.CFG, host=host))


def bind(host: str):
    """Started form of `bound`, for addCleanup."""
    p = bound(host)
    p.start()
    return p


def execed(hook) -> str:
    """The script name the exec hook was handed (`argv` is [python, path])."""
    hook.assert_called_once()
    return Path(hook.call_args[0][0][-1]).name


class ControlTestCase(unittest.TestCase):
    """Every test here stubs the exec hook. Nothing may really replace itself."""

    def setUp(self):
        patcher = mock.patch.object(server_control, "exec_after_response")
        self.exec_hook = patcher.start()
        self.addCleanup(patcher.stop)
        # CFG is a frozen dataclass, so the bind address is swapped by replacing
        # the whole object — and pinned even for the allowed cases, since a real
        # config.toml on this machine could bind anywhere.
        self.addCleanup(bind("127.0.0.1").stop)


class TestTheLoop(ControlTestCase):
    """app → standby → app, on one port, with the tab alive throughout."""

    def test_stop_becomes_the_launch_page_rather_than_exiting(self):
        with isolated_app() as (client, _):
            r = client.post("/api/server/stop", headers=CONTROL)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(execed(self.exec_hook), "standby.py")

    def test_the_launch_page_starts_the_app_again(self):
        with mock.patch.object(standby_mod, "CFG",
                               dataclasses.replace(standby_mod.CFG, host="127.0.0.1")):
            r = standby_mod.app.test_client().post("/api/server/start", headers=CONTROL)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(execed(self.exec_hook), "app.py")

    def test_restart_re_execs_the_app(self):
        with isolated_app() as (client, _):
            r = client.post("/api/server/restart", headers=CONTROL)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["restarting"])
        self.assertEqual(execed(self.exec_hook), "app.py")

    def test_both_images_answer_the_same_status_route(self):
        """One poller drives start, stop and restart, so `mode` is the switch."""
        with isolated_app() as (client, _):
            running = client.get("/api/server").get_json()
        with mock.patch.object(standby_mod, "CFG",
                               dataclasses.replace(standby_mod.CFG, host="127.0.0.1")):
            stopped = standby_mod.app.test_client().get("/api/server").get_json()
        self.assertEqual(running["mode"], "running")
        self.assertEqual(stopped["mode"], "standby")
        for key in ("pid", "started_at", "uptime", "host", "port", "controls"):
            self.assertIn(key, running)
            self.assertIn(key, stopped)

    def test_started_at_is_the_restart_witness_not_the_pid(self):
        """`execv` keeps the pid, so a pid comparison can never see a restart."""
        import os
        with isolated_app() as (client, _):
            info = client.get("/api/server").get_json()
        self.assertEqual(info["pid"], os.getpid())
        self.assertEqual(info["started_at"], app_mod._START_TIME)


class TestRefused(ControlTestCase):

    def test_a_lan_bound_install_refuses_even_a_local_caller(self):
        with bound("0.0.0.0"):
            with isolated_app() as (client, _):
                r = client.post("/api/server/restart", headers=CONTROL)
                self.assertEqual(r.status_code, 403)
                self.assertIn("0.0.0.0", r.get_json()["error"])
                # …and says so up front, so the buttons never render.
                self.assertFalse(client.get("/api/server").get_json()["controls"])
        self.exec_hook.assert_not_called()

    def test_a_request_from_another_machine_is_refused(self):
        with isolated_app() as (client, _):
            r = client.post("/api/server/stop", headers=CONTROL,
                            environ_overrides={"REMOTE_ADDR": "192.168.1.50"})
        self.assertEqual(r.status_code, 403)
        self.exec_hook.assert_not_called()

    def test_a_cross_origin_post_without_the_header_is_refused(self):
        """The CSRF case: a malicious page can POST to 127.0.0.1 all it likes,
        but it cannot set a custom header without a preflight we never answer."""
        with isolated_app() as (client, _):
            for route in ("/api/server/restart", "/api/server/stop"):
                with self.subTest(route=route):
                    r = client.post(route)
                    self.assertEqual(r.status_code, 403)
                    self.assertIn("X-Raxxla-Control", r.get_json()["error"])
        self.exec_hook.assert_not_called()

    def test_the_launch_page_is_gated_exactly_like_the_app(self):
        """Start is the one control reachable while the app is unloaded — it
        must not be the soft spot."""
        with mock.patch.object(standby_mod, "CFG",
                               dataclasses.replace(standby_mod.CFG, host="0.0.0.0")):
            r = standby_mod.app.test_client().post("/api/server/start", headers=CONTROL)
            self.assertEqual(r.status_code, 403)
        with mock.patch.object(standby_mod, "CFG",
                               dataclasses.replace(standby_mod.CFG, host="127.0.0.1")):
            r = standby_mod.app.test_client().post("/api/server/start")   # no header
            self.assertEqual(r.status_code, 403)
        self.exec_hook.assert_not_called()

    def test_a_refused_request_never_schedules_the_exec(self):
        """The one that matters: a bad gate would replace the test runner."""
        with bound("0.0.0.0"):
            with isolated_app() as (client, _):
                client.post("/api/server/restart", headers=CONTROL)
                client.post("/api/server/stop", headers=CONTROL)
        self.exec_hook.assert_not_called()


class TestImageBoundaries(unittest.TestCase):

    def test_the_launch_page_cannot_stop_anything(self):
        """standby is the floor. Quitting for real is Ctrl-C, which no page can
        do — offering a Stop here would just be a button that does nothing."""
        rules = {str(r) for r in standby_mod.app.url_map.iter_rules()}
        self.assertNotIn("/api/server/stop", rules)
        self.assertIn("/api/server/start", rules)

    def test_the_app_has_no_start_because_it_is_already_started(self):
        rules = {str(r) for r in app_mod.app.url_map.iter_rules()}
        self.assertNotIn("/api/server/start", rules)
        self.assertIn("/api/server/stop", rules)

    def test_the_launch_page_stays_cheap(self):
        """Its whole job is to hold the port with nothing loaded. Importing the
        parser or the catalogues here would defeat the point of unloading."""
        import inspect
        src = inspect.getsource(standby_mod)
        for heavy in ("import parser", "import canonn", "import sweep",
                      "import claims", "from parser", "import app"):
            self.assertNotIn(heavy, src)


if __name__ == "__main__":
    unittest.main()
