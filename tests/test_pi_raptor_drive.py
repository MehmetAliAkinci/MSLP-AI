import unittest

from rpi import pi_raptor_drive as drive


IDLE = (
    b"DUR       | SOL     0/   0.0 rpm  0.00 m/s | SAG     0/   0.0 rpm  0.00 m/s "
    b"| x     0.0  y     0.0 cm  donus     0.0  yol     0.0 cm | yok"
)
MOVING = IDLE.replace(b"DUR", b"ILERI").replace(b"0/   0.0 rpm", b"25/  24.0 rpm")


class FakePort:
    def __init__(self, line=IDLE):
        self.line = line
        self.writes = []
        self.resets = 0

    def reset_input_buffer(self):
        self.resets += 1

    def readline(self, size):
        return self.line

    def write(self, payload):
        self.writes.append(payload)
        return len(payload)


class RaptorDriveTests(unittest.TestCase):
    def test_parse_v2_and_require_idle(self):
        self.assertTrue(drive.parse(IDLE).idle())
        self.assertFalse(drive.parse(MOVING).idle())
        self.assertIsNone(drive.parse(IDLE.replace(b"donus", b"heading")))
        port = FakePort(MOVING)
        with self.assertRaisesRegex(RuntimeError, "indicates motion"):
            drive.pulse(port, "forward")
        self.assertEqual(port.writes, [])

    def test_each_movement_pulse_stops_and_rechecks_telemetry(self):
        for prompt, expected in (("go front", b"I 30\n"), ("start", b"I 30\n"), ("go back", b"G 30\n"),
                                 ("turn left", b"L 60\n"), ("turn right", b"R 60\n")):
            intent, source = drive.interpret(prompt, use_model=False)
            self.assertEqual(source, "Rules")
            with self.subTest(intent=intent):
                port, waits = FakePort(), []
                self.assertTrue(drive.pulse(port, intent, wait=waits.append).idle())
                self.assertEqual(port.writes, [expected, expected, b"S\n"])
                self.assertEqual(waits, [.25, .25])
                self.assertEqual(port.resets, 2)
        port = FakePort()
        self.assertTrue(drive.pulse(port, "stop").idle())
        self.assertEqual(port.writes, [b"S\n"])

    def test_interruption_sends_stop(self):
        port = FakePort()

        def interrupted(seconds):
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            drive.pulse(port, "forward", wait=interrupted)
        self.assertEqual(port.writes, [b"I 30\n", b"S\n"])
