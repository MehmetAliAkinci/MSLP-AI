import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from engineering.drive_preview import DrivePreview, known_intent
from rpi.pi_wheel_demo import Demo, Store, server_for


class DrivePreviewTests(unittest.TestCase):
    def test_single_step_commands(self):
        preview = DrivePreview()
        for prompt in ("Start motion!", "turn right", "turn left", "stop"):
            preview.step(known_intent(prompt), "Rules", prompt)
        self.assertAlmostEqual(preview.pose[0], .2)
        self.assertAlmostEqual(preview.trace[2][2], -math.pi / 4)
        self.assertAlmostEqual(preview.pose[2], 0)
        self.assertEqual(preview.last["intent"], "stop")
        self.assertIsNone(known_intent("don't turn left and then start"))

    def test_forward_and_reverse_prompts_follow_the_current_heading(self):
        preview = DrivePreview()
        for prompt, expected in (("go front", "forward"), ("go back", "backward"), ("start", "forward"),
                                 ("turn right", "right"), ("move backwards", "backward"), ("stop", "stop")):
            self.assertEqual(known_intent(prompt), expected)
            preview.step(expected, "Rules", prompt)
        self.assertAlmostEqual(preview.trace[2][0], 0)
        self.assertAlmostEqual(preview.pose[0], .2 - .2 / math.sqrt(2))
        self.assertAlmostEqual(preview.pose[1], .2 / math.sqrt(2))
        self.assertAlmostEqual(preview.pose[2], -math.pi / 4)

    def test_http_route_and_model_allowlist(self):
        def infer(messages, schema, stage):
            self.assertIn("unsupported", schema["properties"]["intent"]["enum"])
            self.assertIn("backward", schema["properties"]["intent"]["enum"])
            intent = "right" if messages[1]["content"] == "face clockwise" else "send_gpio"
            return "test-Qwen", {"intent": intent}

        with TemporaryDirectory() as folder:
            demo = Demo(Store(Path(folder) / "db"), infer=infer, drive=True)
            with server_for(demo, 0) as server:
                worker = threading.Thread(target=server.serve_forever)
                worker.start()
                url = f"http://127.0.0.1:{server.server_port}"
                def post(text, origin=url):
                    return urlopen(Request(url + "/api/drive-preview", json.dumps({"prompt": text}).encode(),
                                           {"Origin": origin, "Content-Type": "application/json"}), timeout=3)
                try:
                    with self.assertRaises(HTTPError) as err:
                        post("start action", "https://elsewhere.example")
                    self.assertEqual(err.exception.code, 403)
                    for text, expected in (("start action", "forward"), ("go back", "backward"), ("face clockwise", "right"),
                                           ("activate hardware", "unsupported")):
                        with post(text) as reply:
                            self.assertEqual(reply.status, 202)
                        for _ in range(100):
                            if demo.snapshot()["active"] is None:
                                break
                            time.sleep(.02)
                        self.assertEqual(demo.snapshot()["drive"]["last"]["intent"], expected)
                    self.assertAlmostEqual(demo.drive.pose[0], 0)
                    self.assertAlmostEqual(demo.drive.pose[2], -math.pi / 4)
                finally:
                    server.shutdown()
                    worker.join()
