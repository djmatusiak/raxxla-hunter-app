"""carrier_watch — Spansh lookup + EDDN matching for tracked carriers. No
network, and the sightings store is redirected to a temp dir (a write-path
test must never touch the real cache)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import carrier_watch

CS = "A1A-B2B"
MID = 3706301952
WATCH = {CS: MID}


class TempStore(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        p = Path(self._tmp.name)
        self._patches = [mock.patch.object(carrier_watch, "_STORE", p / "s.json"),
                         mock.patch.object(carrier_watch, "_SETTINGS", p / "w.json")]
        for x in self._patches:
            x.start()

    def tearDown(self):
        for x in self._patches:
            x.stop()
        self._tmp.cleanup()


class TestMatch(unittest.TestCase):
    def test_signal_names_the_carrier_and_its_system(self):
        msg = {"$schemaRef": "https://eddn.edcd.io/schemas/fsssignaldiscovered/1",
               "message": {"event": "FSSSignalDiscovered", "timestamp": "2026-12-18T10:00:00Z",
                           "StarSystem": "HIP 17465", "SystemAddress": 1, "StarPos": [1, 2, 3],
                           "signals": [
                               {"timestamp": "2026-12-18T10:00:01Z", "SignalName": "Some Beacon"},
                               {"timestamp": "2026-12-18T10:00:02Z", "IsStation": True,
                                "SignalName": "[T3ST] TEA ROOM(XENO) A1A-B2B", "SignalType": "FleetCarrier"}]}}
        [s] = carrier_watch.match(msg, WATCH)
        self.assertEqual((s["callsign"], s["system"], s["ts"]), (CS, "HIP 17465", "2026-12-18T10:00:02Z"))
        self.assertEqual(s["name"], "[T3ST] TEA ROOM(XENO)")
        self.assertEqual(s["star_pos"], [1, 2, 3])

    def test_journal_carrier_jump_by_station_or_market_id(self):
        for station, mid in ((CS, None), ("SOMETHING", MID)):
            msg = {"$schemaRef": "https://eddn.edcd.io/schemas/journal/1",
                   "message": {"event": "CarrierJump", "timestamp": "t", "StarSystem": "Sol",
                               "StarPos": [0, 0, 0], "SystemAddress": 2, "StationName": station,
                               "MarketID": mid}}
            [s] = carrier_watch.match(msg, WATCH)
            self.assertEqual((s["callsign"], s["system"]), (CS, "Sol"))

    def test_commodity_by_market_id(self):
        msg = {"$schemaRef": "https://eddn.edcd.io/schemas/commodity/3",
               "message": {"systemName": "Crucis Sector DL-Y d123", "stationName": CS,
                           "marketId": MID, "timestamp": "t", "commodities": []}}
        [s] = carrier_watch.match(msg, WATCH)
        self.assertEqual(s["system"], "Crucis Sector DL-Y d123")
        self.assertIsNone(s["star_pos"])

    def test_other_carriers_and_fcmaterials_ignored(self):
        other = {"$schemaRef": "https://eddn.edcd.io/schemas/journal/1",
                 "message": {"event": "Docked", "StarSystem": "Sol", "StationName": "ABC-123", "MarketID": 9}}
        fcm = {"$schemaRef": "https://eddn.edcd.io/schemas/fcmaterials_journal/1",
               "message": {"MarketID": MID, "CarrierName": "x", "CarrierID": CS}}
        self.assertEqual(carrier_watch.match(other, WATCH), [])
        self.assertEqual(carrier_watch.match(fcm, WATCH), [])


class TestRecord(TempStore):
    def test_stays_fold_moves_append_late_reports_dropped(self):
        r = carrier_watch.record
        self.assertTrue(r(CS, "A", "2026-12-18T01:00:00Z", "eddn:signal"))
        self.assertFalse(r(CS, "A", "2026-12-18T02:00:00Z", "eddn:market"))
        self.assertTrue(r(CS, "B", "2026-12-18T03:00:00Z", "eddn:signal"))
        self.assertFalse(r(CS, "A", "2026-12-18T02:30:00Z", "spansh"))  # older than the move
        s = carrier_watch.all_sightings()[CS]["sightings"]
        self.assertEqual([(x["system"], x["first"], x["last"]) for x in s],
                         [("A", "2026-12-18T01:00:00Z", "2026-12-18T02:00:00Z"),
                          ("B", "2026-12-18T03:00:00Z", "2026-12-18T03:00:00Z")])

    def test_enabled_defaults_off(self):
        self.assertFalse(carrier_watch.enabled())
        carrier_watch.set_enabled(True)
        self.assertTrue(carrier_watch.enabled())


class TestSpansh(TempStore):
    def test_picks_the_station_named_as_the_callsign(self):
        results = [{"record": {"name": "A1A-B2B Sector", "system_name": "x"}},
                   {"record": {"name": CS, "system_name": "Crucis Sector DL-Y d123", "market_id": MID}}]
        self.assertEqual(carrier_watch.spansh_record(results, CS)["market_id"], MID)

    def test_locate_records_a_sighting(self):
        data = {"results": [{"record": {"name": CS, "system_name": "Crucis Sector DL-Y d123",
                                        "market_id": MID, "carrier_name": "[T3ST] TEA ROOM(XENO)",
                                        "updated_at": "2026-12-18 08:23:20+00", "system_x": 95.1875,
                                        "system_y": 10.34375, "system_z": 58.46875}}]}
        with mock.patch.object(carrier_watch, "CFG", mock.Mock(provider_enabled=lambda n: True)), \
                mock.patch.object(carrier_watch.net_gateway, "fetch_json", return_value=data) as f:
            out = carrier_watch.locate(CS)
        f.assert_called_once()
        self.assertEqual((out["system"], out["seen_at"]), ("Crucis Sector DL-Y d123", "2026-12-18T08:23:20Z"))
        c = carrier_watch.all_sightings()[CS]
        self.assertEqual((c["market_id"], c["sightings"][-1]["source"]), (MID, "spansh"))

    def test_locate_refuses_when_spansh_is_off(self):
        with mock.patch.object(carrier_watch, "CFG", mock.Mock(provider_enabled=lambda n: False)), \
                mock.patch.object(carrier_watch.net_gateway, "fetch_json") as f:
            with self.assertRaises(RuntimeError):
                carrier_watch.locate(CS)
        f.assert_not_called()


class TestWatcherIdle(unittest.TestCase):
    def test_nothing_tracked_means_nothing_handled(self):
        self.assertFalse(carrier_watch.Watcher(lambda: {})._handle(b"junk"))
        self.assertTrue(carrier_watch.Watcher(lambda: {CS: MID})._handle(b"junk"))

    def test_never_connects_while_nothing_is_tracked(self):
        class Fake:  # stands in for pyzmq; any use of it is a connection attempt
            def __getattr__(self, name):
                raise AssertionError("touched the relay")
        w = carrier_watch.Watcher(lambda: {})
        w._stop.wait = lambda _s: w._stop.set()
        with mock.patch.dict(sys.modules, {"zmq": Fake()}):
            w._run()
        self.assertFalse(w.status["connected"])


if __name__ == "__main__":
    unittest.main()
