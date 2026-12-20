import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from engineering import search_mission as search
from rpi.pi_wheel_demo import Demo, Store, validated


class SearchMissionTests(unittest.TestCase):
    def test_routes_reach_viewpoints_without_crossing_walls_or_person(self):
        mission = search.simulate("search_route")
        for name, route in mission["routes"].items():
            path = route["path"]
            self.assertEqual(path[0], mission["start"])
            self.assertEqual(path[-1], mission["viewpoints"][name])
            self.assertNotIn(mission["person"], path)
            self.assertEqual(route["steps"], len(path) - 1)
            self.assertTrue(all(mission["grid"][y][x] != "#" for x, y in path))
            self.assertTrue(all(abs(x-a) + abs(y-b) == 1 for (x,y), (a,b) in zip(path,path[1:])))
        self.assertGreater(mission["routes"]["wide_view"]["steps"], mission["routes"]["near_view"]["steps"])
        self.assertEqual(search.simulate("search_blocked")["routes"], {})

    def test_qwen_can_choose_only_a_reachable_option_and_camera_has_no_route(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db")

            def infer(messages, schema, _stage):
                facts = json.loads(messages[1]["content"])
                answer = {"assessment": "route_blocked", "next_check": "near_view"}
                self.assertEqual(facts["routes"], {})
                self.assertFalse(validated(answer, schema))
                return "test-Qwen", answer

            demo = Demo(store, infer=infer, live=True)
            demo.run("search_blocked")
            self.assertEqual(store.recent()[0]["decision"]["next_check"], "hold")
            self.assertEqual(store.recent()[0]["model"]["status"], "rejected")
            with patch("rpi.pi_wheel_demo.scan", return_value={"source": "live camera scan", "status": "ok",
                       "boxes": [{"box": [20, 25, 120, 205], "position": "left"}], "frame_id": "f"}):
                demo.run("search_live", False, (b"frame", {"frame_id": "f"}))
            report = store.recent()[0]
            facts = json.loads(report["request"]["messages"][1]["content"])
            self.assertEqual(facts["positions"], ["left"])
            self.assertEqual(report["decision"]["next_check"], "inspect_box")
            self.assertNotIn("routes", facts)
