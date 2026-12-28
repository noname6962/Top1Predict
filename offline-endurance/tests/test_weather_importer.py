import json
import tempfile
import unittest
from pathlib import Path

from top1_history.importer import RESTART_ID, load_sessions, loads_sessions, parse_sessions, reconcile_sessions


START = 1798455600  # 2026-12-28 11:00 UTC
ANCHOR = "2026-12-28T12:00:00+01:00"


def heat(uid="abc", stage="Trening", started=START):
    return {"started": started, "seen": started + 300, "stage": stage,
            "board": {"uid": uid, "status": "finished",
                      "rows": [{"uid": "7", "team": "CB", "count": 5}]},
            "history": {"7": {
                "1": [41000, "SR5 #2", "A", False, True, 41000, 20000, 21000],
                "2": [40000, "2", "A", True],
                "3": [40100, "3", "B", False],
                "5": [40100, "3", "B", False]}}}


class ArchiveTest(unittest.TestCase):
    def test_file_round_trip_and_anchor(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "heats-v1.json"
            path.write_text(json.dumps([heat()]), encoding="utf-8")
            session, = load_sessions(path, starts={"abc": ANCHOR})
        laps = session["laps"]
        self.assertEqual([lap["lap_number"] for lap in laps], [1, 2, 3, 5])
        self.assertEqual(session["expected_counts"], {"7": 5})
        self.assertEqual(laps[0]["sector2_ms"], 21000)
        self.assertEqual(laps[0]["kart"], "2")
        self.assertTrue(laps[1]["pit"])
        self.assertEqual([lap["stint"] for lap in laps], [1, 1, 2, 3])
        self.assertEqual(laps[1]["passed_at"], "2026-12-28T11:01:21+00:00")
        self.assertIsNone(laps[-1]["passed_at"])

    def test_first_seen_is_not_a_start(self):
        sample = heat()
        self.assertTrue(all(not lap["passed_at"] for lap in parse_sessions([sample])[0]["laps"]))
        sample["history"]["7"]["5"].extend([True, 201300])
        last = parse_sessions([sample], starts={"abc": ANCHOR})[0]["laps"][-1]
        self.assertEqual(last["timing_quality"], "elapsed")
        self.assertEqual(last["passed_at"], "2026-12-28T11:03:21.300000+00:00")

    def test_restart_unknown_label_and_wrong_day(self):
        first = heat("4H", "Wyścig 4H")
        second = heat(RESTART_ID, "Inna sesja", START + 3600)
        second["history"]["7"]["1"] = [41000, "—", "CB", False]
        sessions = parse_sessions([second, first, heat(started=START - 86400), heat(stage="Inna sesja")])
        self.assertEqual([s["stage"] for s in sessions], ["race", "restart"])
        self.assertEqual(sessions[1]["restart_of"], "4H")
        self.assertIsNone(sessions[1]["laps"][0]["driver"])
        self.assertIsNone(sessions[1]["laps"][0]["kart"])

    def test_morning_backup(self):
        packed = {f"{START}-4": ["Trening", START, [["7", "A", [[1, 41000, "9", "A", False]]]]]}
        session, = loads_sessions(json.dumps(packed))
        self.assertEqual(session["laps"][0]["driver"], "A")
        self.assertIsNone(session["expected_counts"]["7"])

    def test_mobile(self):
        packet = {"version": 1, "sessions": [{
            "started": START * 1000, "seen": (START + 180) * 1000,
            "phase": "other", "frame": {"name": "3h Endu", "rows": [{"id": "7", "team": "CB", "laps": 2}]},
            "history": {"run:7": {"items": {"2": {"ms": 40500, "driver": "A", "kart": "#2"}}}}
        }]}
        session, = parse_sessions(packet)
        self.assertEqual(session["stage"], "restart")
        self.assertEqual(session["laps"][0]["lap_number"], 2)

    def test_merge_checkpoint_with_browser_copy(self):
        packed = {f"{START}-4": ["Trening", START, [["7", "CB", [
            [3, 40100, "3", "B", False], [4, 40000, "3", "B", False]]]]]}
        checkpoint = parse_sessions([heat()], starts={"abc": ANCHOR})
        merged, = reconcile_sessions(parse_sessions(packed) + checkpoint)
        self.assertEqual(merged["session_id"], "abc")
        self.assertEqual([lap["lap_number"] for lap in merged["laps"]], [1, 2, 3, 4, 5])
        self.assertEqual([lap["stint"] for lap in merged["laps"]], [1, 1, 2, 2, 2])
        self.assertIsNotNone(merged["laps"][-1]["passed_at"])

    def test_reject_ambiguous_values(self):
        with self.assertRaises(ValueError):
            parse_sessions([heat()], starts={"abc": "2026-12-28T12:00"})
        with self.assertRaises(ValueError):
            loads_sessions('{"1":[],"1":[]}')
        sample = heat()
        sample["history"]["7"]["01"] = [40100, "3", "A", False]
        with self.assertRaises(ValueError):
            parse_sessions([sample])
