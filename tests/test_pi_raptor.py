import contextlib
import io
import json
import unittest
import tarfile
from unittest.mock import Mock, patch
import pi4
from rpi import pi_raptor as bridge
from rpi.pi_agent import read_only_choice


class RaptorTests(unittest.TestCase):
    def test_summary_reports_last_coordinates_including_degraded(self):
        rows = [
            dict(kind="estimate",source="uwb",status="DEGRADED",x_m=0,y_m=1,t_ns=10**9),
            dict(kind="estimate",source="uwb",status="NO_FIX",t_ns=2*10**9,
                 reason="fewer_than_3_usable_anchors (2)",anchors_used=[2,3]),
            dict(kind="uwb_ins",engine="fused",type="estimate",status="VALID",t_ns=3*10**9,
                 tag_x=0,tag_y=-1,motion={"stationary":True,"stationary_s":4})]
        with patch.object(bridge,"session_dir"), patch.object(bridge,"records",return_value=rows):
            report=bridge.recorded(None)
        self.assertEqual(report["uwb"]["fusion_minus_uwb_s"],1)
        choose=Mock(return_value="summary")
        with contextlib.redirect_stdout(io.StringIO()) as log:
            bridge.interact(report,Mock(side_effect=["/summary","Summarize the session","q"]),choose,read_only_choice)
        choose.assert_called_once()
        for part in ("NO_FIX","VALID","[2, 3]","2.00 s","4.00 s","X=0.0000"):
            self.assertEqual(log.getvalue().count(part),2)

    def test_missing_reports(self):
        text=bridge.summary({"motion":{},"uwb":{},"fusion":{}})
        self.assertIn("unknown",text)
        self.assertNotIn("Estimated tag position",text)

    def test_package_is_code_only(self):
        with tarfile.open(fileobj=io.BytesIO(pi4.package(True))) as tar:
            self.assertIn("rpi/pi_raptor.py",tar.getnames())
            self.assertTrue(all(x.endswith(".py") for x in tar.getnames()))

    def test_invalid_output(self):
        result=bridge.extract({"status":"INVALID","tag_x":42,"tag_y":1},{})
        self.assertIsNone(result["fusion"]["tag_x_m"])
        self.assertIsNone(result["motion"]["stationary_at_end"])

    def test_selector_and_manual(self):
        report={"uwb":{"final_status":"NO_FIX"},"fusion":{"status":"VALID"},"motion":{"zupt_accepted":55}}
        prompt=Mock(side_effect=["Was it still?","Reset the IMU","/fusion","/anything","q"])
        choose=Mock(return_value="motion")
        with contextlib.redirect_stdout(io.StringIO()) as log:
            bridge.interact(report,prompt,choose,read_only_choice)
        text=log.getvalue()
        self.assertEqual(choose.call_count,1)
        self.assertEqual(text.count("zupt_accepted"),1)
        self.assertIn("NO_FIX",text)
        self.assertIn("VALID",text)
        self.assertEqual(text.count("Only archived"),2)

    def test_motion_question_bypasses_wrong_model_choice(self):
        prompt=Mock(side_effect=["Was the robot stationary at the end?",
                               "Was it moving when recording ended?",
                               "Was the robot stationary at the end? Reset the IMU", "q"])
        choose=Mock(return_value="fusion")
        with contextlib.redirect_stdout(io.StringIO()) as log:
            bridge.interact({"motion":{"stationary_at_end":True}},prompt,choose,read_only_choice)
        choose.assert_called_once()
        self.assertEqual(log.getvalue().count("at the end: stationary."),2)
        self.assertIn("Only archived",log.getvalue())
