"""Offline differential-drive replay. All inputs are aligned to the body frame and SI units."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path


def finite(x):
    return type(x) in (int, float) and abs(x) < 1e12


def vector(x, n):
    return isinstance(x, (tuple, list)) and len(x) == n and all(map(finite, x))


class Pose:
    """Planar EKF with midpoint odometry and a joint 2D position gate."""

    def __init__(self, initial):
        self.state = list(initial)
        self.p = [[.01 if i == j else 0. for j in range(3)] for i in range(3)]

    def predict(self, dt, speed, rate, degraded, quality=1.):
        x, y, theta = self.state
        angle = theta + .5 * rate * dt
        dx, dy = speed * dt * math.cos(angle), speed * dt * math.sin(angle)
        self.state = [x + dx, y + dy, math.remainder(theta + rate * dt, math.tau)]
        f = ((1., 0., -dy), (0., 1., dx), (0., 0., 1.))
        fp = [[sum(f[i][k] * self.p[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
        self.p = [[sum(fp[i][k] * f[j][k] for k in range(3)) for j in range(3)] for i in range(3)]
        for i, variance in enumerate((.0025, .0025, .01)):
            self.p[i][i] += variance * dt * (4 if degraded else 1) / max(.25, quality)

    def correct_range(self, anchor, distance):
        """One slant range, known tag height, planar position at the tag."""
        dx, dy = self.state[0] - anchor[0], self.state[1] - anchor[1]
        expected = math.hypot(dx, dy, anchor[2])
        if math.hypot(dx, dy) < 1e-6:
            return "unobservable"
        if not finite(distance) or distance < abs(anchor[2]) or distance <= 0:
            return "invalid"
        ph = [(r[0]*dx + r[1]*dy) / expected for r in self.p]
        variance = .01 + (dx * ph[0] + dy * ph[1]) / expected
        innovation = distance - expected
        if innovation**2 > 6.635 * variance:
            return "outlier"
        self.state = [v + c * innovation / variance for v, c in zip(self.state, ph)]
        self.state[2] = math.remainder(self.state[2], math.tau)
        self.p = [[v - ph[i] * ph[j] / variance for j, v in enumerate(row)]
                  for i, row in enumerate(self.p)]
        return "accepted"

    def correct(self, xy):
        p = self.p
        a, b, d = p[0][0] + .01, p[0][1], p[1][1] + .01
        det = a * d - b * b
        x, y = xy[0] - self.state[0], xy[1] - self.state[1]
        nis = (d*x*x - 2*b*x*y + a*y*y) / det
        if nis > 9.21:
            return False
        for i, row in enumerate(p):
            kx, ky = (d * row[0] - b * row[1]) / det, (a * row[1] - b * row[0]) / det
            self.state[i] += kx*x + ky*y
        # Two scalar updates are equivalent after the joint gate for independent x/y noise.
        for axis in (0, 1):
            p = [[p[i][j] - p[i][axis] * p[axis][j] / (p[axis][axis] + .01)
                  for j in range(3)] for i in range(3)]
        self.p = p
        self.state[2] = math.remainder(self.state[2], math.tau)
        return True


def resolve(row, track):
    """Select available kinematics. Disagreement alone never identifies a failed wheel."""
    values, flags = {}, {}
    for name in ("left_m_s", "right_m_s", "gyro_rad_s", "vision_rad_s"):
        value = row.get(name)
        limit = 5 if name.endswith("_m_s") else 12
        if value is None:
            flags[name] = "missing"
        elif not finite(value) or abs(value) > limit:
            flags[name] = "invalid"
        else:
            values[name] = value
    left, right, gyro, vision = (values.get(k) for k in
                                 ("left_m_s", "right_m_s", "gyro_rad_s", "vision_rad_s"))
    both = left is not None and right is not None
    wheel_rate = (right - left) / track if both else None
    if gyro is not None and vision is not None and abs(gyro - vision) > .4:
        if both and abs(gyro - wheel_rate) <= .4 < abs(vision - wheel_rate):
            flags["vision_rad_s"] = "disagreement"
            vision = None
        elif both and abs(vision - wheel_rate) <= .4 < abs(gyro - wheel_rate):
            flags["gyro_rad_s"] = "disagreement"
            gyro = None
        else:
            return None, "yaw_conflict", flags
    if gyro is not None:
        rate, mode = gyro, "gyro"
    elif vision is not None:
        rate, mode = vision, "vision"
    elif both:
        rate, mode = wheel_rate, "wheel_yaw"
    else:
        return None, "no_yaw", flags
    if both:
        if abs(rate - wheel_rate) > .4:
            return None, "wheel_yaw_conflict", flags
        speed = .5 * (left + right)
    elif left is not None:
        speed, mode = left + rate * track / 2, mode + "+left"
    elif right is not None:
        speed, mode = right - rate * track / 2, mode + "+right"
    else:
        return None, "no_speed", flags
    return (speed, rate), mode, flags


def replay(record):
    if not isinstance(record, dict) or record.get("source") not in ("SYNTHETIC", "ARCHIVED_REAL"):
        raise ValueError("Expected an explicit recording source")
    track, start, previous = record.get("track_m"), record.get("initial_pose"), record.get("start_s")
    if not finite(track) or not .05 <= track <= 3 or not vector(start, 3) or not finite(previous):
        raise ValueError("Invalid track_m, initial_pose or start_s")
    anchor = record.get("anchor_xy_dz_m")
    if anchor is not None and not vector(anchor, 3):
        raise ValueError("Expected anchor x, y and height relative to tag in metres")
    rows = record.get("samples")
    if not isinstance(rows, list) or not rows:
        raise ValueError("Expected nonempty samples")
    pose, trace, streak = Pose(start), [], 0
    health = {k: Counter() for k in ("left_m_s", "right_m_s", "gyro_rad_s", "vision_rad_s", "uwb_xy_m")}
    if anchor is not None or any(isinstance(r, dict) and "range_m" in r for r in rows):
        health["range_m"] = Counter()
    quality = dict.fromkeys(health, 1.)
    for row in rows:
        if not isinstance(row, dict) or row.get("source", record["source"]) != record["source"]:
            raise ValueError("Invalid row or mixed sources")
        t = row.get("t_s")
        if not finite(t) or t <= previous:
            raise ValueError("Expected strictly increasing times")
        dt, previous = t - previous, t
        motion, mode, flags = resolve(row, track)
        if dt > 1:
            motion, mode = None, "time_gap"
        xy = row.get("uwb_xy_m")
        if not vector(xy, 2):
            flags["uwb_xy_m"] = "missing" if xy is None else "invalid"
            xy = None
        if motion is None:
            pose = None  # a lost segment cannot be filled with fictitious zero motion
        if pose:
            inputs = (["right_m_s"] if "+right" in mode else ["left_m_s"] if "+left" in mode
                      else ["left_m_s", "right_m_s"])
            if mode != "wheel_yaw":
                inputs.append("vision_rad_s" if mode.startswith("vision") else "gyro_rad_s")
            pose.predict(dt, *motion, degraded=mode != "gyro", quality=min(quality[k] for k in inputs))
            if xy is not None and not pose.correct(xy):
                flags["uwb_xy_m"] = "outlier"
        if pose is None and motion is not None:
            mode = "needs_initial_pose"
        if "range_m" in health:
            distance = row.get("range_m")
            if distance is None:
                flags["range_m"] = "missing"
            elif not finite(distance) or distance <= 0:
                flags["range_m"] = "invalid"
            elif not pose or anchor is None or xy is not None:
                flags["range_m"] = "monitor_only"
            else:
                status = pose.correct_range(anchor, distance)
                if status != "accepted":
                    flags["range_m"] = status
        suspicion = None
        if (motion and row.get("straight_command") is True and mode == "gyro"
                and "vision_rad_s" not in flags and abs(motion[1]) > .4
                and abs(row["vision_rad_s"]) > .4
                and abs(abs(row["left_m_s"]) - abs(row["right_m_s"])) > .1):
            suspicion = "left" if abs(row["left_m_s"]) < abs(row["right_m_s"]) else "right"
        streak = (streak + 1 if trace and trace[-1]["suspect"] == suspicion else 1) if suspicion else 0
        for name, counts in health.items():
            counts[flags.get(name, "available")] += 1
            quality[name] = .8 * quality[name] + .2 * (name not in flags)
        trace.append(dict(t_s=t, mode=mode, flags=flags, quality=quality.copy(), suspect=suspicion,
                          range_m=row.get("range_m") if finite(row.get("range_m")) else None,
                          alert=streak >= 3, pose=pose.state[:] if pose else None,
                          variance=[pose.p[i][i] for i in range(3)] if pose else None,
                          position_only=xy if not pose else None))
    return {"source": record["source"], "health": {k: {"counts": dict(c),
            "usable_fraction": c["available"] / len(rows)} for k, c in health.items()}, "trace": trace}


def advance(pose, left, right, track, dt):
    """Exact constant-wheel-speed arc for the simulator, independent of the EKF."""
    x, y, heading = pose
    angle = (right - left) * dt / track
    length = (left + right) * dt / 2
    chord = length if not angle else length * math.sin(angle / 2) / (angle / 2)
    return [x + chord * math.cos(heading + angle / 2),
            y + chord * math.sin(heading + angle / 2), heading + angle]


def demo(side="left"):
    samples = []
    truth = [0., 0., 0.]
    for i in range(1, 11):
        fault = 5 <= i <= 7 and side in ("left", "right")
        left = 0. if fault and side == "left" else .2
        right = 0. if fault and side == "right" else .2
        truth = advance(truth, left, right, .4, .5)
        rate = (right - left) / .4
        row = dict(t_s=i / 2, left_m_s=left, right_m_s=right, gyro_rad_s=rate,
                   vision_rad_s=rate * .98, uwb_xy_m=None if fault else truth[:2], straight_command=True)
        if i == 2:
            row["gyro_rad_s"] = None
        if i == 3:
            row["left_m_s"] = None
        if i == 4:
            row["uwb_xy_m"] = [30., 20.]
        samples.append(row)
    return dict(source="SYNTHETIC", track_m=.4, initial_pose=[0., 0., 0.], start_s=0., samples=samples)


def summary(result):
    rows = result["trace"]
    return {"source": result["source"], "health": result["health"],
            "modes": dict(Counter(r["mode"] for r in rows)),
            "alerts": [(r["t_s"], r["suspect"]) for r in rows if r["alert"]],
            "last_pose": rows[-1]["pose"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--demo", action="store_true")
    group.add_argument("--input", type=Path)
    parser.add_argument("--trace", action="store_true")
    args = parser.parse_args()
    try:
        result = replay(demo() if args.demo else json.loads(args.input.read_text(encoding="utf8")))
        print(json.dumps(result if args.trace else summary(result), indent=2, allow_nan=False))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
