"""build_catalog: one dead source must not kill the server, and an offline
rebuild must not delete the catalog. Importers are faked; no network."""
import dataclasses
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build_catalog


class TestBuildCatalog(unittest.TestCase):
    def test_failed_source_is_reported_and_the_rest_still_run(self):
        ran = []
        dead = types.SimpleNamespace(main=lambda: sys.exit(1))
        fine = types.SimpleNamespace(main=lambda: ran.append(1))
        with mock.patch.dict(sys.modules, {"fake_dead": dead, "fake_fine": fine}), \
                mock.patch.object(build_catalog, "_STEPS", ["fake_dead", "fake_fine"]):
            with self.assertRaisesRegex(RuntimeError, "fake_dead"):
                build_catalog._run_steps(refresh=True)
        self.assertEqual(ran, [1])

    def test_offline_rebuild_keeps_the_existing_catalog(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "catalog.db"
            db.write_bytes(b"x")
            off = dataclasses.replace(build_catalog.CFG, network_enabled=False)
            with mock.patch.object(build_catalog, "CATALOG_DB", db), \
                    mock.patch.object(build_catalog, "CFG", off):
                with self.assertRaises(RuntimeError):
                    build_catalog.rebuild()
            self.assertTrue(db.exists())


if __name__ == "__main__":
    unittest.main()
