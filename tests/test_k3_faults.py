from contextlib import closing
from dataclasses import replace
from importlib.util import find_spec
from pathlib import Path
import tempfile
import unittest

from engineering.fault_isolation import Monitor, diagnose
from engineering.optical_flow import Flow
from engineering.sensor_evidence import Evidence, analyze


def sample(i, *, gyro=.25, vision=1, encoder=.25, expected=0., straight=True):
    window = dict(t_s=i*.25, gyro_z_rad_s=gyro, expected_yaw_rad_s=expected,
                  flow_direction=vision, vision_quality="good" if vision is not None else "poor")
    return Evidence("SYNTHETIC", window, Flow(vision, window["vision_quality"], "fixture"), (),
                    .15, None if encoder is None else .15 + .4*encoder, encoder,
                    (str(i), str(i+1)), straight)


def block(start=0, **kw):
    return [sample(i, **kw) for i in range(start, start+3)]


class FaultTests(unittest.TestCase):
    def test_each_modality(self):
        for name, changes in [("imu", {"gyro": -.25}), ("camera", {"vision": -1}),
                              ("encoders", {"encoder": -.25})]:
            report = diagnose(block(**changes))
            self.assertEqual([r["event"] for r in report["trace"]], [None, None, "suspected"])
            row = report["latest"]
            self.assertEqual(row["suspected_sensor"], name)
            self.assertIsNone(row["suspected_side"])
            self.assertEqual(row["advisory_weights"][name], 0.)
            self.assertAlmostEqual(row["trust"][name], .8)

    def test_sides(self):
        for sign, side in [(1, "left"), (-1, "right")]:
            row = diagnose(block(gyro=.25*sign, encoder=.25*sign, vision=sign))["latest"]
            self.assertEqual(row["suspected_side"], side)
            self.assertIsNone(row["suspected_sensor"])
            self.assertEqual(row["next_check"], "verify_encoder")

    def test_no_blame(self):
        for changes in [dict(encoder=None), dict(vision=None), dict(gyro=None), dict(expected=None),
                        dict(expected=.25), dict(straight=False), dict(gyro=.6),
                        dict(vision=0), dict(vision=0, gyro=-.25)]:
            with self.subTest(changes=changes):
                row = diagnose(block(**changes))["latest"]
                self.assertIsNone(row["suspected_side"])
                self.assertIsNone(row["suspected_sensor"])
                self.assertEqual(set(row["trust"].values()), {1.})

    def test_gap_and_frame_break(self):
        for last in [sample(4), replace(sample(2), frame_ids=("fresh", "pair"))]:
            self.assertFalse(diagnose([sample(0), sample(1), last])["events"])

    def test_recovery_needs_three_good_rows(self):
        bad = block(vision=-1)
        interrupted = bad + [sample(3), sample(4, encoder=None)]
        good = block(5, gyro=0, encoder=0, vision=0)
        report = diagnose(interrupted + good)
        self.assertEqual([r["event"] for r in report["events"]], ["recovered", "suspected"])
        self.assertEqual(report["trace"][-2]["trust"]["camera"], .8)
        self.assertEqual(report["latest"]["trust"]["camera"], .84)
        self.assertIsNone(report["latest"]["active"])

    def test_reopen_replay_and_isolation(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"diagnostics.sqlite3"
            with closing(Monitor("SYNTHETIC", "robot", "a", path)) as monitor:
                for row in block(vision=-1):
                    monitor.update(row)
            with closing(Monitor("SYNTHETIC", "robot", "a", path)) as monitor:
                self.assertTrue(monitor.update(sample(2, vision=-1))["replayed"])
                self.assertEqual(len(monitor.history()), 1)
                with self.assertRaises(ValueError):
                    monitor.update(sample(2, vision=1))
                self.assertEqual(monitor.trust["camera"], .8)
            with closing(Monitor("SYNTHETIC", "robot", "b", path)) as monitor:
                self.assertEqual(monitor.trust["camera"], .8)
                self.assertIsNone(monitor.update(sample(0, vision=-1))["event"])
            for src, profile in [("SYNTHETIC", "other"), ("REAL_SENSOR", "robot")]:
                with closing(Monitor(src, profile, "a", path)) as monitor:
                    self.assertEqual(monitor.history(), [])
                    self.assertEqual(set(monitor.trust.values()), {1.})

    def test_reject_invalid_stream(self):
        for rows in [[], [sample(1), sample(0)], [sample(0), replace(sample(1), source="REAL_SENSOR")]]:
            with self.assertRaises(ValueError):
                diagnose(rows)

    @unittest.skipUnless(find_spec("engineering.wheel_perception"), "K2 module required")
    def test_k2_verdict_unchanged(self):
        with closing(Monitor("SYNTHETIC", "demo", "session")) as monitor:
            result = analyze(block(vision=-1), monitor=monitor)
            self.assertEqual(result["status"], "sensor_disagreement")
            self.assertIsNone(result["suspected_side"])
            self.assertEqual(result["k3"]["suspected_sensor"], "camera")
