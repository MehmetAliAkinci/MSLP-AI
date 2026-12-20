"""Optional OpenCV HOG pedestrian scan using one in-memory luma frame."""
import json
from pathlib import Path
import subprocess
import sys

WIDTH, HEIGHT = 320, 240


def scan(raw, frame_id):
    result = {"source": "live camera scan", "frame_id": frame_id, "boxes": []}
    try:
        proc = subprocess.run(
            [sys.executable, "-I", "-B", str(Path(__file__).resolve())],
            input=raw[:WIDTH * HEIGHT], capture_output=True, timeout=8, check=True)
        return {**result, "status": "ok", "boxes": json.loads(proc.stdout)}
    except (OSError, subprocess.SubprocessError, ValueError):
        return {**result, "status": "detector_unavailable"}


def detect(raw):
    base = Path.home() / "physical_ai"
    sys.path.extend([str(base / "k2-wheel-advisor" / "vision"), str(base / "ocr" / "py")])
    import cv2 as cv
    import numpy as np
    cv.setNumThreads(1)
    gray = np.frombuffer(raw, dtype=np.uint8).reshape(HEIGHT, WIDTH)
    hog = cv.HOGDescriptor()
    hog.setSVMDetector(cv.HOGDescriptor_getDefaultPeopleDetector())
    rects, weights = hog.detectMultiScale(gray, hitThreshold=0.25, winStride=(8, 8),
                                         padding=(8, 8), scale=1.05)
    boxes = []
    for (x, y, w, h), weight in sorted(zip(rects, weights), key=lambda match: -float(match[1]))[:5]:
        x, y, w, h = map(int, (x, y, w, h))
        column = min(2, int(3 * (x + w / 2) / WIDTH))
        boxes.append({"box": [x, y, w, h], "position": ("left", "center", "right")[column],
                      "score": round(float(weight), 2)})
    return boxes


if __name__ == "__main__":
    print(json.dumps(detect(sys.stdin.buffer.read(WIDTH * HEIGHT))))
