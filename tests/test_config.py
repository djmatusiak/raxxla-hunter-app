"""Per-install configuration resolution.

The app is meant to be handed to squadmates on other machines, so the values
that used to be hard-coded to one Proton prefix now come from here. These tests
pin the precedence chain and, importantly, that a *missing* Elite install is a
reportable state rather than a crash.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config as config_mod


def write_toml(body: str) -> Path:
    d = Path(tempfile.mkdtemp(prefix="rh-cfg-"))
    p = d / "config.toml"
    p.write_text(body)
    return p


class TestDefaults(unittest.TestCase):

    def test_bundled_defaults_are_relative_to_the_app(self):
        cfg = config_mod.Config()
        self.assertEqual(cfg.data_dir.name, "data")
        self.assertEqual(cfg.cache_dir.parts[-2:], ("cache", "edsm"))

    def test_missing_game_install_is_not_an_error(self):
        """A user without Elite on this box must still get a usable Config."""
        cfg = config_mod.Config(journal_dir=None)
        self.assertIsNone(cfg.journal_dir)
        self.assertFalse(cfg.describe()["journal_dir_exists"])

    def test_describe_never_leaks_an_api_key(self):
        cfg = config_mod.Config(providers=(
            config_mod.ProviderConfig("inara", api_key="super-secret"),))
        blob = repr(cfg.describe())
        self.assertNotIn("super-secret", blob)
        self.assertTrue(cfg.describe()["providers"][0]["has_key"])


class TestTomlLayer(unittest.TestCase):

    def test_paths_and_scalars_override_defaults(self):
        p = write_toml('commander = "TESTCMDR"\nport = 9999\n'
                       '[paths]\ndata_dir = "/tmp/rh-data"\n')
        cfg = config_mod.load(env={}, config_file=p)
        self.assertEqual(cfg.commander, "TESTCMDR")
        self.assertEqual(cfg.port, 9999)
        self.assertEqual(cfg.data_dir, Path("/tmp/rh-data"))
        self.assertIn("config.toml", cfg.source)

    def test_switching_one_provider_off_leaves_the_others_on(self):
        p = write_toml('[providers.updates]\nenabled = false\n')
        cfg = config_mod.load(env={}, config_file=p)
        self.assertFalse(cfg.provider("updates").enabled)
        self.assertTrue(cfg.provider_enabled("edsm") and cfg.provider_enabled("spansh"))

    def test_providers_can_be_disabled(self):
        p = write_toml('[providers.edsm]\nenabled = false\n'
                       '[providers.spansh]\nenabled = true\n')
        cfg = config_mod.load(env={}, config_file=p)
        self.assertFalse(cfg.provider_enabled("edsm"))
        self.assertTrue(cfg.provider_enabled("spansh"))

    def test_global_kill_switch_beats_per_provider_enable(self):
        p = write_toml("network_enabled = false\n[providers.edsm]\nenabled = true\n")
        cfg = config_mod.load(env={}, config_file=p)
        self.assertFalse(cfg.provider_enabled("edsm"),
                         "network_enabled=false must veto every provider")

    def test_api_key_can_come_from_an_env_var(self):
        """So keys need not be written into a file that might get shared."""
        p = write_toml('[providers.inara]\napi_key = "$MY_INARA_KEY"\n')
        cfg = config_mod.load(env={}, config_file=p)
        import os
        os.environ["MY_INARA_KEY"] = "from-env"
        try:
            cfg = config_mod.load(env={}, config_file=p)
            self.assertEqual(cfg.provider("inara").api_key, "from-env")
        finally:
            del os.environ["MY_INARA_KEY"]

    def test_malformed_toml_is_ignored_rather_than_fatal(self):
        p = write_toml("this is not = = valid toml [[[")
        cfg = config_mod.load(env={}, config_file=p)
        self.assertIsInstance(cfg, config_mod.Config)

    def test_missing_file_is_fine(self):
        cfg = config_mod.load(env={}, config_file=Path("/nonexistent/config.toml"))
        self.assertIsInstance(cfg, config_mod.Config)


class TestEnvLayer(unittest.TestCase):

    def test_env_beats_toml(self):
        p = write_toml('[paths]\ndata_dir = "/tmp/from-toml"\n')
        cfg = config_mod.load(env={"RAXXLA_DATA_DIR": "/tmp/from-env"},
                              config_file=p)
        self.assertEqual(cfg.data_dir, Path("/tmp/from-env"))

    def test_offline_switch(self):
        cfg = config_mod.load(env={"RAXXLA_OFFLINE": "1"}, config_file=None)
        self.assertFalse(cfg.network_enabled)
        self.assertFalse(cfg.provider_enabled("edsm"))

    def test_commander_override(self):
        cfg = config_mod.load(env={"RAXXLA_COMMANDER": "SOMEONE"}, config_file=None)
        self.assertEqual(cfg.commander, "SOMEONE")

    def test_bad_port_is_ignored_not_fatal(self):
        cfg = config_mod.load(env={"RAXXLA_PORT": "not-a-number"}, config_file=None)
        self.assertEqual(cfg.port, config_mod.Config().port)


class TestFreshInstall(unittest.TestCase):
    """A squadmate's first launch: no journals, no cache, nothing detected.

    Every route must still answer. A new user should meet a diagnostic, not a
    traceback — this is the whole point of making the paths configurable.
    """

    ROUTES = ["/api/summary", "/api/galaxy", "/api/systems", "/api/anomaly-log",
              "/api/survey-gaps", "/api/canon", "/api/routes", "/api/stats",
              "/api/codex", "/api/lore", "/api/nonhuman", "/api/config"]

    def test_every_route_answers_with_an_empty_install(self):
        from tests.support import fixture_model, isolated_app, no_network
        empty = fixture_model(systems={})
        with isolated_app(empty) as (client, _tmp):
            for url in self.ROUTES:
                with self.subTest(route=url):
                    with no_network():
                        r = client.get(url)
                    self.assertEqual(r.status_code, 200,
                                     f"{url} failed on a fresh install")

    def test_config_route_reports_a_missing_install(self):
        from tests.support import isolated_app, no_network
        import json
        with isolated_app() as (client, _tmp):
            with no_network():
                body = json.loads(client.get("/api/config").data)
        self.assertIn("journal_dir_exists", body)
        self.assertIn("config_paths_searched", body)


class TestProviderConfigIsHonoured(unittest.TestCase):
    """Config that doesn't change behaviour is worse than no config — a user who
    disables EDSM and still sees EDSM traffic has been lied to."""

    def _with_providers(self, **enabled):
        import app as app_mod
        import config as cfg_mod
        provs = tuple(cfg_mod.ProviderConfig(n, enabled=e) for n, e in enabled.items())
        return cfg_mod.replace(cfg_mod.CFG, providers=provs)

    def test_disabled_edsm_blocks_the_fetch(self):
        import app as app_mod
        import config as cfg_mod
        from tests.support import fake_network, isolated_app
        saved = (app_mod.CFG, cfg_mod.CFG)
        patched = self._with_providers(edsm=False, spansh=True)
        app_mod.CFG = patched
        try:
            with isolated_app() as (client, _tmp):
                with fake_network(b"{}") as attempts:
                    client.get("/api/edsm/system/Nowhere%20Cached?fetch=1")
                self.assertEqual(attempts, [],
                                 "EDSM disabled in config must stop the call")
        finally:
            app_mod.CFG, cfg_mod.CFG = saved

    def test_enabled_edsm_still_fetches(self):
        import app as app_mod
        import config as cfg_mod
        from tests.support import fake_network, isolated_app
        saved = app_mod.CFG
        app_mod.CFG = self._with_providers(edsm=True, spansh=True)
        try:
            with isolated_app() as (client, _tmp):
                with fake_network(b"{}") as attempts:
                    client.get("/api/edsm/system/Nowhere%20Cached?fetch=1")
                self.assertGreater(len(attempts), 0)
        finally:
            app_mod.CFG = saved

    def test_global_kill_switch_stops_everything(self):
        import app as app_mod
        import config as cfg_mod
        from tests.support import fake_network, isolated_app
        saved = app_mod.CFG
        app_mod.CFG = cfg_mod.replace(cfg_mod.CFG, network_enabled=False)
        try:
            with isolated_app() as (client, _tmp):
                with fake_network(b"{}") as attempts:
                    client.get("/api/edsm/system/Nowhere%20Cached?fetch=1")
                    client.get("/api/spansh/system/Nowhere%20Cached?fetch=1")
                self.assertEqual(attempts, [])
        finally:
            app_mod.CFG = saved


class TestDetection(unittest.TestCase):
    """Auto-detect must generalise beyond the original hard-coded prefix."""

    def test_detection_returns_a_path_or_none(self):
        for fn in (config_mod.detect_journal_dir, config_mod.detect_visited_cache_dir):
            got = fn()
            self.assertTrue(got is None or isinstance(got, Path))

    def test_journal_and_visited_trees_are_distinct(self):
        """They live in different subtrees (Saved Games vs AppData/Local) and are
        independently absent — conflating them was a real hazard."""
        j, v = config_mod.detect_journal_dir(), config_mod.detect_visited_cache_dir()
        if j and v:
            self.assertNotEqual(j, v)

    def test_steam_library_scan_is_deduped(self):
        libs = config_mod._steam_libraries()
        self.assertEqual(len(libs), len({str(p) for p in libs}))


if __name__ == "__main__":
    unittest.main()
