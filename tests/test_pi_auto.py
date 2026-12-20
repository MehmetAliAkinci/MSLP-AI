import contextlib
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import Mock,patch

import pi4
from rpi import pi_auto
from rpi import pi_uwb


def sample(status="RANGES_RECEIVED"):
    return dict(camera=dict(status="FRAME_RECEIVED"),imu=dict(status="SAMPLES_RECEIVED"),
                uwb=dict(status=status,t2_packets=8))


class AutoTests(unittest.TestCase):
    def test_pack(self):
        with tarfile.open(fileobj=io.BytesIO(pi4.package(auto=True))) as tar:
            self.assertTrue({"rpi/pi_auto.py","rpi/pi_uwb.py","rpi/pi_imu.py","rpi/pi_live.py"}<=set(tar.getnames()))
            self.assertNotIn("rpi/pi_raptor.py",tar.getnames())

    def test_busy(self):
        with patch("rpi.pi_uwb.candidates",return_value=["/dev/ttyACM0"]),patch("rpi.pi_uwb.in_use",return_value=True):
            self.assertEqual(pi_uwb.check()["status"],"BUSY")

    def test_no_candidate(self):
        with patch("rpi.pi_auto.scan",return_value=dict(usb="UNIDENTIFIED_SERIAL")),patch("rpi.pi_auto.system_check") as probe:
            self.assertEqual(pi_auto.measure()["uwb_stream"],"NO_JLINK_CANDIDATE")
            probe.assert_not_called()

    def test_rounds(self):
        emit=Mock()
        result=pi_auto.run(emit,Mock(side_effect=[sample(),sample(),sample("T2_NO_VALID_RANGES")]),Mock())
        self.assertEqual(result["passing_scans"]["uwb"],2)
        self.assertEqual(result["result"],"REVIEW_REQUIRED")
        self.assertEqual(emit.call_count,4)
        self.assertIn("anchor",pi_auto.propose(result,None)["advice"])

    def test_model_selection(self):
        result=pi_auto.aggregate([sample()]*3)
        self.assertEqual(pi_auto.propose(result,Mock(return_value="range"))["source"],"Qwen")
        self.assertEqual(result["position"],"NOT_COMPUTED")

    def test_failed_model_keeps_report(self):
        with tempfile.TemporaryDirectory() as temp,contextlib.redirect_stdout(io.StringIO()):
            path=Path(temp)/"report.jsonl"
            result=pi_auto.aggregate([sample()]*3)
            with patch("rpi.pi_auto.run",return_value=result):
                pi_auto.session(path,Mock(side_effect=SystemExit("missing model")),None)
            rows=[json.loads(line) for line in path.read_text().splitlines()]
            self.assertEqual(rows[-2]["status"],"ADVICE_UNAVAILABLE")
            self.assertTrue(rows[-1]["finished"])

    def test_windows_log(self):
        with tempfile.TemporaryDirectory() as temp,patch("pi4.pi.ROOT",Path(temp)),patch("pi4.package",return_value=b"abc"),patch("pi4.subprocess.Popen") as spawn,contextlib.redirect_stdout(io.StringIO()):
            proc=spawn.return_value.__enter__.return_value
            proc.stdout=[b'notice\n',b'{"finished":true}\n']
            proc.wait.return_value=0
            self.assertEqual(pi4.auto_remote(),0)
            self.assertIn("--auto",spawn.call_args.args[0][-1])
            self.assertTrue(json.loads(next(Path(temp).glob("*.jsonl")).read_text())["finished"])
