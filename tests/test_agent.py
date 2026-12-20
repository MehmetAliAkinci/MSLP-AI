import unittest
from agent import World, Scenario, solve_xy, run, baseline_decision


class AgentTests(unittest.TestCase):
    def test_no_resources(self):
        w = World(Scenario("empty", set()))
        events = run(w, baseline_decision, None, lambda _: None)
        self.assertEqual([e["tool"] for e in events], ["discover", "finish"])
        self.assertEqual(w.result()["status"], "NO_METRIC_FIX")

    def test_place_clues_not_coordinates(self):
        w = World(Scenario("place", {"camera", "wifi"}))
        run(w, baseline_decision, None, lambda _: None)
        self.assertEqual(len(w.clues), 2)
        self.assertIsNone(w.result()["geographic_position"])
        self.assertIsNone(w.estimate)

    def test_uwb_and_loss(self):
        w = World(Scenario("fix", {"imu", "uwb"}))
        run(w, baseline_decision, None, lambda _: None)
        self.assertEqual(w.estimate["status"], "LOCAL_FIX")
        self.assertAlmostEqual(w.estimate["x_m"], 1.2)
        self.assertAlmostEqual(w.estimate["y_m"], .6)
        loss = World(Scenario("loss", {"imu", "uwb"}, anchors=1), last_fix=w.last_fix)
        run(loss, baseline_decision, None, lambda _: None)
        self.assertEqual(loss.estimate["status"], "DEGRADED")
        self.assertAlmostEqual(loss.estimate["x_m"], 1.4)
        self.assertAlmostEqual(loss.estimate["y_m"], .7)

    def test_relative_only(self):
        w = World(Scenario("imu", {"imu"}))
        run(w, baseline_decision, None, lambda _: None)
        self.assertEqual(w.estimate["status"], "RELATIVE_ONLY")
        self.assertEqual(w.estimate["frame"], "arbitrary_start")

    def test_invalid_tool(self):
        w = World(Scenario("empty", set()))
        with self.assertRaises(ValueError):
            run(w, lambda *_: {"tool":"move_motor", "reason":"bad"}, None, lambda _:None)
        self.assertEqual(w.observations, [])

    def test_degenerate(self):
        self.assertIsNone(solve_xy([(0,0,1),(1,0,1),(2,0,1)]))

    def test_duplicate(self):
        w = World(Scenario("imu", {"imu"}))
        w.execute("discover"); w.execute("read_imu")
        with self.assertRaises(ValueError): w.execute("read_imu")


if __name__ == "__main__": unittest.main()
