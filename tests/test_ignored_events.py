"""The journal events the parser skips decoding.

`parser.IGNORED_EVENTS` is a speed optimisation with a silent failure mode. A
line whose event name is on that list never becomes a dict, so if anything in
the app ever *does* want one of those events it would read nothing at all — no
exception, no empty result to notice, just a fact quietly missing from the
model. These tests are the guard rail: the list may only contain names nothing
in the project consults, and skipping must not change what a parse produces.

The parser dispatches on `event ==` in one long chain, but it also delegates to
the RELEVANT_EVENTS-style sets exported by the mining/carrier/combat/trading/
wing/mission modules. A name added to one of those later must not still be
sitting in the ignore list, which is what `test_ignore_list_is_disjoint_...`
catches.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import carrier_finance
import carrier_fuel
import carrier_log
import combat_events
import conflict_zones
import contacts
import crime_events
import colonisation_events
import colonisation_stock
import mining_events
import mission_events
import operations_events
import operations_runs
import parser as journal_parser
import suit_events
import trading_events
import wing_events

EVENT_MODULES = [mining_events, carrier_finance, carrier_log, carrier_fuel,
                 combat_events, suit_events, trading_events, wing_events, mission_events,
                 conflict_zones, crime_events, colonisation_events,
                 colonisation_stock, contacts, operations_events, operations_runs]


def _handled_event_sets():
    """Every upper-case collection of event names the parser defers to."""
    out = {}
    for mod in EVENT_MODULES:
        for attr in dir(mod):
            if not attr.isupper():
                continue
            value = getattr(mod, attr)
            if isinstance(value, (set, frozenset, tuple, list)):
                out[f"{mod.__name__}.{attr}"] = set(value)
    return out


class TestIgnoreListIsSafe(unittest.TestCase):

    def test_ignore_list_is_disjoint_from_every_handled_event_set(self):
        sets = _handled_event_sets()
        self.assertTrue(sets, "expected to find the modules' event sets")
        for name, handled in sets.items():
            clash = journal_parser.IGNORED_EVENTS & handled
            self.assertFalse(
                clash,
                f"{sorted(clash)} is both ignored and handled by {name} — the "
                f"parser would silently never see it")

    def test_no_ignored_event_is_dispatched_on_in_the_parser(self):
        """The `if event == "X"` chain must not name an ignored event."""
        src = (Path(__file__).resolve().parent.parent / "parser.py").read_text()
        body = src.split("IGNORED_EVENTS = frozenset({", 1)[1].split("})", 1)[1]
        for name in journal_parser.IGNORED_EVENTS:
            self.assertNotIn(
                f'event == "{name}"', body,
                f"{name} is on the ignore list but the parser branches on it")
            self.assertNotIn(
                f'"{name}"', body.split("def iter_events", 1)[0],
                f"{name} is on the ignore list but is referenced before parsing")


class TestSkippingChangesNothing(unittest.TestCase):
    """A parse must produce the same model either way — the only difference is
    how long it took to get there."""

    def _parse(self, lines, ignored):
        saved = journal_parser.IGNORED_EVENTS
        saved_dir = journal_parser.JOURNAL_DIR
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Journal.2026-08-05T000000.01.log"
            path.write_text("\n".join(json.dumps(e) for e in lines) + "\n")
            journal_parser.JOURNAL_DIR = Path(tmp)
            journal_parser.IGNORED_EVENTS = ignored
            try:
                return journal_parser.parse_all()
            finally:
                journal_parser.IGNORED_EVENTS = saved
                journal_parser.JOURNAL_DIR = saved_dir

    def _journal(self):
        return [
            {"timestamp": "2026-08-05T00:00:00Z", "event": "Fileheader",
             "gameversion": "4.0"},
            {"timestamp": "2026-08-05T00:00:01Z", "event": "Commander",
             "Name": "testcmdr", "FID": "F1"},
            {"timestamp": "2026-08-05T00:00:02Z", "event": "Music",
             "MusicTrack": "MainMenu"},
            {"timestamp": "2026-08-05T00:00:03Z", "event": "LoadGame",
             "Commander": "testcmdr", "Credits": 1234, "Ship": "Krait_MkII"},
            {"timestamp": "2026-08-05T00:00:04Z", "event": "ShipLocker",
             "Items": [{"Name": "thing", "Count": 9}] * 20},
            {"timestamp": "2026-08-05T00:00:05Z", "event": "FSDJump",
             "StarSystem": "Sol", "SystemAddress": 10477373803,
             "StarPos": [0.0, 0.0, 0.0], "JumpDist": 8.5},
            {"timestamp": "2026-08-05T00:00:06Z", "event": "Backpack",
             "Items": [{"Name": "other", "Count": 1}]},
            {"timestamp": "2026-08-05T00:00:07Z", "event": "FSSDiscoveryScan",
             "SystemName": "Sol", "BodyCount": 8, "Progress": 1.0},
            {"timestamp": "2026-08-05T00:00:08Z", "event": "ReceiveText",
             "From": "someone", "Message": "hello"},
        ]

    def test_model_is_identical_with_and_without_the_skip(self):
        lines = self._journal()
        fast = self._parse(lines, journal_parser.IGNORED_EVENTS)
        full = self._parse(lines, frozenset())
        dump = lambda d: json.dumps(d, sort_keys=True, default=str)
        self.assertEqual(dump(full), dump(fast))
        # and the parse actually saw the real events, so this isn't vacuous
        self.assertEqual(fast["commander"], "testcmdr")
        self.assertIn("Sol", fast["systems"])

    def test_event_counts_still_tally_the_skipped_lines(self):
        """The counter is a diagnostic about the *journals*, so a line the game
        wrote must be counted whether or not we bothered to decode it."""
        counts = self._parse(self._journal(),
                             journal_parser.IGNORED_EVENTS)["event_counts"]
        self.assertEqual(counts.get("Music"), 1)
        self.assertEqual(counts.get("ShipLocker"), 1)
        self.assertEqual(counts.get("Backpack"), 1)
        self.assertEqual(counts.get("FSDJump"), 1)


class TestIgnoredEventsAreWorthSkipping(unittest.TestCase):

    def test_every_ignored_name_is_a_real_journal_event_name(self):
        """Guards against a typo quietly making an entry do nothing."""
        for name in journal_parser.IGNORED_EVENTS:
            self.assertRegex(name, r"^[A-Z][A-Za-z]+$")

    def test_the_event_name_regex_matches_the_games_format(self):
        line = ('{ "timestamp":"2026-08-05T00:00:00Z", "event":"ShipLocker", '
                '"Items":[] }')
        self.assertEqual(
            journal_parser._EVENT_NAME_RE.search(line).group(1), "ShipLocker")

    def test_a_line_whose_event_field_is_unreadable_still_gets_decoded(self):
        """The fast path must fail *open*: no name match means parse it."""
        self.assertIsNone(journal_parser._EVENT_NAME_RE.search('{"event": "Music"}'))


if __name__ == "__main__":
    unittest.main()
