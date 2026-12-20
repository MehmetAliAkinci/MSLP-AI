import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from engineering import motion, motion_learning as ml
from engineering.core import Core
from rpi.pi_activity import permitted


class Learning(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "demo.sqlite3"

    def test_restart_and_boundaries(self):
        before = ml.experiment(self.path)
        after = ml.experiment(self.path)
        self.assertEqual(ml.compact(before), ml.compact(after))
        self.assertEqual(after["episodes"], 2)
        self.assertEqual(after["A1"]["status"], "replayed")
        self.assertEqual(after["A2"]["decision"]["scores_before"], before["A1"]["scores_after"])
        self.assertEqual(before["B"]["decision"]["scores_before"], dict.fromkeys(ml.METHODS, .5))
        self.assertFalse(before["normal_alert"])
        self.assertEqual(before["unreachable"]["status"], "unreachable")
        a = before["A2"]["results"]
        self.assertEqual([a[k]["attempts"] for k in ("cold", "warm")], [2, 1])
        self.assertFalse(a["fixed"]["reached"])
        self.assertEqual(a["cold"]["distance_m"], a["warm"]["distance_m"])
        self.assertEqual(before["short_target"]["results"]["cold"]["attempts"], 1)

    def test_hint_separate_and_bounded(self):
        model = Mock()
        model.ask.return_value = ({"strategy": "reestimate"}, "mock", "", "")
        result = ml.compact(ml.experiment(self.path, model))
        self.assertEqual(result["A2"]["model"]["first"], "reestimate")
        self.assertEqual(result["A2"]["cold"]["first"], "short_arc")
        self.assertEqual(result["A2"]["warm"]["first"], "target_arc")
        self.assertNotIn("response", str(model.ask.call_args))
        model.ask.return_value = ({"strategy": "drive"}, "mock", "", "")
        self.assertNotIn("model", ml.compact(ml.experiment(self.path, model))["A2"])

    def test_command(self):
        self.assertTrue(permitted("motion learning"))
        live = Mock()
        core = Core(self.path.parent, None, None, live)
        self.addCleanup(core.close)
        report = json.loads(core.command("motion learning"))
        self.assertEqual(report["source"], "SYNTHETIC")
        self.assertEqual(report, live.update.call_args.kwargs["motion_learning"])
        self.assertFalse(core.store.recall())

    def test_training_cannot_be_tested_again(self):
        db = ml.connect(self.path)
        self.addCleanup(db.close)
        r = ml.single_anchor()
        ml.episode(db, r, [.2, .2], .9, train=True)
        with self.assertRaises(ValueError):
            ml.episode(db, r, [.2, .2], .9)
        with self.assertRaises(ValueError):
            ml.episode(db, dict(r, source="ARCHIVED_REAL"), [.2, .2], .9, train=True)

    def test_reference_and_quality_recovery(self):
        trace = motion.replay(motion.demo())["trace"]
        self.assertGreater(motion.demo()["samples"][-1]["uwb_xy_m"][1], .2)
        self.assertLess(trace[1]["quality"]["gyro_rad_s"], trace[-1]["quality"]["gyro_rad_s"])
        self.assertAlmostEqual(trace[-1]["pose"][2], .75, delta=.01)
        self.assertAlmostEqual(motion.advance([0,0,0],0,.2,.4,math.pi)[1], .2)

    def test_range_only_radial_information(self):
        pose = motion.Pose([1., 0., 0.])
        self.assertEqual(pose.correct_range([0.,0.,0.], 1.1), "accepted")
        self.assertAlmostEqual(pose.state[0], 1.05)
        self.assertEqual(pose.p[1][1], .01)
        self.assertEqual(pose.correct_range([0.,0.,0.], 30), "outlier")
        sample = ml.single_anchor()
        del sample["anchor_xy_dz_m"]
        self.assertEqual(motion.replay(sample)["health"]["range_m"]["counts"]["monitor_only"], 10)
