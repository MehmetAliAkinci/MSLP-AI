import unittest
from mali_core.diagnosis import diagnose


class DiagnosisTests(unittest.TestCase):
    def test_coverage(self):
        for total, good, expected in [(0,0,"NO_DATA"), (2,0,"NONE"), (2,1,"PARTIAL"), (2,2,"ALL")]:
            with self.subTest(expected):
                result = diagnose({"uwb_health": {"packets": total,
                    "packets_with_3_or_more_ok_ranges": good}}, True)
                self.assertEqual(result["three_anchor_coverage"], expected)
                self.assertEqual(len(result["findings"]), int(expected != "ALL"))
                self.assertIsNone(result["seconds_since_valid_at_last_uwb_record"])

    def test_lost_fix(self):
        for end, gap in [(3000000000, 2), (0, None), (None, None)]:
            result = diagnose({"estimate_health": {
                "last_record": {"status": "NO_FIX", "t_ns": end},
                "last_recorded_metric_estimate": {"t_ns": 1000000000, "x_m": 1, "y_m": 2}
            }}, True)
            self.assertEqual(result["last_uwb_status"], "NO_FIX")
            self.assertEqual(result["seconds_since_valid_at_last_uwb_record"], gap)
            self.assertIsNone(result["live_position"])
