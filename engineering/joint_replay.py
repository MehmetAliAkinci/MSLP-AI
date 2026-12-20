"""Join K3's simulated evidence to K2's wheel verdict and dashboard."""
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path
import sys

from . import fault_isolation, motion_learning, sensor_evidence

CASES = {
    "k3_motion": "K2 + K3 · Diagnose yaw and compare recovery paths",
    "k3_conflict": "K2 + K3 · Isolate a conflicting sensor",
    "k3_recovery": "K2 + K3 · Sensor agreement returns",
}
SOURCE = "synthetic K2 + K3 replay"


@lru_cache(maxsize=1)
def vision_available():
    # Reuse the Pi's K2 detector runtime or the existing OCR dependencies.
    base = Path.home() / "physical_ai"
    for path in (base / "k2-wheel-advisor" / "vision", base / "ocr" / "py"):
        if path.is_dir() and str(path) not in sys.path:
            sys.path.append(str(path))
    try:
        import cv2
        import numpy  # noqa: F401
    except (ImportError, OSError):
        return False
    return hasattr(cv2, "calcOpticalFlowPyrLK")


def replay(case, path):
    direction = "left" if case == "k3_motion" else "conflict"
    rows = sensor_evidence.synthetic_sequence(direction, recover=case == "k3_recovery")
    isolation = fault_isolation.diagnose(rows)
    evidence = sensor_evidence.analyze(rows)
    evidence["k3"] = {
        "latest": isolation["latest"],
        "trace": isolation["trace"],
        "flow": [asdict(row.flow) for row in rows],
    }
    report = {"fault": evidence["k3"]}
    if case == "k3_motion":
        result = motion_learning.experiment(path)
        report["motion"] = motion_learning.compact(result)
    return evidence, report
