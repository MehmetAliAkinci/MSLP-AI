"""K3 adapter for K2's wheel_perception.Window. No device access or motor commands."""
import argparse
from dataclasses import asdict, dataclass
import json
import math
import time

from .optical_flow import Flow, measure

SOURCES = ("SYNTHETIC", "ARCHIVED_REAL", "REAL_SENSOR")


def finite(x):
    return type(x) in (int, float) and math.isfinite(x)


@dataclass(frozen=True)
class Evidence:
    source: str
    window: dict
    flow: Flow
    flags: tuple
    left_m_s: float | None
    right_m_s: float | None
    encoder_yaw_rad_s: float | None
    frame_ids: tuple
    straight_motion: bool = False

    def k2_window(self):
        from .wheel_perception import Window
        return Window(**self.window)


def analyze(rows, *, monitor=None):
    """Use K2's own verdict rules after checking provenance and time ordering."""
    rows = list(rows)
    if not rows or len({r.source for r in rows}) != 1:
        raise ValueError("One nonempty source required")
    times = [r.window["t_s"] for r in rows]
    if any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError("Non-increasing evidence times")
    from .wheel_perception import analyze as k2_analyze
    result = dict(k2_analyze([r.k2_window() for r in rows]), source=rows[0].source)
    if monitor is not None:
        result["k3"] = [monitor.update(row) for row in rows][-1]
    return result


class EvidenceStream:
    """One stream per session. Timestamps use the same monotonic seconds clock."""

    def __init__(self, source, *, rightward_yaw_sign=None, channels=None, track_m=None,
                 max_skew_s=.08):
        if source not in SOURCES or not finite(max_skew_s) or not 0 <= max_skew_s <= .25:
            raise ValueError("Invalid source or tolerance")
        if track_m is not None and (not finite(track_m) or track_m <= 0):
            raise ValueError("Invalid track_m")
        self.channels = dict(channels or {})
        if not set(self.channels.values()) <= {"left", "right"} or len(set(self.channels.values())) != len(self.channels):
            raise ValueError("Expected unique verified channel sides")
        self.source, self.sign, self.track, self.skew = source, rightward_yaw_sign, track_m, max_skew_s
        self.previous = None

    def from_preview(self, preview, *, gyro=None, command=None, encoder=None, clock=time.monotonic):
        """Read an already-running K2 Preview. Do not start the camera or hold its lock during LK."""
        if self.source != "REAL_SENSOR":
            raise ValueError("A live preview requires REAL_SENSOR")
        with preview.cv:
            latest = preview.latest
        if latest is None:
            self.previous = None
            return None
        t_s, raw, features, _ = latest
        if not 0 <= clock() - t_s <= .5:
            self.previous = None
            return None
        if self.previous and features["frame_id"] == self.previous[0]:
            return None
        return self.push(features["frame_id"], t_s, raw, gyro=gyro, command=command, encoder=encoder)

    def push(self, frame_id, t_s, raw, *, gyro=None, command=None, encoder=None):
        """Consume a new frame, or None when unavailable. First observation primes the pair."""
        if not finite(t_s) or not isinstance(frame_id, str) or not frame_id:
            raise ValueError("Missing frame ID or timestamp")
        if raw is not None and not isinstance(raw, (bytes, bytearray)):
            raise ValueError("Expected YUV420 bytes or None")
        for item in (gyro, command, encoder):
            if item is not None and item.get("source") != self.source:
                raise ValueError("Missing or mismatched source")
        prior = self.previous
        if prior and (prior[0] == frame_id or prior[1] >= t_s):
            raise ValueError("Repeated frame or non-increasing timestamp")
        self.previous = frame_id, t_s, bytes(raw) if raw is not None else None
        if prior is None:
            return None
        start = prior[1]
        mid = (start + t_s) / 2
        flow = measure(prior[2], raw, t_s - start, rightward_yaw_sign=self.sign)
        flags = [] if flow.quality == "good" else [flow.reason]

        def aligned(item):
            return (item is not None and finite(item.get("t_s")) and start <= item["t_s"] <= t_s
                    and abs(item["t_s"] - mid) <= self.skew)

        yaw = expected = None
        if (flow.reason != "frame_interval" and aligned(gyro) and gyro.get("body_verified") is True
                and finite(gyro.get("gyro_z_rad_s"))):
            yaw = gyro["gyro_z_rad_s"]
        else:
            flags.append("untrusted_gyro")
        if (command and finite(command.get("t_s")) and finite(command.get("until_s"))
                and command["t_s"] <= start and command["until_s"] >= t_s
                and finite(command.get("expected_yaw_rad_s"))):
            expected = command["expected_yaw_rad_s"]
        else:
            flags.append("no_reference")
        speeds = {}
        if aligned(encoder) and isinstance(encoder.get("speeds_m_s"), dict):
            for name, side in self.channels.items():
                value = encoder["speeds_m_s"].get(name)
                if finite(value):
                    speeds[side] = value
        if len(speeds) < 2:
            flags.append("incomplete_encoders")
        rate = None
        if len(speeds) == 2 and self.track:
            rate = (speeds["right"] - speeds["left"]) / self.track
        window = dict(t_s=mid, gyro_z_rad_s=yaw, expected_yaw_rad_s=expected,
                      flow_direction=flow.direction, vision_quality=flow.quality)
        return Evidence(self.source, window, flow, tuple(flags), speeds.get("left"),
                        speeds.get("right"), rate, (prior[0], frame_id),
                        expected == 0 and command.get("straight_motion") is True)


def synthetic(shift=4, *, expected=0., yaw=.25):
    """Four textured images rendered in memory, with a known horizontal displacement."""
    import numpy as np
    from .optical_flow import WIDTH, HEIGHT
    src = "SYNTHETIC"
    image = np.random.default_rng(42).integers(25, 230, (HEIGHT, WIDTH + 48), dtype=np.uint8)
    stream = EvidenceStream(src, rightward_yaw_sign=1, channels={"E1": "left", "E2": "right"}, track_m=.4)
    rows = []
    for i in range(4):
        offset = 24 - i * shift
        raw = image[:, offset:offset + WIDTH].tobytes() + bytes([128]) * (WIDTH * HEIGHT // 2)
        t = i / 4
        row = stream.push(str(i), t, raw,
            gyro=dict(source=src, t_s=t-.125, body_verified=True, gyro_z_rad_s=yaw),
            command=dict(source=src, t_s=0., until_s=1., expected_yaw_rad_s=expected, straight_motion=expected == 0),
            encoder=dict(source=src, t_s=t-.125, speeds_m_s={"E1": .15, "E2": .15 + .4*yaw}))
        if row:
            rows.append(row)
    return rows


def synthetic_sequence(direction, *, recover=False):
    """Build the shared diagnostic replay, optionally followed by restored evidence."""
    from dataclasses import replace

    shift, rate = {"left": (4, .25), "right": (-4, -.25), "conflict": (-4, .25), "still": (0, 0.)}[direction]
    rows = synthetic(shift, yaw=rate)
    if recover:
        for i, item in enumerate(synthetic(0, yaw=0.), 3):
            rows.append(replace(item, window=dict(item.window, t_s=item.window["t_s"] + .75),
                                frame_ids=(str(i), str(i+1))))
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", required=True, action="store_true")
    parser.add_argument("--direction", choices=("left", "right", "conflict", "still"), default="left")
    parser.add_argument("--recover", action="store_true", help="Append three consistent synthetic observations")
    parser.add_argument("--memory", help="Optional SQLite file for synthetic diagnostics")
    parser.add_argument("--brief", action="store_true")
    args = parser.parse_args()
    rows = synthetic_sequence(args.direction, recover=args.recover)
    from .fault_isolation import diagnose
    report = diagnose(rows, path=args.memory or ":memory:", profile="demo-v1", session=args.direction)
    out = {"source": "SYNTHETIC", "evidence": [asdict(row) for row in rows], "k3": report}
    try:
        out["k2"] = analyze(rows)
    except ModuleNotFoundError as exc:
        if exc.name != "engineering.wheel_perception":
            raise
        out["k2"] = {"status": "K2 module not installed"}
    if args.brief:
        out = dict(source=out["source"], k2=out["k2"]["status"],
                   k3=[{k: r[k] for k in ("t_s", "status", "suspected_sensor", "suspected_side",
                                          "trust", "next_check", "event", "replayed")} for r in report["trace"]
                       if r["event"] or r is report["latest"]], stored_events=len(report["events"]))
    print(json.dumps(out, indent=2, allow_nan=False))
