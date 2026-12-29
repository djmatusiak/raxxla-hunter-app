"""The carrier tritium ledger — what the journal can prove, and what it can't.

The whole design rests on one asymmetry, so these tests pin both halves of it:

* The **tank** is stated outright by ``CarrierStats``/``CarrierDepositFuel``, so
  it must never need user input.
* The **reserve** cannot be derived at all — a commander selling into your buy
  order writes nothing to your journal — so it must never render as a confident
  0, and a baseline plus journal movements must track it exactly.

The costly mistakes both live in the middle: crediting ``CarrierDepositFuel``
against the reserve (it draws from the *ship's* hold, so pairing it with the
``toship`` transfer that fed it double-counts every top-up), and crediting
``MiningRefined`` to the carrier (it refines into the ship; only a
``CargoTransfer … tocarrier`` puts it aboard).
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import carrier_fuel


def records(*events) -> list[dict]:
    out: list[dict] = []
    for ev in events:
        carrier_fuel.append(out, ev)
    return out


def stats(ts, level):
    return {"event": "CarrierStats", "timestamp": ts, "FuelLevel": level,
            "Callsign": "C3C-D4D"}


def deposit(ts, amount, total):
    return {"event": "CarrierDepositFuel", "timestamp": ts, "CarrierID": 1,
            "Amount": amount, "Total": total}


def transfer(ts, count, direction):
    return {"event": "CargoTransfer", "timestamp": ts,
            "Transfers": [{"Type": "tritium", "Count": count, "Direction": direction}]}


def refined(ts):
    return {"event": "MiningRefined", "timestamp": ts,
            "Type": "$tritium_name;", "Type_Localised": "Tritium"}


def cargo(ts, count):
    inv = [{"Name": "tritium", "Count": count, "Stolen": 0}] if count else []
    return {"event": "Cargo", "timestamp": ts, "Vessel": "Ship",
            "Count": count, "Inventory": inv}


class TestCollect(unittest.TestCase):

    def test_only_tritium_is_collected(self):
        self.assertIsNone(carrier_fuel.collect(
            {"event": "MiningRefined", "timestamp": "t", "Type": "$painite_name;"}))
        self.assertIsNone(carrier_fuel.collect(
            {"event": "CargoTransfer", "timestamp": "t",
             "Transfers": [{"Type": "painite", "Count": 5, "Direction": "tocarrier"}]}))
        self.assertIsNotNone(carrier_fuel.collect(refined("t")))

    def test_tritium_is_recognised_under_every_journal_spelling(self):
        # Bare in CargoTransfer, symbol-wrapped in MiningRefined, localised in
        # the same event's *_Localised twin.
        for name in ("tritium", "$tritium_name;", "Tritium"):
            self.assertTrue(carrier_fuel._is_tritium(name), name)

    def test_an_empty_cargo_hold_is_a_reading_not_a_gap(self):
        # A Cargo event with no tritium line is the only evidence a hold you'd
        # filled is now empty. Dropping it leaves the last non-zero reading
        # standing forever — which is exactly what it did on first writing.
        recs = records(cargo("t1", 1196), transfer("t2", 1196, "tocarrier"), cargo("t3", 0))
        self.assertEqual(carrier_fuel.fold(recs)["ship_hold"], 0)

    def test_repeated_identical_readings_are_dropped(self):
        # CarrierStats fires hundreds of times while parked; only transitions
        # carry information, and these records live in the model all session.
        recs = records(stats("t1", 732), stats("t2", 732), stats("t3", 732), stats("t4", 642))
        self.assertEqual([r["v"] for r in recs if r["k"] == "tank"], [732, 642])


class TestTank(unittest.TestCase):

    def test_tank_is_derived_with_no_user_input(self):
        led = carrier_fuel.fold(records(stats("2026-07-30T14:49:22Z", 195)))
        self.assertEqual(led["tank"], 195)

    def test_a_deposit_states_the_tank_after_it(self):
        # The real sequence: 195 in the tank, 805 t deposited, tank now 1000.
        led = carrier_fuel.fold(records(
            stats("2026-07-30T14:49:22Z", 195),
            deposit("2026-07-30T14:50:55Z", 805, 1000)))
        self.assertEqual(led["tank"], 1000)

    def test_the_latest_reading_wins_not_the_largest(self):
        led = carrier_fuel.fold(records(stats("t1", 1000), stats("t2", 284)))
        self.assertEqual(led["tank"], 284)


class TestReserve(unittest.TestCase):

    def test_an_underivable_reserve_is_none_not_zero(self):
        led = carrier_fuel.fold(records(stats("t1", 500), transfer("t2", 100, "tocarrier")))
        self.assertIsNone(led["reserve"])
        self.assertFalse(led["reserve_known"])
        self.assertIsNone(led["aboard"])

    def test_a_baseline_plus_later_movements_tracks_exactly(self):
        recs = records(transfer("t5", 391, "tocarrier"), transfer("t6", 100, "toship"))
        led = carrier_fuel.fold(recs, {"reserve": 2905, "timestamp": "t4"})
        self.assertEqual(led["reserve"], 2905 + 391 - 100)
        self.assertEqual(led["loaded_since"], 391)
        self.assertEqual(led["unloaded_since"], 100)

    def test_movements_before_the_baseline_are_not_re_applied(self):
        # The baseline is a statement about a moment; history behind it is
        # already contained in the number the commander gave.
        recs = records(transfer("t1", 5000, "tocarrier"), transfer("t9", 391, "tocarrier"))
        led = carrier_fuel.fold(recs, {"reserve": 2905, "timestamp": "t5"})
        self.assertEqual(led["reserve"], 2905 + 391)

    def test_depositing_fuel_does_not_touch_the_reserve(self):
        # CarrierDepositFuel draws from the SHIP's hold. The `toship` transfer
        # that fed it already debited the reserve; charging it twice was the
        # bug that put a real commander's history 20,000 t adrift.
        recs = records(transfer("t5", 1196, "toship"), deposit("t6", 805, 1000))
        led = carrier_fuel.fold(recs, {"reserve": 4101, "timestamp": "t4"})
        self.assertEqual(led["reserve"], 4101 - 1196)
        self.assertEqual(led["deposited_since"], 805)

    def test_mining_fills_the_ship_not_the_carrier(self):
        # Refining puts tritium in your cargo rack. Only the transfer moves it
        # aboard — crediting the refine hands you fuel you can't burn.
        recs = records(refined("t5"), refined("t6"), refined("t7"))
        led = carrier_fuel.fold(recs, {"reserve": 100, "timestamp": "t4"})
        self.assertEqual(led["mined_since"], 3)
        self.assertEqual(led["reserve"], 100)

    def test_mining_then_transferring_does_move_it_aboard(self):
        recs = records(refined("t5"), refined("t6"), transfer("t7", 2, "tocarrier"))
        led = carrier_fuel.fold(recs, {"reserve": 100, "timestamp": "t4"})
        self.assertEqual(led["mined_since"], 2)
        self.assertEqual(led["reserve"], 102)

    def test_reserve_never_goes_negative(self):
        recs = records(transfer("t5", 900, "toship"))
        led = carrier_fuel.fold(recs, {"reserve": 100, "timestamp": "t4"})
        self.assertEqual(led["reserve"], 0)

    def test_aboard_is_tank_plus_reserve(self):
        recs = records(stats("t5", 1000))
        led = carrier_fuel.fold(recs, {"reserve": 2905, "timestamp": "t4"})
        self.assertEqual(led["aboard"], 3905)


class TestBaselineStore(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rh-fuel-"))
        self._saved = carrier_fuel._STORE
        carrier_fuel._STORE = self.tmp / "carrier_fuel.json"

    def tearDown(self):
        carrier_fuel._STORE = self._saved

    def test_round_trips(self):
        self.assertIsNone(carrier_fuel.load_baseline())
        carrier_fuel.set_baseline(2905)
        self.assertEqual(carrier_fuel.load_baseline()["reserve"], 2905)

    def test_clearing_returns_the_reserve_to_unknown(self):
        carrier_fuel.set_baseline(2905)
        carrier_fuel.clear_baseline()
        self.assertIsNone(carrier_fuel.load_baseline())

    def test_a_corrupt_store_reads_as_no_baseline(self):
        carrier_fuel._STORE.parent.mkdir(parents=True, exist_ok=True)
        carrier_fuel._STORE.write_text("{ not json")
        self.assertIsNone(carrier_fuel.load_baseline())


if __name__ == "__main__":
    unittest.main()
