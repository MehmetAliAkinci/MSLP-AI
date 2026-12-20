import subprocess
import unittest
from unittest.mock import Mock

from rpi.pi_camera import check, camera_loop, cover_test
from contextlib import redirect_stdout
import io


class CameraTests(unittest.TestCase):
    def test_live_cover_repeats_with_one_warmup(self):
        from rpi.pi_camera import live_cover
        rows = [dict(status="FRAME_RECEIVED",luma_mean=x,luma_std=y)
                for x,y in [(127.94,57.62),(12.05,3.1),(128.23,55.21)] for _ in range(3)]
        choose = Mock(side_effect=["monitor","collect_baseline","repeat_event"])
        capture = Mock(side_effect=rows*2)
        with redirect_stdout(io.StringIO()) as log:
            live_cover(1,choose=choose,capture=capture,prompt=Mock(side_effect=["","","","y","","","",""]))
        self.assertEqual(capture.call_count,18)
        self.assertEqual(choose.call_count,3)
        self.assertEqual(log.getvalue().count("Measured trend: recovered"),2)
        self.assertIn('"matches_reference": false',log.getvalue())
        self.assertIn('"matches_reference": true',log.getvalue())

    def test_live_skips_review_on_busy(self):
        from rpi.pi_camera import live_cover
        choose = Mock(return_value="monitor")
        with redirect_stdout(io.StringIO()):
            live_cover(1,choose=choose,capture=lambda:{"status":"BUSY"},prompt=lambda _:"")
        self.assertEqual(choose.call_count,1)

    def test_joint_trend(self):
        from rpi.pi_camera import trend, replay_cases
        for _, values, expected in replay_cases():
            self.assertEqual(trend(values),expected)
        self.assertEqual(trend([(100,40),(50,20),(75,30)]),"recovered")
        self.assertEqual(trend([(100,40),(50,20),(49,19)]),"persistent")
        for samples in [[],[(4,2)]*3,[(90,40),(90,3),(90,40)],[(80,30),(5,3),(55,19)],
                        [(100,40),(float("nan"),2),(100,40)]]:
            self.assertEqual(trend(samples),"uncertain")

    def test_plan_scores(self):
        import json
        from rpi.pi_camera import plan_cover
        chooser = Mock(return_value="repeat_event")
        with redirect_stdout(io.StringIO()) as log:
            self.assertFalse(plan_cover(0,chooser))
        summary = json.loads(log.getvalue().splitlines()[-1])
        self.assertEqual(summary,dict(rule_correct=4,model_matches=1,total=4,actions_executed=0))
        self.assertEqual(len(set(c.args[1] for c in chooser.call_args_list)),4)

    def test_numeric_replay(self):
        import json
        from rpi.pi_camera import review_cover
        choose = Mock(side_effect=["stable","recovered","persistent"])
        with redirect_stdout(io.StringIO()):
            self.assertTrue(review_cover(0,choose))
            self.assertFalse(review_cover(0,Mock(return_value="recovered")))
        self.assertEqual(len({call.args[0] for call in choose.call_args_list}),1)
        self.assertEqual(json.loads(choose.call_args_list[1].args[1]),
                         [[127.94,57.62],[12.05,3.1],[128.23,55.21]])

    def test_three_phases(self):
        for values, expected in [
            ([28.99,28.97,28.99],"NO_CLEAR_CONTRAST_DROP"),
            ([29,2,28],"REVERSIBLE_CONTRAST_DROP"),
            ([29,2,3],"BASELINE_NOT_RESTORED"),
            ([3,2,3],"WEAK_BASELINE"),
        ]:
            samples = [dict(status="FRAME_RECEIVED",luma_std=x,luma_mean=59)
                       for value in values for x in (value,100,value)]
            prompt = Mock(return_value="")
            with redirect_stdout(io.StringIO()):
                result = cover_test(Mock(side_effect=samples),prompt)
            self.assertEqual(result["status"],expected)
            self.assertEqual(prompt.call_count,3)

    def test_cancel_and_busy(self):
        capture = Mock(return_value={"status":"BUSY"})
        self.assertEqual(cover_test(capture,lambda _: "q")["status"],"CANCELLED")
        capture.assert_not_called()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cover_test(capture,lambda _: "")["status"],"INCOMPLETE")
        capture.assert_called_once()

    def test_loop(self):
        facts = dict(camera_drivers=["ov5647"], unicam_nodes=["video0"],
                     usb_serial_nodes=[], imu_driver_candidates=[])
        for status,low,expected in [("FRAME_RECEIVED",False,True),("FRAME_RECEIVED",True,False),
                                    ("BUSY",False,False),("TIMEOUT",False,False)]:
            capture = Mock(return_value=dict(status=status,low_contrast=low,detail="private"))
            choose = Mock(side_effect=["check_frame","frame_ok"])
            with redirect_stdout(io.StringIO()):
                report = camera_loop(facts,choose,capture)
            capture.assert_called_once_with()
            self.assertNotIn("private",choose.call_args.args[1])
            self.assertEqual(report["agrees_with_check"],expected)
            self.assertEqual(report["frame_verified"],status=="FRAME_RECEIVED")

    def test_loop_skips(self):
        capture = Mock()
        for cameras in ([],["ov5647"]):
            facts = dict(camera_drivers=cameras,unicam_nodes=["video0"],
                         usb_serial_nodes=[],imu_driver_candidates=[])
            with redirect_stdout(io.StringIO()):
                result = camera_loop(facts,Mock(return_value="check_connections"),capture)
            self.assertEqual(result["status"],"SKIPPED")
        capture.assert_not_called()

    listing = Mock(stdout=b"Available cameras\n0 : imx477\n1 : ov5647 [2592x1944]", stderr=b"")

    def test_capture(self):
        run = Mock(side_effect=[self.listing, Mock(stdout=bytes([20,100])*230400)])
        result = check(run)
        self.assertEqual(result["luma_mean"],60)
        self.assertEqual(result["luma_std"],40)
        self.assertEqual(run.call_args.args[0][1:3],["--camera","1"])
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[cmd.index("--encoding")+1], "yuv420")
        self.assertEqual(run.call_args.args[0][-2:],["-o","-"])

    def test_no_camera(self):
        run = Mock(return_value=Mock(stdout=b"",stderr=b"No cameras available"))
        self.assertEqual(check(run)["status"],"NO_UNIQUE_OV5647")
        self.assertEqual(run.call_count,1)

    def test_no_retry_on_error(self):
        for error, expected in [(Mock(stdout=b""),"UNEXPECTED_SIZE"),
                (subprocess.CalledProcessError(1,"cam",stderr=b"Device busy"),"BUSY"),
                (subprocess.TimeoutExpired("cam",15),"TIMEOUT")]:
            run = Mock(side_effect=[self.listing,error])
            self.assertEqual(check(run)["status"],expected)
            self.assertEqual(run.call_count,2)
