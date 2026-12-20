"""Synthetic checks of the IMU mount transform and gyro calibration. Every sample here is SYNTHETIC."""
import importlib.util
import itertools
import math
import random
import unittest

from engineering import imu_calibration as cal
from engineering.mount_transform import AXES, Mount, MountError, determinant, dps_to_rad_s, mount, rad_s_to_dps, rotation_problems

HW = {"imu_id": "synthetic-board", "sensor": "MPU6500", "gyro_range_dps": 250, "accel_range_g": 2}
BIAS_DPS = (0.8, -0.4, 0.3)


def samples(true_mount, n=150, body_rate_dps=(0.0, 0.0, 0.0), bias=BIAS_DPS, start=0.0, dt=0.02, seed=1, noise_dps=.05):
    """Sensor-frame samples of a board mounted as `true_mount`, with gravity along body +z."""
    m = mount(true_mount).matrix
    to_sensor = lambda v: tuple(math.fsum(m[r][c] * v[r] for r in range(3)) for c in range(3))  # transpose
    rng = random.Random(seed)
    g, w = to_sensor((0.0, 0.0, 1.0)), to_sensor(body_rate_dps)
    return [(round(start + i * dt, 6), tuple(a + rng.gauss(0, .002) for a in g), 30.0,
             tuple(x + b + rng.gauss(0, noise_dps) for x, b in zip(w, bias))) for i in range(n)]


def verified(true_mount="+y,-x,+z", declared=None):
    profile = cal.calibrate(samples(true_mount), HW, "SYNTHETIC", declared or true_mount, utc="2027-01-15T08:00:00Z")
    left = samples(true_mount, 60, (0, 0, 30), start=10, seed=2)
    right = samples(true_mount, 60, (0, 0, -30), start=20, seed=3)
    return cal.verify_turns(profile, left, right)


class MountTransform(unittest.TestCase):
    def test_exactly_the_24_proper_rotations_are_accepted(self):
        accepted = []
        for order in itertools.permutations(AXES):
            for signs in itertools.product("+-", repeat=3):
                spec = [s + a for s, a in zip(signs, order)]
                try:
                    accepted.append(Mount(spec))
                except MountError as exc:
                    self.assertIn("left-handed", str(exc))
        self.assertEqual(len(accepted), 24)
        self.assertTrue(all(determinant(m.matrix) == 1 for m in accepted))

    def test_invalid_mappings_give_every_reason(self):
        for spec, text in (("+x,+x,+z", "used for more than one"), ("+x,+y,-z", "left-handed"),
                           ("+x,+w,+z", "not a signed sensor axis"), ("x,+y,+z", "not a signed sensor axis"),
                           ("+x,+y", "expected 3")):
            with self.subTest(spec=spec), self.assertRaises(MountError) as caught:
                mount(spec)
            self.assertIn(text, str(caught.exception))
        self.assertIn("not perpendicular", " ".join(rotation_problems(((1, 0, 0), (1, 0, 0), (0, 0, 1)))))
        self.assertIn("length", " ".join(rotation_problems(((2, 0, 0), (0, 1, 0), (0, 0, 1)))))
        self.assertEqual(rotation_problems(((0, -1, 0), (1, 0, 0), (0, 0, 1))), [])

    def test_sensor_to_body(self):
        m = mount(" +Y, -x , +z ")
        self.assertEqual(str(m), "+y,-x,+z")
        self.assertEqual(m.to_body((1.0, 2.0, 3.0)), (2.0, -1.0, 3.0))
        self.assertEqual(mount("+x,-y,-z").to_body((0.0, 0.0, 1.0)), (0.0, 0.0, -1.0))  # board upside down
        self.assertIs(mount(m), m)

    def test_unit_conversion(self):
        self.assertAlmostEqual(dps_to_rad_s(180), math.pi)
        self.assertAlmostEqual(rad_s_to_dps(math.pi / 2), 90)
        for a, b in zip(rad_s_to_dps(dps_to_rad_s((1.5, -30.0, 250.0))), (1.5, -30.0, 250.0)):
            self.assertAlmostEqual(a, b)


class Calibration(unittest.TestCase):
    def test_bias_is_recovered_and_synthetic_is_not_physical_evidence(self):
        p = cal.calibrate(samples("+y,-x,+z"), HW, "SYNTHETIC", "+y,-x,+z", utc="2027-01-15T08:00:00Z")
        self.assertEqual((p["status"], p["problems"], p["source"], p["physical_evidence"]), ("VALID", [], "SYNTHETIC", False))
        for got, want in zip(p["gyro_bias_dps"], BIAS_DPS):
            self.assertAlmostEqual(got, want, delta=.02)
        for rad, deg in zip(p["gyro_bias_rad_s"], p["gyro_bias_dps"]):
            self.assertAlmostEqual(rad, math.radians(deg), places=8)
        self.assertEqual(p["axes"], {"z_up": "consistent", "yaw_sign": "unchecked", "x_forward": "unverified"})
        self.assertFalse(p["yaw_verified"])
        self.assertLess(p["tilt_deg"], 1)
        self.assertEqual(p["quality"]["samples"], 150)
        again = cal.calibrate(samples("+y,-x,+z"), HW, "SYNTHETIC", "+y,-x,+z", utc="2027-01-15T08:00:00Z")
        self.assertEqual(again["profile_id"], p["profile_id"])
        self.assertRegex(p["profile_id"], r"^imu-cal-[0-9a-f]{12}$")
        later = cal.calibrate(samples("+y,-x,+z"), HW, "SYNTHETIC", "+y,-x,+z", utc="2027-01-16T08:00:00Z")
        self.assertNotEqual(later["profile_id"], p["profile_id"])

    def test_rest_checks_reject_with_reasons(self):
        moving = samples("+x,+y,+z", body_rate_dps=(0, 0, 20))
        noisy = samples("+x,+y,+z", noise_dps=3)
        clipped = samples("+x,+y,+z")
        clipped[5] = clipped[5][:3] + ((250.0, 0.0, 0.0),)
        frozen = [samples("+x,+y,+z")[0]] * 60
        backwards = samples("+x,+y,+z")
        backwards[10] = (backwards[8][0],) + backwards[10][1:]
        gap = [s if i < 75 else (s[0] + 1.0,) + s[1:] for i, s in enumerate(samples("+x,+y,+z"))]
        nan = samples("+x,+y,+z")
        nan[3] = nan[3][:3] + ((math.nan, 0.0, 0.0),)
        for name, data, hw, text in (
                ("rotation", moving, HW, "rotation or bias"), ("scatter", noisy, HW, "motion (rotation)"),
                ("clipped", clipped, HW, "clipped"), ("frozen", frozen, HW, "frozen"),
                ("short", samples("+x,+y,+z", 20), HW, "at least 40"), ("backwards", backwards, HW, "do not increase"),
                ("gap", gap, HW, "gaps longer"), ("nan", nan, HW, "non-finite"),
                ("identity", samples("+x,+y,+z"), {**HW, "imu_id": None}, "imu_id missing")):
            with self.subTest(name):
                p = cal.calibrate(data, hw, "SYNTHETIC", "+x,+y,+z")
                self.assertEqual(p["status"], "REJECTED")
                self.assertIsNone(p["gyro_bias_dps"])
                self.assertIn(text, " ".join(p["problems"]))
        with self.assertRaises(ValueError):
            cal.calibrate(samples("+x,+y,+z"), HW, "REAL", "+x,+y,+z")
        with self.assertRaises(MountError):
            cal.calibrate(samples("+x,+y,+z"), HW, "SYNTHETIC", "+x,+y,-z")

    def test_no_mount_is_assumed(self):
        p = cal.calibrate(samples("+x,+y,+z"), HW, "SYNTHETIC")
        self.assertEqual((p["status"], p["mount"], p["axes"]["z_up"]), ("VALID", None, "unchecked"))
        out = cal.verify_turns(p, samples("+x,+y,+z", 60, (0, 0, 30)), samples("+x,+y,+z", 60, (0, 0, -30)))
        self.assertFalse(out["yaw_verified"])
        self.assertIsNone(out["turn_checks"])
        self.assertTrue(all(r["reason"] == "MOUNT_UNVERIFIED" for r in cal.body_rates(p, samples("+x,+y,+z", 5), HW)["rows"]))


class TurnSigns(unittest.TestCase):
    def test_left_positive_right_negative_for_several_mounts(self):
        for true in ("+x,+y,+z", "+y,-x,+z", "-x,-y,+z", "-y,+x,+z"):
            with self.subTest(true):
                p = verified(true)
                self.assertTrue(p["yaw_verified"], p["mount_problems"])
                self.assertEqual({d: c["result"] for d, c in p["turn_checks"].items()}, {"left": "OK", "right": "OK"})
                self.assertGreater(p["turn_checks"]["left"]["mean_z_rad_s"], 0)
                self.assertLess(p["turn_checks"]["right"]["mean_z_rad_s"], 0)
                self.assertAlmostEqual(p["turn_checks"]["left"]["integrated_z_deg"], 30 * 59 * .02, delta=1)
                self.assertEqual(p["axes"]["x_forward"], "unverified")

    def test_swapped_turn_labels_are_caught(self):
        p = cal.calibrate(samples("+x,+y,+z"), HW, "SYNTHETIC", "+x,+y,+z")
        out = cal.verify_turns(p, samples("+x,+y,+z", 60, (0, 0, -30)), samples("+x,+y,+z", 60, (0, 0, 30)))
        self.assertFalse(out["yaw_verified"])
        self.assertEqual({c["result"] for c in out["turn_checks"].values()}, {"SIGN_INVERTED"})
        self.assertIn("opposite sign", " ".join(out["mount_problems"]))
        self.assertEqual(p["turn_checks"], None)  # the input profile is not changed

    def test_upside_down_declaration_fails_gravity_and_sign(self):
        p = verified("+x,+y,+z", declared="+x,-y,-z")
        self.assertEqual(p["axes"]["z_up"], "contradicted")
        self.assertGreater(p["tilt_deg"], 170)
        self.assertEqual({c["result"] for c in p["turn_checks"].values()}, {"SIGN_INVERTED"})
        self.assertFalse(p["yaw_verified"])

    def test_board_on_its_side_fails_gravity_and_axis(self):
        p = verified("+y,+z,+x", declared="+x,+y,+z")  # sensor x points up, declared as level
        self.assertEqual(p["axes"]["z_up"], "contradicted")
        self.assertIn("from measured up", " ".join(p["mount_problems"]))
        self.assertEqual({c["result"] for c in p["turn_checks"].values()}, {"WRONG_AXIS"})
        self.assertEqual(p["turn_checks"]["left"]["dominant_body_axis"], "x")
        self.assertFalse(p["yaw_verified"])

    def test_wrong_heading_axis_is_not_detected_by_yaw_checks(self):
        p = verified("+y,-x,+z", declared="+x,+y,+z")  # same z, x and y swapped
        self.assertTrue(p["yaw_verified"])
        self.assertEqual(p["axes"]["x_forward"], "unverified")

    def test_no_turn_and_bad_turn_data(self):
        p = cal.calibrate(samples("+x,+y,+z"), HW, "SYNTHETIC", "+x,+y,+z")
        self.assertEqual(cal.turn_check(p, samples("+x,+y,+z", 60), "left")["result"], "NO_TURN")
        fast = samples("+x,+y,+z", 60, (0, 0, 260))
        self.assertEqual(cal.turn_check(p, fast, "left")["result"], "INVALID_DATA")
        back = samples("+x,+y,+z", 60, (0, 0, 30))
        back[4] = (back[2][0],) + back[4][1:]
        self.assertIn("do not increase", " ".join(cal.turn_check(p, back, "left")["problems"]))
        with self.assertRaises(KeyError):
            cal.turn_check(p, back, "up")


class BodyRates(unittest.TestCase):
    def test_verified_profile_gives_bias_corrected_rad_s(self):
        p = verified("+y,-x,+z")
        out = cal.body_rates(p, samples("+y,-x,+z", 50, (0, 0, 30), start=40, seed=4), HW)
        self.assertEqual((out["unit"], out["source"], out["invalid"], out["hardware_mismatch"]), ("rad/s", "SYNTHETIC", {}, []))
        self.assertAlmostEqual(sum(r["gyro_z_rad_s"] for r in out["rows"]) / 50, math.radians(30), delta=.002)
        rest = cal.body_rates(p, samples("+y,-x,+z", 50, start=50, seed=5), HW)
        self.assertLess(abs(sum(r["gyro_z_rad_s"] for r in rest["rows"]) / 50), .001)
        self.assertEqual(set(out["rows"][0]), {"t_s", "gyro_z_rad_s", "valid", "reason"})

    def test_invalid_samples_and_hardware_give_none(self):
        p = verified("+x,+y,+z")
        base = samples("+x,+y,+z", 7, (0, 0, 10), start=1)
        rows = [base[0], base[1], (base[1][0],) + base[2][1:], (math.nan,) + base[3][1:],
                base[4][:3] + ((0.0, math.inf, 0.0),), base[5][:3] + ((0.0, 0.0, -250.0),), base[6]]
        out = cal.body_rates(p, rows, HW)
        self.assertEqual([r["reason"] for r in out["rows"]],
                         [None, None, "TIME_NOT_INCREASING", "TIME_INVALID", "VALUE_INVALID", "CLIPPED", None])
        self.assertEqual([r["gyro_z_rad_s"] is None for r in out["rows"]], [False, False, True, True, True, True, False])
        other = cal.body_rates(p, base, {**HW, "imu_id": "board-2", "gyro_range_dps": 500})
        self.assertEqual(other["hardware_mismatch"], ["imu_id", "gyro_range_dps"])
        self.assertEqual(other["invalid"], {"PROFILE_HARDWARE_MISMATCH": 7})
        regs = {**p, "hardware": {**HW, "registers": [0, 3, 0, 0, 0, 1, 0]}}
        self.assertEqual(cal.hardware_mismatch(regs["hardware"], {**HW, "registers": (0, 1, 0, 0, 0, 1, 0)}), ["registers"])
        self.assertEqual(cal.hardware_mismatch(regs["hardware"], HW), [])
        rejected = cal.calibrate(samples("+x,+y,+z", 20), HW, "SYNTHETIC", "+x,+y,+z")
        self.assertEqual(cal.body_rates(rejected, base, HW)["invalid"], {"PROFILE_REJECTED": 7})

    @unittest.skipUnless(importlib.util.find_spec("engineering.wheel_perception"), "K2 wheel_perception is on feat/k2-wheel-advisor")
    def test_rows_feed_k2_windows(self):
        from engineering.wheel_perception import Window, analyze
        rows = cal.body_rates(verified("+x,+y,+z"), samples("+x,+y,+z", 6, (0, 0, 13), dt=1, start=100), HW)["rows"]
        result = analyze([Window(r["t_s"], r["gyro_z_rad_s"], 0.0) for r in rows])
        self.assertEqual(result["status"], "unexpected_turn")


if __name__ == "__main__":
    unittest.main()
