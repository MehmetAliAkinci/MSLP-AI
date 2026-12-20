import json
import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from engineering import motion, tools
from engineering.core import Core
from engineering.store import Store


class MotionTests(unittest.TestCase):
    def test_demo_through_assistant(self):
        with tempfile.TemporaryDirectory() as d:
            core = Core(d, None, None)
            try:
                report = json.loads(core.command("motion demo"))
                self.assertEqual(report["source"], "SYNTHETIC")
                self.assertEqual(report["alerts"], [[3.5, "left"]])
                self.assertEqual(report["modes"]["vision"], 1)
                self.assertEqual(report["modes"]["gyro+right"], 1)
                self.assertEqual(report["health"]["uwb_xy_m"]["counts"]["outlier"], 1)
                self.assertEqual(core.store.recall(), [])
            finally:
                core.close()

    def test_no_fault_on_turn_or_missing_command(self):
        for command in (False, None):
            data = motion.demo()
            for row in data["samples"]:
                row["straight_command"] = command
            self.assertFalse(motion.summary(motion.replay(data))["alerts"])

    def test_fault_requires_three_consecutive_frames(self):
        data = motion.demo()
        for row in data["samples"]:
            row["right_m_s"], row["left_m_s"] = row["left_m_s"], row["right_m_s"]
            for name in ("gyro_rad_s", "vision_rad_s"):
                if row[name] is not None:
                    row[name] *= -1
        self.assertEqual(motion.summary(motion.replay(data))["alerts"], [(3.5, "right")])
        data["samples"][5]["vision_rad_s"] = None
        self.assertEqual(motion.summary(motion.replay(data))["alerts"], [])

    def test_single_wheel_substitution_and_ambiguity(self):
        row = dict(left_m_s=.1, vision_rad_s=.5, gyro_rad_s=.5)
        self.assertEqual(motion.resolve(row, .4)[0], (.2, .5))
        row["gyro_rad_s"] = -1
        self.assertIsNone(motion.resolve(row, .4)[0])
        row["right_m_s"] = .3
        self.assertEqual(motion.resolve(row, .4)[1], "vision")
        row.update(gyro_rad_s=None, vision_rad_s=None)
        self.assertEqual(motion.resolve(row, .4)[1], "wheel_yaw")

    def test_clock_and_source(self):
        for change in ({"t_s": .5}, {"source": "ARCHIVED_REAL"}, {"t_s": math.inf}):
            data = motion.demo()
            data["samples"][1].update(change)
            with self.assertRaises(ValueError):
                motion.replay(data)

    def test_stop_on_gap_or_missing_speed(self):
        for change in (dict(left_m_s=None, right_m_s=None), dict(t_s=1.1)):
            data = motion.demo()
            data["samples"] = data["samples"][:1]
            data["samples"][0].update(change)
            row = motion.replay(data)["trace"][0]
            self.assertIsNone(row["pose"])
            self.assertEqual(row["position_only"], [.1, 0.])

    def test_ekf_gate_and_covariance(self):
        pose = motion.Pose([0., 0., math.pi / 2])
        pose.predict(.5, 1., 0., False)
        self.assertAlmostEqual(pose.state[1], .5)
        original = pose.state[:]
        self.assertFalse(pose.correct([5., 8.]))
        self.assertEqual(original, pose.state)
        for _ in range(100):
            pose.predict(.1, .3, .2, True)
            self.assertTrue(pose.correct(pose.state[:2]))
            for i in range(3):
                self.assertGreater(pose.p[i][i], 0)
                for j in range(3):
                    self.assertAlmostEqual(pose.p[i][j], pose.p[j][i])


class ExperienceTests(unittest.TestCase):
    def test_restart_dedup_and_isolation(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "test.sqlite3"
            db = Store(path)
            name = "adaptive_kalman(0.1, history)"
            profile = {"sensor": "fixture"}
            outcome = dict(profile=profile, source="SYNTHETIC", horizon_s=600,
                           winner=name, verdict="IMPROVED", period=[100, 200])
            for i in (1, 2):
                db.record_trial("gyro_bias", outcome, i)
            db.record_trial("gyro_bias", dict(outcome, period=[150, 250]), 3)
            db.close()
            db = Store(path)
            try:
                data = SimpleNamespace(profile=profile, source="SYNTHETIC", rows=[SimpleNamespace(t=300)])
                ctx = SimpleNamespace(store=db, dataset=lambda q: data, goal={"constraints": {"horizon_s": 600}})
                result = tools.recall(ctx, "gyro_bias")
                self.assertEqual(result["known_good"], [name])
                self.assertEqual(result["preferences"][name]["trials"], 1)
                self.assertAlmostEqual(result["preferences"][name]["score"], .6)
                for key in [(profile, "REAL_SENSOR", 600, 300), (profile, "SYNTHETIC", 120, 300),
                            (profile, "SYNTHETIC", 600, 200), ({}, "SYNTHETIC", 600, 300)]:
                    self.assertEqual(db.preferences("gyro_bias", *key), {})
                db.record_trial("gyro_bias", dict(outcome, verdict="REGRESSION", period=[260, 280]), 4)
                self.assertEqual(tools.recall(ctx, "gyro_bias")["known_good"], [])
            finally:
                db.close()
