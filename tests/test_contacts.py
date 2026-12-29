"""contacts.Tracker — other commanders from your own journal events. Event
shapes copied from real journals (2026-12-18)."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import contacts


def run(events, system="Sol"):
    t = contacts.Tracker()
    for ev in events:
        t.feed(ev, ev.pop("_sys", system))
    return t.result()


def person(snap, k):
    return next(p for p in snap["people"] if p["key"] == k)


class TestKeys(unittest.TestCase):
    def test_every_spelling_is_one_commander(self):
        for s in ("pilot404", "CMDR pilot404", "Cmdr pilot404", "$cmdr_decorate:#name=pilot404;"):
            self.assertEqual(contacts.key(s), "pilot404")

    def test_callsign_from_signal_name(self):
        self.assertEqual(contacts.callsign("[T3ST] TEA ROOM(XENO) A1A-B2B"), "A1A-B2B")
        self.assertEqual(contacts.callsign("A1A-B2B"), "A1A-B2B")
        self.assertIsNone(contacts.callsign("Jameson Memorial"))


class TestOnline(unittest.TestCase):
    def test_online_offline_makes_a_session(self):
        snap = run([
            {"timestamp": "2026-12-14T00:25:03Z", "event": "Friends", "Status": "Online", "Name": "pilot404"},
            {"timestamp": "2026-12-14T02:44:18Z", "event": "Friends", "Status": "Online", "Name": "pilot404"},
            {"timestamp": "2026-12-14T03:00:00Z", "event": "Friends", "Status": "Offline", "Name": "pilot404"},
            {"timestamp": "2026-12-14T04:00:00Z", "event": "Shutdown"},
        ])
        p = person(snap, "pilot404")
        self.assertTrue(p["friend"])
        self.assertEqual(p["sessions"], [{"start": "2026-12-14T00:25:03Z",
                                          "end": "2026-12-14T03:00:00Z", "open": False}])
        self.assertIsNone(p["online_since"])

    def test_your_logoff_ends_what_you_know(self):
        snap = run([
            {"timestamp": "2026-12-14T00:25:03Z", "event": "Friends", "Status": "Online", "Name": "pilot404"},
            {"timestamp": "2026-12-14T01:10:00Z", "event": "Shutdown"},
        ])
        self.assertEqual(person(snap, "pilot404")["last_online"], "2026-12-14T01:10:00Z")

    def test_new_journal_file_closes_at_old_files_last_event(self):
        # A crash: no Shutdown, the next file just starts.
        snap = run([
            {"timestamp": "2026-12-14T00:25:03Z", "event": "Friends", "Status": "Online", "Name": "pilot404"},
            {"timestamp": "2026-12-14T01:00:00Z", "event": "Music"},
            {"timestamp": "2026-12-15T09:00:00Z", "event": "Fileheader"},
            {"timestamp": "2026-12-15T09:05:00Z", "event": "Shutdown"},
        ])
        self.assertEqual(person(snap, "pilot404")["sessions"][0]["end"], "2026-12-14T01:00:00Z")

    def test_still_open_means_online_only_while_your_game_runs(self):
        snap = run([
            {"timestamp": "2026-12-18T08:00:00Z", "event": "Friends", "Status": "Online", "Name": "pilot404"},
            {"timestamp": "2026-12-18T08:10:00Z", "event": "Music"},
        ])
        self.assertEqual(person(snap, "pilot404")["online_since"], "2026-12-18T08:00:00Z")
        soon = datetime(2026, 12, 18, 8, 30, tzinfo=timezone.utc)
        later = datetime(2026, 12, 18, 14, 0, tzinfo=timezone.utc)
        self.assertTrue(contacts.game_running(snap, soon))
        self.assertFalse(contacts.game_running(snap, later))  # crashed, no Shutdown
        row = contacts.summary_row(person(snap, "pilot404"), contacts.game_running(snap, soon), soon)
        self.assertTrue(row["online_now"])

    def test_online_with_no_offline_goes_stale(self):
        # 2026-12-19: pilot404's Online at 17:14 never got an Offline; the game's
        # friends panel said "active 2 hours ago" by 20:21.
        snap = run([
            {"timestamp": "2026-12-19T10:04:15Z", "event": "Fileheader"},
            {"timestamp": "2026-12-19T17:14:29Z", "event": "Friends", "Status": "Online", "Name": "pilot404"},
            {"timestamp": "2026-12-19T20:21:10Z", "event": "Music"},
        ])
        p = person(snap, "pilot404")
        at = datetime(2026, 12, 19, 20, 22, tzinfo=timezone.utc)
        row = contacts.summary_row(p, contacts.game_running(snap, at), at)
        self.assertFalse(row["online_now"])
        self.assertTrue(row["online_unconfirmed"])
        early = datetime(2026, 12, 19, 18, 0, tzinfo=timezone.utc)
        self.assertEqual(contacts.online_state(p, True, early), "online")
        # The session no longer runs to the end of your game.
        self.assertEqual(p["sessions"][-1]["end"], "2026-12-19T18:44:29Z")

    def test_a_fresh_online_line_keeps_them_online(self):
        snap = run([
            {"timestamp": "2026-12-19T10:00:00Z", "event": "Friends", "Status": "Online", "Name": "a"},
            {"timestamp": "2026-12-19T12:00:00Z", "event": "Friends", "Status": "Online", "Name": "a"},
            {"timestamp": "2026-12-19T12:30:00Z", "event": "Shutdown"},
        ])
        self.assertEqual(person(snap, "a")["sessions"],
                         [{"start": "2026-12-19T10:00:00Z", "end": "2026-12-19T12:30:00Z", "open": False}])

    def test_hour_rate_is_over_your_own_hours(self):
        # You played 01:xx on two days; they were on for one of them.
        snap = run([
            {"timestamp": "2026-12-01T01:00:00Z", "event": "Fileheader"},
            {"timestamp": "2026-12-01T01:05:00Z", "event": "Friends", "Status": "Online", "Name": "a"},
            {"timestamp": "2026-12-01T01:20:00Z", "event": "Friends", "Status": "Offline", "Name": "a"},
            {"timestamp": "2026-12-02T01:00:00Z", "event": "Fileheader"},
            {"timestamp": "2026-12-02T01:30:00Z", "event": "Shutdown"},
        ])
        rate = contacts.hour_rate(person(snap, "a")["by_hour_seen"], snap["my_by_hour"])
        self.assertEqual(rate[1], 0.5)
        self.assertIsNone(rate[5])  # you never played at 05:00 — unknown, not 0


class TestLocation(unittest.TestCase):
    def test_cmdr_scan_places_them_npc_scan_does_not(self):
        snap = run([
            {"timestamp": "2026-11-20T02:14:52Z", "event": "ShipTargeted", "TargetLocked": True,
             "Ship": "smallcombat01_nx", "Ship_Localised": "Kestrel Mk II", "ScanStage": 3,
             "PilotName": "$cmdr_decorate:#name=Wingmate;", "PilotName_Localised": "CMDR Wingmate",
             "PilotRank": "Elite", "SquadronID": "T3ST", "LegalStatus": "Lawless", "_sys": "HIP 17465"},
            {"timestamp": "2026-11-20T02:15:00Z", "event": "ShipTargeted", "TargetLocked": True,
             "Ship": "vulture", "ScanStage": 1, "PilotName": "$npc_name_decorate:#name=Bob;"},
        ])
        self.assertEqual([p["key"] for p in snap["people"]], ["wingmate"])
        p = person(snap, "wingmate")
        self.assertEqual(p["scans"][0]["ship"], "Kestrel Mk II")
        self.assertEqual(p["sightings"][0]["system"], "HIP 17465")

    def test_system_chat_places_them_squadron_chat_does_not(self):
        snap = run([
            {"timestamp": "t1", "event": "ReceiveText", "From": "Robin Fenwick", "Message": "o7",
             "Channel": "squadron"},
            {"timestamp": "t2", "event": "ReceiveText", "From": "Robin Fenwick", "Message": "hi",
             "Channel": "starsystem", "_sys": "Shinrarta Dezhra"},
            {"timestamp": "t3", "event": "ReceiveText", "From": "Jameson Memorial", "Message": "x",
             "Channel": "npc"},
        ])
        p = person(snap, "robin fenwick")
        self.assertEqual(len(p["messages"]), 2)
        self.assertEqual([s["system"] for s in p["sightings"]], ["Shinrarta Dezhra"])
        self.assertEqual(len(snap["people"]), 1)

    def test_died_counts_only_cmdr_killers(self):
        snap = run([
            {"timestamp": "t1", "event": "Died", "KillerName": "Hunt Prospect", "KillerShip": "bernalsphere"},
            {"timestamp": "t2", "event": "Died", "Killers": [{"Name": "Cmdr pilot404", "Ship": "vulture"}]},
        ])
        self.assertEqual([p["key"] for p in snap["people"]], ["pilot404"])
        self.assertEqual(person(snap, "pilot404")["pvp"][0]["kind"], "killed_you")


class TestCarriers(unittest.TestCase):
    def test_signal_and_dock_build_the_carriers_trail(self):
        snap = run([
            {"timestamp": "2026-10-18T02:46:16Z", "event": "FSSSignalDiscovered",
             "SignalName": "[T3ST] TEA ROOM(XENO) A1A-B2B", "SignalType": "FleetCarrier",
             "IsStation": True, "_sys": "Synuefai HR-T d4-7"},
            {"timestamp": "2026-12-18T08:18:50Z", "event": "FSSSignalDiscovered",
             "SignalName": "[T3ST] TEA ROOM(XENO) A1A-B2B", "SignalType": "FleetCarrier",
             "IsStation": True, "_sys": "Crucis Sector DL-Y d123"},
            {"timestamp": "2026-12-18T08:20:51Z", "event": "Docked", "StationName": "A1A-B2B",
             "StationType": "FleetCarrier", "StarSystem": "Crucis Sector DL-Y d123"},
        ])
        c = snap["carriers"]["A1A-B2B"]
        self.assertEqual(c["name"], "[T3ST] TEA ROOM(XENO)")
        self.assertEqual([s["system"] for s in c["sightings"]],
                         ["Synuefai HR-T d4-7", "Crucis Sector DL-Y d123"])
        self.assertEqual(c["sightings"][-1]["how"], "docked")



class TestLighthouseCodes(unittest.TestCase):
    NOW = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)

    def codes(self, *said):
        snap = run([{"timestamp": ts, "event": "ReceiveText", "From": who, "Message": text, "Channel": channel}
                    for ts, who, text, channel in said])
        return contacts.lighthouse_codes(snap["people"], self.NOW)

    def test_the_line_names_who_the_game_says_sent_it(self):
        got = self.codes(("2026-12-27T01:23:45Z", "Robin Fenwick", "hi, CMDR Pilot404 here. lor-7k2m-9xqp thanks", "player"))
        self.assertEqual(got, [{"name": "Robin Fenwick", "code": "LOR-7K2M-9XQP", "at": "2026-12-27T01:23:45Z",
                                "line": "CMDR Robin Fenwick | LOR-7K2M-9XQP | 2026-12-27T01:23:45Z"}])

    def test_only_direct_messages_count(self):
        self.assertEqual(self.codes(*[("2026-12-27T01:00:00Z", "pilot404", "LOR-7K2M-9XQP", c)
                                      for c in ("squadron", "local", "starsystem", "wing", "npc")]), [])

    def test_only_real_codes_from_the_last_two_weeks(self):
        for text in ("LOR-7K2M-9XQ", "LOR-7K2M-9XQPA", "XLOR-7K2M-9XQP", "LOR-0K2M-9XQP", "LOR-7K2M-1XQP", "o7"):
            self.assertEqual(self.codes(("2026-12-27T01:00:00Z", "pilot404", text, "player")), [], text)
        self.assertEqual(self.codes(("2026-12-13T11:59:59Z", "pilot404", "LOR-7K2M-9XQP", "player")), [])

    def test_newest_first_and_a_repeat_keeps_its_first_time(self):
        got = self.codes(("2026-12-26T01:00:00Z", "pilot404", "LOR-7K2M-9XQP", "player"), ("2026-12-26T09:00:00Z", "pilot404", "LOR 7K2M 9XQP", "player"),
                         ("2026-12-27T01:00:00Z", "Robin Fenwick", "LOR-7K2M-9XQP", "player"))
        self.assertEqual([(c["name"], c["at"][:13]) for c in got], [("Robin Fenwick", "2026-12-27T01"), ("pilot404", "2026-12-26T01")])


class TestSquadron(unittest.TestCase):
    def test_tag_comes_from_squadron_channel_speakers(self):
        scan = lambda name, tag: {"timestamp": "t", "event": "ShipTargeted", "Ship": "vulture",
                                  "ScanStage": 3, "PilotName": f"$cmdr_decorate:#name={name};",
                                  "SquadronID": tag}
        snap = run([
            {"timestamp": "t", "event": "ReceiveText", "From": "pilot404", "Message": "o7", "Channel": "squadron"},
            scan("pilot404", "T3ST"),
            scan("Wingmate", "T3ST"),     # never spoke, but wears the tag
            scan("specneck", "TWED"),        # a stranger
        ])
        tag = contacts.my_squadron_tag(snap["people"])
        self.assertEqual(tag, "T3ST")
        mates = {p["key"] for p in snap["people"]
                 if contacts.is_squadmate(contacts.summary_row(p, False), tag)}
        self.assertEqual(mates, {"pilot404", "wingmate"})

    def test_no_squadron_chat_no_tag(self):
        self.assertIsNone(contacts.my_squadron_tag([]))


class TestRoster(unittest.TestCase):
    def test_pasted_inara_rows_and_plain_names(self):
        import contact_store
        names = contact_store.parse_roster(
            "ShinyPilot\tElite II\tArchon Delaine\tPC\t-\t6 hours ago\n"
            "Fennel (Ferris Eastman)\tElite V\n\n  pilot404  \nPilot404\n")
        self.assertEqual(names, ["ShinyPilot", "Fennel (Ferris Eastman)", "pilot404"])
        keys = contact_store.roster_keys(names)
        self.assertTrue({"fennel", "ferris eastman", "pilot404", "shinypilot"} <= keys)


class TestSavedInfo(unittest.TestCase):
    def setUp(self):
        import tempfile
        from unittest import mock
        import contact_store
        self.cs = contact_store
        self._tmp = tempfile.TemporaryDirectory()
        self._p = mock.patch.object(contact_store, "_STORE", Path(self._tmp.name) / "c.json")
        self._p.start()

    def tearDown(self):
        self._p.stop()
        self._tmp.cleanup()

    def test_logged_location(self):
        self.cs.save("pilot404", carrier="A1A-B2B", tracked=True)
        e = self.cs.log_location("pilot404", "  Synuefai   HR-T d4-7 ", at="2026-12-18T23:10:00Z")
        self.assertEqual(e["seen"], [{"system": "Synuefai HR-T d4-7", "at": "2026-12-18T23:10:00Z"}])
        self.assertTrue(e["tracked"])            # logging keeps tracking and info
        self.assertEqual(e["carrier"], "A1A-B2B")
        rows = self.cs.logged_sightings(e)
        self.assertEqual(rows[0]["how"], "logged")
        self.assertTrue(rows[0]["logged"])
        e = self.cs.remove_location("pilot404", "2026-12-18T23:10:00Z")
        self.assertEqual(e["seen"], [])
        with self.assertRaises(ValueError):
            self.cs.log_location("pilot404", "  ")

    def test_logging_saves_an_unsaved_commander_untracked(self):
        e = self.cs.log_location("Someone", "Sol")
        self.assertFalse(e["tracked"])

    def test_saving_info_does_not_track(self):
        self.cs.save("pilot404", carrier="a1a-b2b", inara="https://inara.cz/elite/cmdr/2/", note="leader")
        e = self.cs.all_info()["pilot404"]
        self.assertEqual((e["carrier"], e["tracked"]), ("A1A-B2B", False))
        self.assertEqual(self.cs.all_tracked(), {})

    def test_untracking_keeps_info_and_retracking_keeps_it_too(self):
        self.cs.save("pilot404", carrier="A1A-B2B", note="leader")
        self.cs.save("pilot404", tracked=True)
        self.assertIn("pilot404", self.cs.all_tracked())
        self.cs.save("pilot404", tracked=False)
        e = self.cs.all_info()["pilot404"]
        self.assertEqual((e["carrier"], e["note"], e["tracked"]), ("A1A-B2B", "leader", False))
        self.cs.save("pilot404", tracked=True)
        self.assertEqual(self.cs.all_tracked()["pilot404"]["carrier"], "A1A-B2B")

    def test_fields_left_out_are_kept(self):
        self.cs.save("pilot404", carrier="A1A-B2B", inara="https://inara.cz/elite/cmdr/1/")
        self.cs.save("pilot404", note="new note")
        e = self.cs.all_info()["pilot404"]
        self.assertEqual((e["carrier"], e["inara"], e["note"]),
                         ("A1A-B2B", "https://inara.cz/elite/cmdr/1/", "new note"))

    def test_entries_from_before_the_flag_count_as_tracked(self):
        self.cs._save({"pilot404": {"name": "pilot404", "carrier": "A1A-B2B"}})
        self.assertIn("pilot404", self.cs.all_tracked())


class TestParserLetsPlayerChatThrough(unittest.TestCase):
    def test_npc_chat_skipped_player_chat_decoded(self):
        import json, tempfile
        import parser as journal_parser
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "Journal.2026-12-18T000000.01.log"
            p.write_text("\n".join(json.dumps(e, separators=(",", ":")) for e in [
                {"timestamp": "t", "event": "ReceiveText", "From": "Station", "Message": "x", "Channel": "npc"},
                {"timestamp": "t", "event": "ReceiveText", "From": "pilot404", "Message": "o7", "Channel": "starsystem"},
            ]), encoding="utf-8")
            evs = [ev for _, ev in journal_parser.iter_events([p])]
        self.assertEqual(evs[0], {"event": "ReceiveText"})
        self.assertEqual(evs[1]["From"], "pilot404")


if __name__ == "__main__":
    unittest.main()


class CarrierSignalBeforeJumpTest(unittest.TestCase):
    """The game writes a carrier's FSSSignalDiscovered just before the
    FSDJump into its system. It must land in the arrival system, not the one
    you left (real sequence from 2026-12-18)."""

    def test_signal_pinned_by_address(self):
        import contacts
        t = contacts.Tracker()
        sig = {"event": "FSSSignalDiscovered", "SystemAddress": 4236758747507,
               "SignalName": "[T3ST] TEA ROOM(XENO) A1A-B2B", "SignalType": "FleetCarrier"}
        t.feed({"timestamp": "2026-12-18T11:22:59Z", **sig}, "Crucis Sector DL-Y d123")
        t.feed({"timestamp": "2026-12-18T11:30:19Z", "event": "FSDJump",
                "StarSystem": "Tjindjin", "SystemAddress": 672028304833}, "Tjindjin")
        t.feed({"timestamp": "2026-12-18T11:41:16Z", "event": "StartJump", "JumpType": "Hyperspace",
                "StarSystem": "Crucis Sector DL-Y d123", "SystemAddress": 4236758747507}, "Tjindjin")
        t.feed({"timestamp": "2026-12-18T11:41:35Z", **sig}, "Tjindjin")
        sightings = t.result()["carriers"]["A1A-B2B"]["sightings"]
        self.assertEqual([s["system"] for s in sightings], ["Crucis Sector DL-Y d123"])

    def test_unknown_address_is_skipped(self):
        import contacts
        t = contacts.Tracker()
        t.feed({"timestamp": "2026-12-18T11:41:35Z", "event": "FSSSignalDiscovered",
                "SystemAddress": 999, "SignalName": "X A1A-B2B", "SignalType": "FleetCarrier"},
               "Tjindjin")
        self.assertNotIn("A1A-B2B", t.result()["carriers"])
