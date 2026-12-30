"""Which encounters with a commander are told (contact_watch.py)."""
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import contact_watch as cw

NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
scan = lambda at, system="A", **more: {"timestamp": f"2026-12-{at}:00Z", "system": system, **more}


class ContactWatch(unittest.TestCase):
    def test_names_compare_as_on_lighthouse(self):
        self.assertEqual({cw.slug(n) for n in ("Some Pirate", "CMDR some  pirate", "cmdr CMDR SomePirate ")}, {"somepirate"})
        self.assertEqual([cw.slug(n) for n in (None, "", "cmdrx")], ["", "", "cmdrx"])

    def test_close_together_is_one_encounter(self):
        got = cw.encounters({"scans": [scan("10T10:00", ship="Python", bounty=5), scan("10T10:50", ship="Python", legal_status="Clean"), scan("10T12:00")],
                             "messages": [scan("10T10:20", text="hello"), scan("10T10:30", None)], "pvp": [scan("10T10:55", "B"), scan("10T11:30")]})
        self.assertEqual([(x["seen_at"][11:16], x["system"], x["how"], x["ship"], x["legal"], x["bounty"]) for x in got],
                         [("12:00", "A", "fight", "Python", "Clean", 5), ("10:55", "B", "fight", None, None, None)])
        self.assertNotIn("hello", str(got))

    def test_places_logged_by_hand(self):
        info = {"some pirate": {"name": "Some Pirate", "seen": [{"system": "alpha", "at": "2026-12-11T10:00:00Z"}]}, "never met": {"name": "Never Met", "seen": [{"system": "typed", "at": "2026-12-12T10:00:00Z"}]},
                "noted": {"name": "Noted", "seen": []}}
        people = cw.with_logged([{"key": "some pirate", "name": "Some Pirate", "scans": [scan("10T10:00")]}, {"key": "x", "name": "X"}], info, {"Alpha": {}})
        self.assertEqual([p["name"] for p in people], ["Some Pirate", "X", "Never Met"])
        got = cw.news([{"name": n, "mark": "track", "sent": None} for n in ("somepirate", "Never Met")], people, NOW)
        self.assertEqual([(x["name"], x["system"], x["how"]) for x in got], [("somepirate", "A", "scan"), ("somepirate", "Alpha", "logged"), ("Never Met", "typed", "logged")])

    def test_only_what_is_new_and_wanted(self):
        people = [{"name": "Some Pirate", "scans": [scan("10T10:00"), scan("12T10:00"), scan("30T10:00")]}, {"name": "Friend", "scans": [scan("12T10:00")]},
                  {"name": "Old", "scans": [{"timestamp": "2026-11-19T10:00:00Z", "system": "A"}]}]
        c = lambda name, mark="track", sent=None: {"name": name, "mark": mark, "sent": sent}
        days = lambda *cs: [x["seen_at"][8:10] for x in cw.news(list(cs), people, NOW)]
        self.assertEqual(days(c("somepirate")), ["10", "12"], "nothing from the future")
        self.assertEqual(days(c("SOME PIRATE", "wanted", "2026-12-10T10:00:00Z")), ["12"])
        self.assertEqual(days(c("Friend", "ally"), c("Friend", "squad"), c("Old"), c("Nobody")), [])


if __name__ == "__main__":
    unittest.main()
