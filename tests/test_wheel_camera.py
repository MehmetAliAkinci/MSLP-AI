import json
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from rpi.pi_wheel_demo import Demo, Store, server_for
from rpi.wheel_camera import FRAME_BYTES, HEIGHT, WIDTH, Preview, measure


class CameraTests(unittest.TestCase):
    def test_features_and_first_frame(self):
        neutral = bytes([128]) * FRAME_BYTES
        features, tiles, previous = measure(neutral, None)
        self.assertEqual(features["luma_mean"], 128)
        self.assertTrue(features["low_contrast"])
        self.assertEqual(tiles, [0] * 16)
        self.assertIsNone(features["changed_pct"])
        stripes = (bytes([16]) * 4 + bytes([236]) * 4) * (WIDTH * HEIGHT // 8)
        features, tiles, _ = measure(stripes + neutral[WIDTH*HEIGHT:], previous)
        self.assertEqual(features["edge_pct"], 100)
        self.assertEqual(features["changed_pct"], 100)
        self.assertEqual(tiles, [100] * 16)
        with self.assertRaises(ValueError):
            measure(b"", None)

    def test_shared_feed_releases_process_and_reports_failure(self):
        script = f"import sys,time; sys.stdout.buffer.write(bytes({FRAME_BYTES})); sys.stdout.flush(); time.sleep(20)"
        proc = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE)
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        camera = Preview()
        with patch("rpi.wheel_camera.open_camera", return_value=proc) as opener:
            raw, first, _ = camera.frame()
            self.assertEqual(len(raw), FRAME_BYTES)
            self.assertEqual(camera.frame()[1], first)
            self.assertEqual(camera.selected(first["frame_id"]), (raw, first))
            opener.assert_called_once()
            with camera.cv:
                camera.last_request = 0
                self.assertTrue(camera.cv.wait_for(lambda: not camera.running, timeout=3))
            self.assertIsNotNone(proc.poll())
        with patch("rpi.wheel_camera.open_camera", side_effect=OSError("busy")):
            with self.assertRaisesRegex(RuntimeError, "busy"):
                camera.frame()

    def test_http_stream_and_selected_frame_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            demo = Demo(Store(Path(tmp) / "db"), live=True)
            features = {"frame_id": "selected", "status": "FRAME_RECEIVED", "edge_pct": 12}
            demo.preview.history.append((bytes(FRAME_BYTES), features))
            with server_for(demo, 0) as server:
                url = f"http://127.0.0.1:{server.server_port}"
                worker = threading.Thread(target=server.serve_forever)
                worker.start()
                def post(path, headers):
                    return urllib.request.urlopen(urllib.request.Request(url + path, method="POST", headers=headers), timeout=3)
                try:
                    with patch.object(demo.preview, "frame", return_value=(bytes(FRAME_BYTES), features, [0]*16)) as capture:
                        with self.assertRaises(urllib.error.HTTPError) as blocked:
                            post("/api/camera/frame", {"Origin": "http://elsewhere"})
                        self.assertEqual(blocked.exception.code, 403)
                        capture.assert_not_called()
                        with post("/api/camera/frame", {"Origin": url}) as reply:
                            self.assertEqual(len(reply.read()), FRAME_BYTES)
                            self.assertEqual(json.loads(reply.headers["X-Frame-Meta"])["features"], features)
                    headers = {"Origin": url, "X-Scenario": "live", "X-Frame": "stale"}
                    with self.assertRaises(urllib.error.HTTPError) as expired:
                        post("/api/run", headers)
                    self.assertEqual(expired.exception.code, 409)
                    with patch.object(demo, "submit", return_value=True) as submit:
                        with post("/api/run", {**headers, "X-Frame": "selected"}) as reply:
                            self.assertEqual(reply.status, 202)
                        submit.assert_called_once_with("live", True, (bytes(FRAME_BYTES), features))
                finally:
                    server.shutdown()
                    worker.join()
