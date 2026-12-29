"""Moving saves out of the app folder, the shipped catalogue, and the game folder pick."""
import io
import json
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build_catalog
import config
import saves
from tests.support import isolated_app, no_network


def put(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class Folders(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.app = self.tmp / "app"
        lib = self.tmp / "library"
        self.cfg = config.Config(data_dir=self.app / "data", library_dir=lib, cache_dir=self.tmp / "down" / "edsm", **config.places(lib))
        usual = mock.patch.object(config, "_user_cache_dir", return_value=self.tmp / "down")
        usual.start()
        self.addCleanup(usual.stop)


class TestBringOver(Folders):
    def old_install(self):
        put(self.app / "userdata/colonisation_plans.json", "plans")
        put(self.app / "userdata/backups/plans-1.json", "backup")
        put(self.app / "cache/notes.json", "notes")
        put(self.app / "cache/raxxla-hunter.log", "log")
        put(self.app / "cache/edsm/sys__Sol.json", "sol")
        put(self.app / "cache/canonn/dump_1.json", "dump")
        put(self.app / "spanshRoutes/a.json", "route")
        put(self.app / "spanshRoutes/.gitkeep", "")
        put(self.app / "data/catalog.db", "catalogue")
        put(self.app / "avatar.png", "me")

    def test_everything_is_copied_and_nothing_is_taken_away(self):
        self.old_install()
        before = sorted(self.app.rglob("*"))
        self.assertEqual(saves.bring_over(self.cfg, self.app), 8)
        lib = self.cfg.library_dir
        for path, text in ((lib / "userdata/colonisation_plans.json", "plans"), (lib / "userdata/backups/plans-1.json", "backup"),
                           (lib / "state/notes.json", "notes"), (lib / "routes/a.json", "route"), (lib / "catalog.db", "catalogue"),
                           (lib / "avatar.png", "me"), (self.tmp / "down/edsm/sys__Sol.json", "sol"), (self.tmp / "down/canonn/dump_1.json", "dump")):
            self.assertEqual(path.read_text(encoding="utf-8"), text)
        self.assertEqual(sorted(self.app.rglob("*")), before)

    def test_only_once_so_a_deleted_note_stays_deleted(self):
        self.old_install()
        saves.bring_over(self.cfg, self.app)
        (self.cfg.state_dir / "notes.json").unlink()
        self.assertEqual(saves.bring_over(self.cfg, self.app), 0)
        self.assertFalse((self.cfg.state_dir / "notes.json").exists())

    def test_never_overwrites(self):
        self.old_install()
        put(self.cfg.userdata_dir / "colonisation_plans.json", "newer")
        saves.bring_over(self.cfg, self.app)
        self.assertEqual((self.cfg.userdata_dir / "colonisation_plans.json").read_text(), "newer")

    def test_a_failed_copy_stops_the_start_and_is_tried_again(self):
        self.old_install()
        with mock.patch.object(saves.shutil, "copy2", side_effect=OSError("disk full")), self.assertRaises(OSError):
            saves.bring_over(self.cfg, self.app)
        self.assertEqual(saves.bring_over(self.cfg, self.app), 8)

    def test_a_failed_download_copy_does_not(self):
        put(self.app / "cache/edsm/a.json")
        with mock.patch.object(saves.shutil, "copy2", side_effect=OSError):
            self.assertEqual(saves.bring_over(self.cfg, self.app), 0)

    def test_nothing_beside_the_app_leaves_no_marker(self):
        self.assertEqual(saves.bring_over(self.cfg, self.app), 0)
        self.assertFalse((self.cfg.library_dir / saves.MARKER).exists())

    def test_a_folder_you_chose_is_left_alone(self):
        self.old_install()
        cfg = replace(self.cfg, state_dir=self.tmp / "mine")
        saves.bring_over(cfg, self.app)
        self.assertFalse((self.tmp / "mine").exists())


class TestCatalogue(Folders):
    def test_a_build_cut_short_is_not_taken_for_finished(self):
        db = self.tmp / "catalog.db"
        with mock.patch.object(build_catalog, "CATALOG_DB", db):
            self.assertTrue(build_catalog.unfinished())
            db.touch()
            self.assertFalse(build_catalog.unfinished())
            build_catalog._flag().touch()
            self.assertTrue(build_catalog.unfinished())
            with mock.patch.object(build_catalog, "_run_steps", side_effect=lambda **k: db.touch()):
                build_catalog.rebuild()
            self.assertFalse(build_catalog.unfinished())

    def test_only_what_failed_is_tried_again(self):
        db, ran = self.tmp / "c.db", []

        def steps(refresh, steps=None):
            db.touch()
            ran.append(steps)
            if len(ran) < 3:
                raise build_catalog.SourcesFailed(["import_gec_sites"])
        with mock.patch.object(build_catalog, "CATALOG_DB", db), mock.patch.object(build_catalog, "_run_steps", side_effect=steps), \
                mock.patch.object(build_catalog, "_require_network"):
            for _ in range(2):
                self.assertRaises(RuntimeError, build_catalog.finish)
                self.assertTrue(build_catalog.unfinished())
            build_catalog.finish()
            self.assertFalse(build_catalog.unfinished())
        self.assertEqual(ran, [None, ["import_gec_sites"], ["import_gec_sites"]])

    def test_two_builds_never_run_together(self):
        with build_catalog._building, self.assertRaisesRegex(RuntimeError, "already"):
            build_catalog._run_steps(refresh=False, steps=[])
        with build_catalog._building, self.assertRaisesRegex(RuntimeError, "already"):
            build_catalog.rebuild()


class TestPlaces(unittest.TestCase):
    def test_saves_follow_the_library(self):
        cfg = config.load(env={"RAXXLA_LIBRARY_DIR": "/lib", "RAXXLA_ROUTES_DIR": "/routes"}, config_file=Path("/none"))
        self.assertEqual((cfg.state_dir, cfg.catalog_db, cfg.routes_dir), (Path("/lib/state"), Path("/lib/catalog.db"), Path("/routes")))

    def test_nothing_of_yours_is_kept_beside_the_code(self):
        cfg = config.load(env={}, config_file=Path("/none"))
        for p in (cfg.state_dir, cfg.routes_dir, cfg.visited_csv, cfg.catalog_db, cfg.userdata_dir, cfg.cache_dir):
            self.assertFalse(p.is_relative_to(config.APP_DIR), p)

    def test_printing_survives_an_old_code_page(self):
        out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", None):
            config.plain_output()
            print("id64 → name")


class TestGameFolder(Folders):
    HEAD = {"X-Raxxla-Control": "1"}

    def setUp(self):
        super().setUp()
        p = mock.patch.object(config, "_picked_file", return_value=self.tmp / "settings" / "journal_folder.json")
        p.start()
        self.addCleanup(p.stop)
        self.game = put(self.tmp / "Saved Games/Frontier Developments/Elite Dangerous/Journal.2026-01-01T000000.01.log").parent

    def test_a_folder_above_the_journals_will_do(self):
        for folder in (self.game, self.game.parent, self.tmp / "Saved Games", self.tmp):
            self.assertEqual(config.journals_in(folder), self.game)
        self.assertIsNone(config.journals_in(self.app))

    def test_pick_is_remembered_and_forgotten(self):
        with isolated_app() as (client, _), no_network():
            r = client.post("/api/journal-folder", json={"path": f'"{self.game.parent}"'}, headers=self.HEAD)
            self.assertEqual(r.status_code, 200, r.data)
            self.assertEqual(config.load(env={}).journal_dir, self.game.resolve())
            self.assertEqual(config.load(env={"RAXXLA_JOURNAL_DIR": "/env"}).journal_dir, Path("/env"))
            self.assertTrue(client.get("/api/journal-folder").get_json()["picked"])
            client.post("/api/journal-folder", json={"path": None}, headers=self.HEAD)
            self.assertIsNone(config.picked_journal_dir())

    def test_a_wrong_folder_is_refused_with_a_reason(self):
        with isolated_app() as (client, _):
            for bad in (str(self.app), "", "::nope::"):
                r = client.post("/api/journal-folder", json={"path": bad}, headers=self.HEAD)
                self.assertEqual(r.status_code, 400)
                self.assertIn("Journal.", r.get_json()["error"])
        self.assertIsNone(config.picked_journal_dir())

    def test_other_pages_cannot_pick_or_open_the_window(self):
        with isolated_app() as (client, _), mock.patch("app.subprocess.run") as run:
            self.assertEqual(client.post("/api/journal-folder", json={"path": str(self.game)}).status_code, 403)
            self.assertEqual(client.post("/api/journal-folder/browse").status_code, 403)
            run.assert_not_called()

    def test_browse_gives_back_the_folder(self):
        with isolated_app() as (client, _), mock.patch("app.subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="C:/Spiele/Größe".encode())
            self.assertEqual(client.post("/api/journal-folder/browse", headers=self.HEAD).get_json(), {"path": "C:/Spiele/Größe"})
            run.return_value = mock.Mock(returncode=1, stdout=b"")
            self.assertEqual(client.post("/api/journal-folder/browse", headers=self.HEAD).status_code, 500)

    def test_a_damaged_pick_is_ignored(self):
        put(config._picked_file(), "[1")
        self.assertIsNone(config.picked_journal_dir())
        put(config._picked_file(), json.dumps([1]))
        self.assertIsNone(config.picked_journal_dir())


if __name__ == "__main__":
    unittest.main()
