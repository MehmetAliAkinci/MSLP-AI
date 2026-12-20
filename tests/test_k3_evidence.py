import importlib.util
import json
import unittest
from unittest.mock import patch

from engineering.optical_flow import WIDTH, HEIGHT, measure, orientation_candidate
from engineering.sensor_evidence import EvidenceStream, analyze, synthetic

K2 = importlib.util.find_spec("engineering.wheel_perception") is not None
VISION = all(importlib.util.find_spec(m) for m in ("numpy", "cv2"))
SRC = "SYNTHETIC"


def images():
    import numpy as np
    frame = np.random.default_rng(3).integers(30, 221, (HEIGHT, WIDTH), dtype=np.uint8)
    return frame, np.roll(frame, 4, axis=1)


def yuv(image):
    return image.tobytes() + bytes([128]) * (WIDTH * HEIGHT // 2)


@unittest.skipUnless(VISION, "Requires NumPy and OpenCV")
class OpticalFlow(unittest.TestCase):
    def test_orientation_requires_both_reference_turns(self):
        a, b = map(yuv, images())
        pos, neg = measure(a, b, .25), measure(b, a, .25)
        self.assertIsNone(orientation_candidate([(1, pos)] * 6))
        pairs = [(1, neg), (-1, pos)] * 3
        self.assertEqual(orientation_candidate(pairs), -1)
        self.assertIsNone(orientation_candidate(pairs + [(1, pos)]))

    def test_translation_and_orientation(self):
        a, b = map(yuv, images())
        for sign in (-1, 1):
            result = measure(a, b, .25, rightward_yaw_sign=sign)
            self.assertEqual(result.direction, sign)
            self.assertAlmostEqual(result.dx_px, 4., delta=.15)
            self.assertGreaterEqual(result.tiles, 8)
            self.assertEqual(measure(b, a, .25, rightward_yaw_sign=sign).direction, -sign)
            self.assertEqual(measure(a, a, .25, rightward_yaw_sign=sign).direction, 0)
        self.assertIsNone(measure(a, b, .25).direction)

    def test_low_quality(self):
        import numpy as np
        a, b = images()
        roi = np.full_like(a, 110)
        roi[80:160, 100:200] = a[80:160, 100:200]
        for x, y in [(a, np.zeros_like(a)), (a, np.roll(a, 5, axis=0)), (roi, np.roll(roi, 5, axis=1))]:
            result = measure(yuv(x), yuv(y), .25, rightward_yaw_sign=1)
            self.assertIsNone(result.direction)
            self.assertNotEqual(result.quality, "good")

    def test_moving_foreground(self):
        a, b = images()
        b[60:155, 70:170] = a[60:155, 76:176]
        flow = measure(yuv(a), yuv(b), .25, rightward_yaw_sign=1)
        self.assertEqual(flow.direction, 1)
        self.assertAlmostEqual(flow.dx_px, 4, delta=.4)

    def test_no_opencv(self):
        with patch.dict("sys.modules", {"cv2": None}):
            self.assertEqual(measure(*map(yuv, images()), .25).reason, "opencv_missing")


class Timing(unittest.TestCase):
    def test_expired_reference_and_unverified_axes(self):
        stream = EvidenceStream(SRC, channels={"A": "right"}, track_m=.4)
        stream.push("start", 0., None)
        row = stream.push("end", .25, None,
            gyro=dict(source=SRC, t_s=.125, gyro_z_rad_s=.2, body_verified=False),
            command=dict(source=SRC, t_s=.1, until_s=.3, expected_yaw_rad_s=0),
            encoder=dict(source=SRC, t_s=.125, speeds_m_s={"A": .2, "B": .25}))
        self.assertIsNone(row.window["expected_yaw_rad_s"])
        self.assertIsNone(row.window["gyro_z_rad_s"])
        self.assertIsNone(row.left_m_s)
        self.assertEqual(row.right_m_s, .2)
        self.assertIsNone(row.encoder_yaw_rad_s)
        self.assertIsNone(row.window["flow_direction"])

    def test_reject_bad_time_and_source(self):
        s = EvidenceStream(SRC)
        s.push("a", 0., None)
        for frame, t in [("b", -1.), ("a", .25), ("c", float("nan"))]:
            with self.assertRaises(ValueError):
                s.push(frame, t, None)
        with self.assertRaises(ValueError):
            s.push("b", .25, None, gyro={"source": "REAL_SENSOR"})
        row = s.push("b", .25, None, gyro=dict(source=SRC, t_s=.24, body_verified=True, gyro_z_rad_s=.3))
        self.assertIsNone(row.window["gyro_z_rad_s"])
        with self.assertRaises(ValueError):
            analyze([row, row])
        with self.assertRaises(ValueError):
            EvidenceStream(SRC, channels={"a":"left", "b":"left"})

    def test_gap(self):
        s = EvidenceStream(SRC)
        s.push("a", 0., None)
        row = s.push("b", 1., None, gyro=dict(source=SRC, t_s=.5, body_verified=True, gyro_z_rad_s=.3))
        self.assertEqual(row.flow.reason, "frame_interval")
        self.assertIsNone(row.window["gyro_z_rad_s"])


@unittest.skipUnless(K2 and VISION, "Requires K2, NumPy and OpenCV")
class K2Contract(unittest.TestCase):
    def test_real_classifier_and_qwen_input(self):
        from rpi.pi_wheel_demo import request_for
        cases = [(4,.25,0., "unexpected_turn"), (-4,-.25,0., "unexpected_turn"),
                 (-4,.25,0., "sensor_disagreement"), (4,.25,.25, "consistent"),
                 (0,0.,0., "consistent"), (4,.25,None, "observed_only")]
        for shift, yaw, ref, expected in cases:
            rows = synthetic(shift, expected=ref, yaw=yaw)
            result = analyze(rows)
            self.assertEqual(result["status"], expected)
            self.assertEqual(result["corroborated"], expected == "unexpected_turn")
            self.assertIsNone(result["suspected_side"])
            messages, _ = request_for(result, SRC)
            facts = json.loads(messages[-1]["content"])
            self.assertEqual(facts["source"], SRC)
            self.assertEqual(len(facts["observations"]), 3)
            self.assertEqual(facts["observations"][0][3], rows[0].flow.direction)

    def test_shared_preview_without_camera_process(self):
        from rpi.wheel_camera import Preview
        p = Preview()
        a, b = map(yuv, images())
        s = EvidenceStream("REAL_SENSOR", rightward_yaw_sign=1)
        with patch("rpi.wheel_camera.open_camera") as opener:
            p.latest = (1., a, {"frame_id": "a"}, [])
            self.assertIsNone(s.from_preview(p, clock=lambda: 1.1))
            self.assertIsNone(s.from_preview(p, clock=lambda: 1.2))
            p.latest = (1.25, b, {"frame_id": "b"}, [])
            row = s.from_preview(p, clock=lambda: 1.3)
            self.assertEqual(row.flow.direction, 1)
            self.assertIsNone(row.window["gyro_z_rad_s"])
            self.assertIsNone(s.from_preview(p, clock=lambda: 3.))
            opener.assert_not_called()
