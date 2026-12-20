import json
import struct
import tempfile
import unittest
from pathlib import Path

from rpi import pi_record as r


class Bus:
    def __init__(self, regs=None):
        self.regs = {0x75:0x70, 0x19:0, 0x1A:3, 0x1B:0, 0x1C:0, 0x1D:0, 0x6B:1, 0x6C:0, **(regs or {})}

    def read_byte_data(self, _, i):
        return self.regs[i]

    def read_i2c_block_data(self, *_):
        return list(struct.pack(">7h", 0, 0, 16384, 3339, 131, 0, -131))


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class Record(unittest.TestCase):
    def test_capture_round_trip(self):
        c = Clock()
        w = r.capture(Bus(), 2.5, clock=c, pause=c.sleep)
        self.assertEqual(w["status"], "RECORDED")
        t, acc, temp, gyro = r.decode(w)[10]
        self.assertAlmostEqual(t, .2, 3)
        self.assertEqual(acc, (0, 0, 1))
        self.assertAlmostEqual(temp, 31, 1)
        self.assertEqual([round(x, 6) for x in gyro], [1, 0, -1])

    def test_refuses_bad_states_and_yields(self):
        c = Clock()
        for regs, want in (({0x75:0x71}, "UNEXPECTED_ID"), ({0x6B:0x40}, "ASLEEP_OR_LIMITED"), ({0x1B:4}, "NONSTANDARD_CONFIG")):
            self.assertEqual(r.capture(Bus(regs), 1, clock=c, pause=c.sleep)["status"], want)
        w = r.capture(Bus(), 60, lambda: True, clock=c, pause=c.sleep)
        self.assertEqual((w["status"], w["n"]), ("INTERRUPTED", 50))

    def test_record_pauses_for_assistant_and_backs_off(self):
        with tempfile.TemporaryDirectory() as d:
            c, reads = Clock(), []
            def read(_):
                reads.append(c.t)
                return {"status": "IO_ERROR"}
            path = r.record(Path(d), .5, Path(d), read=read, clock=c, sleep=c.sleep, busy=lambda: c.t < 60)
            rows = [json.loads(x) for x in path.read_text().splitlines()]
        self.assertEqual([x.get("status") for x in rows[1:4]], ["YIELDED_TO_ASSISTANT"] * 3)
        self.assertEqual(rows[-1]["reason"], "TIME_LIMIT")
        self.assertEqual(reads[0], 60)
        self.assertLess(len(reads), 12)

    def test_lock_table_is_only_read(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(r.locked(Path(d) / "missing"))


if __name__ == "__main__":
    unittest.main()
