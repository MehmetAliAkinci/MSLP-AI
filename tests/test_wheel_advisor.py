import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

from engineering import plasticity, wheel_cases
from engineering.wheel_perception import Window, analyze
from rpi.pi_wheel_demo import Demo, Store, request_for, server_for, validated


class WheelEvidenceTests(unittest.TestCase):
    def test_expected_and_unexpected_turns(self):
        for case, status in {
            "a1": "unexpected_turn", "normal": "consistent", "drift": "drift_warning",
            "dark": "unexpected_turn", "conflict": "sensor_disagreement", "missing": "observed_only",
        }.items():
            with self.subTest(case=case):
                result = analyze(wheel_cases.observation(case))
                self.assertEqual(result["status"], status)
                self.assertIsNone(result["suspected_side"])
        self.assertTrue(analyze(wheel_cases.observation("a1"))["corroborated"])
        self.assertFalse(analyze(wheel_cases.observation("dark"))["corroborated"])

    def test_accumulation_and_detection_reset_at_gap(self):
        result = analyze([Window(0, .2, 0), Window(1, .2, 0), Window(2, .2, 0)])
        self.assertEqual(result["status"], "unexpected_turn")
        self.assertAlmostEqual(result["accumulated_yaw_deg"], 22.918, places=3)
        result = analyze([Window(0, .2, 0), Window(1, .2, 0), Window(5, .2, 0)])
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertEqual(result["accumulated_yaw_deg"], 0)

    def test_model_schema_rejects_actions_and_unsupported_diagnoses(self):
        evidence = analyze(wheel_cases.observation("a1"))
        messages, schema = request_for(evidence, wheel_cases.SOURCE)
        self.assertEqual(json.loads(messages[1]["content"])["source"], wheel_cases.SOURCE)
        accepted = {"assessment": "unexpected_turn", "next_check": "verify_encoder"}
        self.assertTrue(validated(accepted, schema))
        self.assertFalse(validated({**accepted, "action": "drive"}, schema))
        self.assertFalse(validated({**accepted, "assessment": "motor_failed"}, schema))
        self.assertFalse(validated({**accepted, "next_check": "write_serial"}, schema))

    def test_rewards_do_not_treat_absent_evidence_as_failure(self):
        self.assertIsNone(plasticity.reward(plasticity.Outcome(0, 0, True)))
        self.assertIsNone(plasticity.reward(plasticity.Outcome(1, float("nan"), False)))
        self.assertEqual(plasticity.reward(plasticity.Outcome(1, .5, False)), .25)
        self.assertEqual(plasticity.reward(plasticity.Outcome(1, 0, True, True)), 0)
        self.assertEqual(plasticity.rank_methods(["observe_again"], {"target_arc": .9}), ["observe_again"])


class WheelDemoTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "wheel.sqlite3"
        self.store = Store(self.path)

    def test_replay_updates_once_and_evaluation_is_frozen_after_restart(self):
        demo = Demo(self.store)
        demo.run("a1")
        first = self.store.recent()[0]
        self.assertEqual(first["selected_before"], "short_arc")
        self.assertEqual(first["weights_after"]["target_arc"], .6)
        demo.run("a1")
        replay = self.store.recent()[0]
        self.assertFalse(any(result["learned"] for result in replay["outcomes"]))
        demo.run("b")
        reopened = Store(self.path)
        Demo(reopened).run("a2")
        evaluation = reopened.recent()[0]
        self.assertEqual(evaluation["selected_before"], "target_arc")
        self.assertEqual(evaluation["without_history"], "short_arc")
        self.assertEqual(evaluation["weights_after"], first["weights_after"])
        self.assertEqual(evaluation["ranking"][0]["evidence_ids"], [first["id"]])

    def test_saved_model_response_and_rules_fallback(self):
        expected = {"assessment": "unexpected_turn", "next_check": "repeat_observation"}
        demo = Demo(self.store, infer=lambda *_: ("test-Qwen", expected))
        demo.run("a1")
        result = self.store.recent()[0]
        self.assertEqual(result["model"]["source"], "Qwen")
        self.assertEqual(result["decision"], expected)
        self.assertEqual(result["model"]["raw"], expected)
        self.assertEqual(result["evidence"]["status"], "unexpected_turn")
        demo.infer = lambda *_: ("test-Qwen", {"assessment": "motor_failed", "next_check": "drive"})
        demo.run("a2")
        result = self.store.recent()[0]
        self.assertEqual(result["model"]["status"], "rejected")
        self.assertEqual(result["decision"]["assessment"], "unexpected_turn")

    def test_live_snapshot_reaches_model_as_summary_only(self):
        def infer(messages, schema, _stage):
            facts = json.loads(messages[1]["content"])
            self.assertEqual(facts["live_snapshot"]["camera"]["status"], "FRAME_RECEIVED")
            self.assertEqual(facts["observations"], [])
            return "test-Qwen", {"assessment": "observed_only", "next_check": "verify_command"}

        imu = {"status": "SAMPLES_RECEIVED", "gyro_mean_dps": [0, 0, 1]}
        with patch("rpi.pi_live.read_imu", side_effect=[{"status": "IO_ERROR"}, imu]), patch(
                "rpi.wheel_camera.Preview.frame", return_value=(b"", {"status": "FRAME_RECEIVED", "luma_std": 21}, [])):
            Demo(self.store, infer=infer, live=True).run("live")
        report = self.store.recent()[0]
        self.assertEqual(report["source"], "live snapshot")
        self.assertEqual(report["ranking"], [])
        self.assertEqual(report["model"]["source"], "Qwen")
        self.assertEqual(report["hardware"]["imu_attempts"], ["IO_ERROR", "SAMPLES_RECEIVED"])
        self.assertIsNone(report["evidence"]["accumulated_yaw_deg"])

    def test_loopback_page_and_origin_checks(self):
        with server_for(Demo(self.store), 0) as server:
            worker = threading.Thread(target=server.serve_forever)
            worker.start()
            self.addCleanup(worker.join)
            self.addCleanup(server.shutdown)
            url = f"http://127.0.0.1:{server.server_port}"
            with urllib.request.urlopen(url, timeout=2) as response:
                self.assertIn(b"Wheel response monitor", response.read())
            for origin, status, case in (("https://outside.example", 403, "a1"), (url, 409, "live"), (url, 202, "a1")):
                request = urllib.request.Request(url + "/api/run", method="POST",
                                                 headers={"Origin": origin, "X-Scenario": case, "X-Inference": "rules"})
                if status == 202:
                    with urllib.request.urlopen(request, timeout=2) as response:
                        self.assertEqual(response.status, status)
                else:
                    with self.assertRaises(urllib.error.HTTPError) as rejected:
                        urllib.request.urlopen(request, timeout=2)
                    self.assertEqual(rejected.exception.code, status)
            for _ in range(100):
                with urllib.request.urlopen(url + "/api/state", timeout=2) as response:
                    current = json.load(response)
                if not current["active"]:
                    break
                time.sleep(.02)
            self.assertIsNone(current["active"])
            self.assertEqual(current["runs"][0]["status"], "complete")
