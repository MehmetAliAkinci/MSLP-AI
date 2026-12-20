import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from engineering import joint_replay
from rpi.pi_wheel_demo import Demo, Store


@unittest.skipUnless(joint_replay.vision_available(), "NumPy and OpenCV are required")
class JointReplayTests(unittest.TestCase):
    def test_conflict_and_recovery_use_k3_and_k2_in_the_same_run(self):
        with TemporaryDirectory() as folder:
            store = Store(Path(folder) / "wheel.db")

            def infer(messages, schema, stage):
                facts = json.loads(messages[1]["content"])
                self.assertEqual(facts["sensor_diagnostic"]["suspected_sensor"], "camera")
                self.assertIn("check_camera", schema["properties"]["next_check"]["enum"])
                return "test-model", {"assessment": "sensor_disagreement", "next_check": "check_camera"}

            demo = Demo(store, infer=infer)
            self.assertIn("k3_conflict", demo.snapshot()["cases"])
            demo.run("k3_conflict")
            result = store.recent()[0]
            self.assertEqual(result["evidence"]["status"], "sensor_disagreement")
            self.assertEqual(result["decision"]["next_check"], "check_camera")
            self.assertEqual(result["model"]["status"], "accepted")
            demo.run("k3_recovery", use_model=False)
            result = store.recent()[0]
            self.assertEqual(result["evidence"]["status"], "consistent")
            self.assertEqual(result["decision"]["next_check"], "monitor")
            self.assertEqual(result["joint"]["fault"]["latest"]["trust"]["camera"], .84)

    def test_joint_motion_reuses_fixed_and_learned_comparison(self):
        with TemporaryDirectory() as folder:
            store = Store(Path(folder) / "wheel.db")
            demo = Demo(store)
            for _ in range(2):
                demo.run("k3_motion")
                result = store.recent()[0]
                self.assertEqual(result["evidence"]["status"], "unexpected_turn")
                motion = result["joint"]["motion"]
                self.assertEqual(motion["episodes"], 2)
                self.assertEqual(motion["A2"]["warm"]["attempts"], 1)
                self.assertEqual(motion["A2"]["cold"]["attempts"], 2)

    def test_qwen_strategy_is_frozen_before_outcomes_and_does_not_train(self):
        with TemporaryDirectory() as folder:
            store = Store(Path(folder) / "wheel.db")

            def infer(messages, schema, _stage):
                facts = json.loads(messages[1]["content"])
                self.assertEqual(set(facts["motion_trial"]), {"observation", "goal_m", "tolerance_m", "strategies"})
                self.assertIn("strategy", schema["required"])
                return "test-Qwen", {"assessment": "unexpected_turn", "next_check": "verify_encoder",
                                     "strategy": "reestimate"}

            demo = Demo(store, infer=infer)
            demo.run("k3_motion")
            result = store.recent()[0]
            self.assertEqual(result["model"]["status"], "accepted")
            motion = result["joint"]["motion"]
            self.assertEqual(motion["A2"]["model"]["first"], "reestimate")
            self.assertEqual(motion["episodes"], 2)
            demo.run("k3_motion", use_model=False)
            replay = store.recent()[0]["joint"]["motion"]
            self.assertNotIn("model", replay["A2"])
            self.assertEqual(replay["recalled"], motion["recalled"])
            demo.infer = lambda *_: ("test-Qwen", {"assessment": "unexpected_turn",
                                                   "next_check": "verify_encoder", "strategy": "drive"})
            demo.run("k3_motion")
            rejected = store.recent()[0]
            self.assertEqual(rejected["model"]["status"], "rejected")
            self.assertNotIn("model", rejected["joint"]["motion"]["A2"])
