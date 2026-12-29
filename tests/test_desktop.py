"""Hunter as an app (desktop.py). No window, process or real folder is touched."""
import socket
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build_app
import desktop
import server_control
from tests.support import isolated_app

HEAD = {"X-Raxxla-Control": "1"}


class TestInTheApp(unittest.TestCase):
    def setUp(self):
        self.app = mock.Mock()
        p = mock.patch.object(server_control, "DESKTOP", self.app)
        p.start()
        self.addCleanup(p.stop)

    def test_restart_is_the_apps_own(self):
        with isolated_app() as (client, _), mock.patch.object(server_control.threading, "Timer") as timer, \
                mock.patch.object(server_control, "exec_after_response") as script:
            self.assertEqual(client.post("/api/server/restart", headers=HEAD).status_code, 200)
        self.assertIs(timer.call_args.args[1], self.app.restart)
        script.assert_not_called()

    def test_stop_never_leaves_a_launch_page_behind(self):
        with isolated_app() as (client, _), mock.patch.object(server_control, "exec_after_response") as script:
            self.assertEqual(client.post("/api/server/stop", headers=HEAD).status_code, 409)
            self.assertTrue(client.get("/api/server").get_json()["desktop"])
        script.assert_not_called()

    def test_folders_are_picked_in_the_apps_window(self):
        with isolated_app() as (client, _), mock.patch("app.subprocess.run") as run:
            self.app.pick_folder.return_value = "C:/x"
            self.assertEqual(client.post("/api/journal-folder/browse", headers=HEAD).get_json(), {"path": "C:/x"})
            self.app.pick_folder.side_effect = OSError
            self.assertEqual(client.post("/api/journal-folder/browse", headers=HEAD).status_code, 500)
            run.assert_not_called()


class TestStarting(unittest.TestCase):
    def test_a_taken_port_is_stepped_over(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            taken = s.getsockname()[1]
            self.assertGreater(desktop.free_port(taken), taken)

    def test_something_else_on_the_port_is_not_taken_for_hunter(self):
        for body in (b"[1]", b"<html>", b"{}"):
            with mock.patch.object(desktop.urllib.request, "urlopen") as get:
                get.return_value.__enter__.return_value.read.return_value = body
                self.assertIsNone(desktop.who(1))

    def test_a_second_one_only_wakes_the_first(self):
        with mock.patch.object(desktop, "claim", return_value=False), mock.patch.object(desktop, "bring_to_front", return_value=True) as front, \
                mock.patch.object(desktop, "serve") as serve, mock.patch.object(desktop, "log_to_file") as log:
            self.assertEqual(desktop.main(), 0)
        front.assert_called_once()
        serve.assert_not_called()
        log.assert_not_called()     # it would take the running one's log away

    def test_refuses_beside_a_browser_hunter(self):
        with mock.patch.object(desktop, "claim", return_value=True), mock.patch.object(desktop, "log_to_file"), \
                mock.patch.object(desktop, "who", return_value={"mode": "running"}), mock.patch.object(desktop, "message") as said, \
                mock.patch.object(desktop, "serve") as serve:
            self.assertEqual(desktop.main(), 1)
        said.assert_called_once()
        serve.assert_not_called()


class TestWhatShips(unittest.TestCase):
    def test_nothing_personal_and_nothing_missing(self):
        for item in build_app.DATA:
            self.assertTrue((build_app.ROOT / item).exists(), item)
        self.assertNotIn("data", build_app.DATA)
        self.assertFalse([i for i in build_app.DATA if "id64_names" in i or "ggg_catalog.json" in i or "hotspot" in i or "catalog.db" in i or i.startswith("tests")])

    def test_every_catalogue_step_ships(self):
        import build_catalog
        for step in build_catalog._STEPS:
            self.assertIn(f"scripts/{step}.py", build_app.DATA)

    def test_a_catalogue_we_may_not_pass_on_stops_the_build(self):
        import contextlib, sqlite3, tempfile
        for extra, ok in (("", True), ("INSERT INTO green_gas_giants VALUES (1)", False), ("INSERT INTO scenic_sites VALUES (1)", False)):
            with tempfile.TemporaryDirectory() as d:
                path = Path(d) / "c.db"
                with contextlib.closing(sqlite3.connect(path)) as db:
                    for t in ("green_gas_giants", "xeno_sites", "tourist_beacons", "scenic_sites"):
                        db.execute(f"CREATE TABLE {t} (visited INTEGER)")
                    db.execute(extra) if extra else None
                    db.commit()
                if ok:
                    build_app.check_seed(path)
                else:
                    self.assertRaises(SystemExit, build_app.check_seed, path)

    def test_the_shell_holds_none_of_hunter(self):
        import ast
        ours = {p.stem for p in build_app.ROOT.glob("*.py")} - {"versions"}
        for f in build_app.SHELL_FILES:
            for node in ast.walk(ast.parse((build_app.ROOT / f).read_text(encoding="utf-8"))):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module] if isinstance(node, ast.ImportFrom) else []
                self.assertFalse(ours & set(names), f)

    def test_a_new_library_needs_a_new_shell(self):
        """If this fails: add it to LIBRARIES, and raise SHELL in versions.py and NEEDS_SHELL in version.py."""
        import ast
        have = {n.split(".")[0] for n in build_app.LIBRARIES} | sys.stdlib_module_names | {"edtslib", "RegionMap"}
        files = [*build_app.ROOT.glob("*.py"), *(build_app.ROOT / d for d in build_app.DATA if d.endswith(".py"))]
        have |= {f.stem for f in files}
        for f in files:
            for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                    [node.module] if isinstance(node, ast.ImportFrom) and not node.level else []
                for n in names:
                    self.assertIn(n.split(".")[0], have, f.name)

    def test_a_kept_shell_is_used_again_until_it_changes(self):
        import json, tempfile
        with tempfile.TemporaryDirectory() as d, mock.patch.object(build_app, "KEPT", Path(d)), mock.patch.object(build_app, "run") as run, \
                mock.patch("builtins.print"):
            note = Path(d) / "made_from.json"
            note.write_text(json.dumps(build_app.made_from()))
            self.assertEqual(build_app.shell(), Path(d) / build_app.NAME)
            note.write_text("{}")
            self.assertRaises(SystemExit, build_app.shell)
        run.assert_not_called()

    def test_this_shell_can_run_this_code(self):
        import version
        import versions
        self.assertLessEqual(version.NEEDS_SHELL, versions.SHELL)
        self.assertEqual(versions.about(build_app.ROOT), (version.VERSION, version.NEEDS_SHELL))

    def test_the_installer_knows_the_running_app(self):
        self.assertIn(f"AppMutex={desktop.MUTEX}", (build_app.ROOT / "scripts/installer.iss").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
