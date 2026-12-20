import contextlib
import io
import tarfile
import unittest
from unittest.mock import Mock,patch

import pi4
from rpi import pi_live as live


def snapshot(ports=(),usb=(),warnings=()):
    return live.scan(lambda:dict(serial_nodes=ports,usb=usb,warnings=warnings,
                     registered_i2c_clients=[],video_interfaces={},i2c_nodes=[]),
                     lambda:dict(status="FRAME_RECEIVED",low_contrast=False),
                     lambda:dict(status="SAMPLES_RECEIVED",reads=50,clipped=False))


class LiveTests(unittest.TestCase):
    def test_no_archive(self):
        with tarfile.open(fileobj=io.BytesIO(pi4.package(live=True))) as archive:
            names=archive.getnames()
            self.assertNotIn("rpi/pi_raptor.py",names)
            self.assertTrue({"rpi/pi_live.py","rpi/pi_imu.py","rpi/pi_camera.py"}<=set(names))
            self.assertTrue(all(n.endswith(".py") for n in names))

    def test_usb_is_not_a_fix(self):
        self.assertEqual(snapshot(["ttyS0"])["usb"],"NO_USB_SERIAL_DETECTED")
        self.assertEqual(snapshot(warnings=["partial"])["usb"],"UNKNOWN")
        self.assertEqual(snapshot(["ttyACM0"])["usb"],"UNIDENTIFIED_SERIAL")
        data=snapshot(["ttyACM0"],[dict(vendor="1366",product_id="0105")])
        self.assertEqual(data["usb"],"JLINK_CANDIDATE")
        self.assertEqual(data["position"],"NOT_VERIFIED")
        self.assertEqual(data["uwb_stream"],"NOT_TESTED")

    def test_busy_and_partial_failures(self):
        data=live.scan(Mock(side_effect=OSError()),lambda:dict(status="BUSY"),lambda:dict(status="IO_ERROR"))
        self.assertEqual(set(live.options(data)),{"check_camera","check_imu","verify_usb"})
        self.assertIn("unavailable",live.advise(data,Mock(return_value="motion_test")))
        self.assertIn("unavailable",live.advise(data,Mock(side_effect=TimeoutError())))

    def test_recheck(self):
        measure=Mock(side_effect=[snapshot(),snapshot(["ttyUSB0"])])
        with contextlib.redirect_stdout(io.StringIO()) as log:
            live.interact(Mock(side_effect=["","q"]),Mock(return_value="motion_test"),measure)
        self.assertEqual(measure.call_count,2)
        self.assertIn('["NO_USB_SERIAL_DETECTED", "UNIDENTIFIED_SERIAL"]',log.getvalue())

    def test_system_imu(self):
        with patch("rpi.pi_live.subprocess.run",return_value=Mock(stdout=b'{"status":"BUSY"}')) as run:
            self.assertEqual(live.read_imu()["status"],"BUSY")
            self.assertIn("-I",run.call_args.args[0])
