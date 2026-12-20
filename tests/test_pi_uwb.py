import json
import unittest
from unittest.mock import patch
from rpi import pi_uwb


class UwbTests(unittest.TestCase):
    def test_no_anchor_and_stale(self):
        rows = [dict(anchor_id=i,status="TIMEOUT") for i in range(1,5)]
        packet = dict(tag_id=2,set_id=1,sequence=1,timestamp_ms=130,ranges=rows)
        self.assertEqual(pi_uwb.summarize([json.dumps(packet)])["status"],"T2_NO_VALID_RANGES")
        rows[0].update(status="OK",timestamp_ms=30,distance_mm=1250)
        self.assertEqual(pi_uwb.summarize([json.dumps(packet)])["invalid_lines"],1)
        rows[0]["timestamp_ms"]=125
        data=pi_uwb.summarize([json.dumps(packet)]*2)
        self.assertEqual(data["raw_ranges"]["A1"],dict(samples=1,median_m=1.25))
        self.assertEqual(data["position"],"NOT_COMPUTED")

    def test_ambiguous(self):
        with patch("rpi.pi_uwb.candidates",return_value=["a","b"]):
            self.assertEqual(pi_uwb.check()["status"],"NO_UNIQUE_JLINK")
        self.assertEqual(pi_uwb.summarize([])["status"],"NO_COMPLETE_LINES")
        self.assertEqual(pi_uwb.summarize([b'bad'])["status"],"NO_T2_PACKETS")
