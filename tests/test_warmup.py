import base64
import contextlib
import csv
import io
import json
import random
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from engineering import experiments as ex, solutions as sol, warmup
from rpi import pi_record

START = 1_800_000_000


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(t))


def session(folder, count, failed=(), name="imu-20270115T080000Z.jsonl", header=None):
    """A SYNTHETIC recorder file: one window every 20 s at rest, windows in `failed` without samples."""
    rng = random.Random(3)
    lines = [header or {"kind": "header", "schema_version": 2, "session_id": "20270115T080000Z-abc123", "cycle_id": "pilot-1",
                        "phase": "A1", "source": "SYNTHETIC", "imu_id": "board-1", "mount": "x forward, z up", "utc": iso(START),
                        "start_temp_c": None, "horizon_s": 600, "stationarity": "ASSUMED", "stationarity_checked": False}]
    for w in range(count):
        row = {"kind": "window", "utc": iso(START + 20 * w), "mono_s": 20.0 * w, "cpu_c": 50.0}
        if w in failed:
            lines.append({**row, "status": "IO_ERROR", "cpu_c": None})
            continue
        raw = b"".join(pi_record.FRAME.pack(i * 200, 0, 0, 16384, 3339 + w, 131 + rng.randint(-20, 20), 0, -131) for i in range(50))
        lines.append({**row, "status": "RECORDED", "elapsed_s": 1.0, "n": 50, "config": [0, 0, 0, 0, 0, 1, 0], "accel_range_g": 2,
                      "gyro_range_dps": 250, "raw": base64.b64encode(raw).decode()})
    path = Path(folder) / name
    path.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="ascii")
    return path


class Warmup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_curve_leaves_missing_temperature_none_and_counts_rejected(self):
        path = session(self.dir, 6, failed={1, 4})
        with path.open("a") as f:
            f.write('{"kind":"window","status":"RECORDED","utc":"2027')  # power loss during a write
        rows, damaged = warmup.curve(path)
        self.assertEqual([r["imu_temp_c"] is None for r in rows], [False, True, False, False, True, False])
        self.assertAlmostEqual(rows[0]["imu_temp_c"], 31.0, 1)
        self.assertIsNone(rows[1]["cpu_c"])
        self.assertEqual(([r["t_s"] for r in rows], rows[0]["gap_s"], rows[2]["gap_s"]), ([0, 20, 40, 60, 80, 100], None, 20))
        s = warmup.summary(rows, damaged)
        self.assertEqual(s["rejected"], {"IO_ERROR": 2, "DAMAGED_LINE": 1})
        self.assertEqual((s["windows"], s["recorded"], s["windows_per_min"], s["duration_s"]), (6, 4, 3.0, 100))
        self.assertLess(s["first_imu_temp_c"], s["last_imu_temp_c"])
        out = self.dir / "curve.csv"
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            warmup.main([str(path), "--csv", str(out)])
        with out.open(newline="") as f:
            cells = list(csv.DictReader(f))
        self.assertEqual((cells[1]["imu_temp_c"], cells[1]["status"], cells[0]["gap_s"]), ("", "IO_ERROR", ""))
        self.assertEqual(json.loads(printed.getvalue())[0]["manifest"]["phase"], "A1")

    def test_old_header_without_manifest_or_monotonic_clock(self):
        path = session(self.dir, 3, header={"kind": "header", "source": "SYNTHETIC", "sensor": "MPU6500", "stationarity": "ASSUMED"})
        lines = [json.loads(x) for x in path.read_text().splitlines()]
        path.write_text("".join(json.dumps({k: v for k, v in x.items() if k != "mono_s"}) + "\n" for x in lines), encoding="ascii")
        out = warmup.report(path)
        self.assertEqual((out["manifest"]["schema_version"], out["manifest"]["session_id"], out["manifest"]["start_temp_c"]), (1, None, None))
        self.assertEqual(out["sufficiency"]["horizon_s"], 600)
        self.assertEqual([r["t_s"] for r in warmup.curve(path)[0]], [0, 20, 40])

    def test_short_recording_fails_with_its_reason(self):
        out = warmup.sufficiency(session(self.dir, 40, failed={7}), 600)
        self.assertFalse(out["sufficient"])
        self.assertEqual(out["reason"], "39 usable windows, at least 80 needed")
        self.assertEqual((out["usable_windows"], out["not_usable"], out["physical_evidence"]), (39, {"IO_ERROR": 1}, False))
        self.assertEqual(out["targets"], {"development": 0, "selection": 0, "final": 6})

    def test_enough_windows_but_too_few_targets_six_hundred_seconds_on(self):
        out = warmup.sufficiency(session(self.dir, 100), 600)
        self.assertFalse(out["sufficient"])
        self.assertEqual(out["targets"], {"development": 16, "selection": 25, "final": 25})
        self.assertIn("600 s prediction gap only", out["reason"])
        self.assertTrue(warmup.sufficiency(self.dir / "imu-20270115T080000Z.jsonl", 60)["sufficient"])

    def test_sufficient_synthetic_session_is_counted_but_not_physical_and_final_stays_locked(self):
        path = session(self.dir, 160)
        with mock.patch.object(ex, "errors", side_effect=AssertionError("scored")), \
                mock.patch.object(sol, "estimate", side_effect=AssertionError("scored")):
            out = warmup.report(path)["sufficiency"]
        self.assertEqual((out["sufficient"], out["reason"], out["source"], out["physical_evidence"]), (True, None, "SYNTHETIC", False))
        self.assertEqual(out["targets"], {"development": 46, "selection": 40, "final": 40})
        self.assertEqual(out["targets"], {k: len(v) for k, v in ex.split(warmup.datasets.from_recordings(path, "gyro_bias").rows, 600).items()})


if __name__ == "__main__":
    unittest.main()
