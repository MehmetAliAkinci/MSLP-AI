"""Demand-driven OV5647 preview. Keep pixels in RAM and share one camera process."""
from collections import deque
from datetime import datetime, timezone
import math
import os
import re
import select
import subprocess
import threading
import time

WIDTH, HEIGHT = 320, 240
FRAME_BYTES = WIDTH * HEIGHT * 3 // 2
FPS = 4


def measure(raw, previous):
    """Sample luma on a four-pixel grid. Detail measures horizontal intensity steps."""
    if len(raw) != FRAME_BYTES:
        raise ValueError("Incomplete camera frame")
    sample = b"".join(raw[y * WIDTH:(y + 1) * WIDTH:4] for y in range(0, HEIGHT, 4))
    mean = sum(sample) / len(sample)
    contrast = math.sqrt(sum((v - mean) ** 2 for v in sample) / len(sample))
    across, down = WIDTH // 4, HEIGHT // 4
    hits = [0] * 16
    counts = [0] * 16
    for y in range(down):
        for x in range(1, across):
            i = y * across + x
            tile = (4 * y // down) * 4 + 4 * x // across
            counts[tile] += 1
            hits[tile] += abs(sample[i] - sample[i - 1]) >= 16
    change = None if previous is None else round(
        100 * sum(abs(a - b) >= 16 for a, b in zip(sample, previous)) / len(sample), 1)
    features = dict(status="FRAME_RECEIVED", luma_mean=round(mean, 1), luma_std=round(contrast, 1),
                    low_contrast=contrast < 5, edge_pct=round(100 * sum(hits) / sum(counts), 1),
                    changed_pct=change)
    tiles = [round(100 * h / n, 1) for h, n in zip(hits, counts)]
    return features, tiles, sample


def open_camera():
    listing = subprocess.run(["rpicam-vid", "--list-cameras"], capture_output=True, timeout=4, check=True)
    indices = re.findall(rb"^\s*(\d+)\s*:\s*ov5647\b", listing.stdout + b"\n" + listing.stderr, re.M | re.I)
    if len(indices) != 1:
        raise RuntimeError("A unique OV5647 camera was not found.")
    return subprocess.Popen(["rpicam-vid", "--camera", indices[0].decode(), "-n", "-t", "0",
                             "--width", str(WIDTH), "--height", str(HEIGHT), "--framerate", str(FPS),
                             "--codec", "yuv420", "-o", "-"], stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)


class Preview:
    def __init__(self):
        self.cv = threading.Condition()
        self.running = False
        self.last_request = 0
        self.latest = None
        self.error = None
        self.history = deque(maxlen=16)

    def selected(self, frame_id):
        with self.cv:
            return next((f for f in reversed(self.history) if f[1]["frame_id"] == frame_id), None)

    def frame(self):
        with self.cv:
            self.last_request = time.monotonic()
            if not self.running:
                self.running = True
                self.latest = self.error = None
                threading.Thread(target=self._capture, daemon=True).start()
            def ready():
                return self.error or (self.latest and time.monotonic() - self.latest[0] < 1.5)
            if not self.cv.wait_for(ready, timeout=15):
                raise RuntimeError("Timed out waiting for a fresh camera frame.")
            if self.error:
                raise RuntimeError(self.error)
            self.last_request = time.monotonic()
            return self.latest[1:]

    def _capture(self):
        proc = None
        error = None
        try:
            proc = open_camera()
            previous = None
            data = bytearray()
            last_frame = time.monotonic()
            while True:
                with self.cv:
                    if previous is not None and time.monotonic() - self.last_request > 4:
                        break
                if time.monotonic() - last_frame > (10 if previous is None else 5):
                    raise RuntimeError("Camera stopped delivering frames.")
                if not select.select([proc.stdout], [], [], .4)[0]:
                    continue
                part = os.read(proc.stdout.fileno(), FRAME_BYTES - len(data))
                if not part:
                    raise RuntimeError("Camera unavailable. Check whether another app is using it.")
                data.extend(part)
                if len(data) < FRAME_BYTES:
                    continue
                raw = bytes(data)
                data.clear()
                stamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
                first_frame = previous is None
                features, tiles, previous = measure(raw, previous)
                features["frame_id"] = stamp
                last_frame = time.monotonic()
                with self.cv:
                    if first_frame:
                        self.last_request = last_frame
                    self.latest = (last_frame, raw, features, tiles)
                    self.history.append((raw, features))
                    self.cv.notify_all()
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            error = str(exc)
        finally:
            if proc is not None:
                proc.terminate()
                try:
                    proc.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                proc.stdout.close()
            with self.cv:
                self.running = False
                self.latest = None
                self.error = error or "Camera preview paused. Try again."
                self.cv.notify_all()
