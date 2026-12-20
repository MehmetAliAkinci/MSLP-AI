"""Gyro bias calibration at rest, mount checks and body-frame yaw rates for K2. Reads samples, never the sensor.

Samples use the layout of rpi.pi_record.decode, in the sensor frame:
    (t_s, (ax, ay, az) in g, temp_c or None, (gx, gy, gz) in deg/s)
t_s must come from one clock and increase. A profile holds the hardware identity, the gyro bias in the
sensor frame and the mount checks. body_rates() gives K2 a gyro_z_rad_s value only when the profile is
VALID, its yaw axis was verified with a left and a right turn, and the hardware matches. Otherwise the
value is None with a reason. K2's wheel_perception reads None as "no trusted body-frame gyro sample".

Rest is judged from the IMU alone, with the thresholds of engineering.datasets. A slow constant rotation
would look like bias. Synthetic input is labelled SYNTHETIC and is never physical evidence.
"""
from collections import Counter
import copy
import hashlib
import json
import math
import statistics

from engineering.datasets import ACC_STD_G, GYRO_SCATTER_DPS, MAX_RATE_DPS
from engineering.mount_transform import AXES, BODY_FRAME, dps_to_rad_s, mount as as_mount

SCHEMA_VERSION = 1
SOURCES = ("REAL_SENSOR", "SYNTHETIC")
HARDWARE_KEYS = ("imu_id", "sensor", "gyro_range_dps", "accel_range_g")
MIN_SAMPLES = 40            # one recorder window, as engineering.datasets
ACC_NORM_G = (.9, 1.1)      # acceleration norm at rest, as engineering.datasets
CLIP = .999                 # fraction of the range treated as clipped, as engineering.datasets
MAX_SAMPLE_GAP_S = .1       # five nominal 50 Hz recorder periods. Provisional.
MAX_TILT_DEG = 10.0         # rpi.pi_imu.classify calls a larger angle TILTED_STILL
MIN_TURN_RAD_S = .12        # K2 TURN_RATE in engineering/wheel_perception.py on feat/k2-wheel-advisor
MIN_TURN_SAMPLES = 10       # 0.2 s at 50 Hz
MIN_YAW_SHARE = .8          # share of a turn's rotation that must lie on body z


def _number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _finite(vector):
    return len(vector) == 3 and all(_number(x) for x in vector)


def _clipped(vector, limit):
    return _number(limit) and _finite(vector) and any(abs(x) >= limit * CLIP for x in vector)


def time_problems(times, max_gap_s=MAX_SAMPLE_GAP_S):
    """Reasons the timestamps cannot be trusted, and the longest step between increasing ones."""
    invalid = back = gaps = 0
    prev, longest = None, 0.0
    for t in times:
        if not _number(t):
            invalid += 1
        elif prev is not None and t <= prev:
            back += 1
        else:
            if prev is not None:
                longest = max(longest, t - prev)
                gaps += t - prev > max_gap_s
            prev = t
    problems = [f"{invalid} timestamps are not finite numbers"] * bool(invalid)
    problems += [f"{back} timestamps do not increase"] * bool(back)
    problems += [f"{gaps} gaps longer than {max_gap_s} s, longest {longest:.3f} s"] * bool(gaps)
    return problems, round(longest, 6)


def hardware_mismatch(expected, actual):
    """Identity fields that differ. Registers are compared only when both sides give them."""
    same = lambda v: list(v) if isinstance(v, (list, tuple)) else v
    keys = HARDWARE_KEYS + (("registers",) if expected.get("registers") is not None
                            and actual.get("registers") is not None else ())
    return [k for k in keys if same(expected.get(k)) != same(actual.get(k))]


def calibrate(samples, hardware, source, mount=None, utc=None, max_gap_s=MAX_SAMPLE_GAP_S):
    """Calibration profile from samples taken at rest. The bias stays None unless every check passes.
    An invalid mount raises MountError. A valid one is only compared with gravity here."""
    if source not in SOURCES:
        raise ValueError(f"source must be one of {SOURCES}")
    m = as_mount(mount) if mount is not None else None
    hardware, samples = dict(hardware), list(samples)
    problems = [f"hardware {k} missing" for k in HARDWARE_KEYS if hardware.get(k) in (None, "")]
    timing, longest = time_problems([s[0] for s in samples], max_gap_s)
    problems += timing
    usable = [s for s in samples if _finite(s[1]) and _finite(s[3])]
    if len(usable) < len(samples):
        problems.append(f"{len(samples) - len(usable)} samples have non-finite values")
    clipped = sum(_clipped(s[3], hardware.get("gyro_range_dps")) or _clipped(s[1], hardware.get("accel_range_g"))
                  for s in usable)
    if clipped:
        problems.append(f"{clipped} samples are clipped")
    times = [s[0] for s in usable if _number(s[0])]
    quality = {"samples": len(usable), "duration_s": round(max(times) - min(times), 6) if times else None,
               "max_gap_s": longest, "rest_evidence": "imu_only"}
    gyro = accel_mean = None
    if len(usable) < MIN_SAMPLES:
        problems.append(f"{len(usable)} usable samples, at least {MIN_SAMPLES} needed")
    elif len({tuple(s[1]) + tuple(s[3]) for s in usable}) < 2:
        problems.append("unchanged samples: the sensor output is frozen")
    else:
        gyro = list(zip(*(s[3] for s in usable)))
        accel_mean = [statistics.fmean(a) for a in zip(*(s[1] for s in usable))]
        norms = [math.hypot(*s[1]) for s in usable]
        temps = [s[2] for s in usable if _number(s[2])]
        quality.update(
            accel_norm_mean_g=round(statistics.fmean(norms), 6), accel_norm_std_g=round(statistics.pstdev(norms), 6),
            gyro_mean_dps=[round(statistics.fmean(a), 6) for a in gyro],
            gyro_noise_dps=[round(statistics.pstdev(a), 6) for a in gyro],
            gyro_scatter_dps=round(math.sqrt(math.fsum(statistics.pvariance(a) for a in gyro)), 6),
            temp_c=round(statistics.fmean(temps), 3) if temps else None)
        lo, hi = ACC_NORM_G
        if not lo <= quality["accel_norm_mean_g"] <= hi:
            problems.append(f"acceleration norm {quality['accel_norm_mean_g']:.3f} g, rest needs {lo} to {hi} g")
        if quality["accel_norm_std_g"] > ACC_STD_G:
            problems.append(f"motion (acceleration): norm std {quality['accel_norm_std_g']:.4f} g above {ACC_STD_G}")
        if quality["gyro_scatter_dps"] > GYRO_SCATTER_DPS:
            problems.append(f"motion (rotation): gyro scatter {quality['gyro_scatter_dps']:.3f} deg/s above {GYRO_SCATTER_DPS}")
        rate = math.hypot(*quality["gyro_mean_dps"])
        if rate > MAX_RATE_DPS:
            problems.append(f"rotation or bias of {rate:.3f} deg/s above {MAX_RATE_DPS}")
    valid = not problems
    bias = [round(statistics.median(a), 6) for a in gyro] if valid else None
    tilt = None
    if m and valid:
        up = m.to_body(accel_mean)
        tilt = round(math.degrees(math.acos(max(-1.0, min(1.0, up[2] / math.hypot(*up))))), 3)
    profile = {
        "schema_version": SCHEMA_VERSION, "source": source, "physical_evidence": source == "REAL_SENSOR" and valid,
        "hardware": hardware, "utc": utc, "status": "VALID" if valid else "REJECTED", "problems": problems,
        "gyro_bias_dps": bias, "gyro_bias_rad_s": [round(math.radians(b), 9) for b in bias] if bias else None,
        "quality": quality, "mount": str(m) if m else None, "body_frame": BODY_FRAME, "tilt_deg": tilt,
        "axes": {"z_up": "unchecked" if tilt is None else "consistent" if tilt <= MAX_TILT_DEG else "contradicted",
                 "yaw_sign": "unchecked", "x_forward": "unverified"},
        "turn_checks": None, "mount_problems": [], "yaw_verified": False}
    if tilt is not None and tilt > MAX_TILT_DEG:
        profile["mount_problems"].append(f"declared body z is {tilt:.1f} deg from measured up, at most {MAX_TILT_DEG} allowed")
    identity = {k: profile[k] for k in ("schema_version", "source", "hardware", "utc", "gyro_bias_dps", "quality", "mount")}
    profile["profile_id"] = "imu-cal-" + hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:12]
    return profile


def turn_check(profile, samples, direction, max_gap_s=MAX_SAMPLE_GAP_S):
    """Sign of one operator-labelled turn after bias removal and the declared mount. Left is positive body z."""
    want = {"left": 1, "right": -1}[direction]
    samples = list(samples)
    out = {"direction": direction, "expected_sign": want, "samples": len(samples), "moving_samples": None,
           "dominant_body_axis": None, "yaw_share": None, "mean_z_rad_s": None, "integrated_z_deg": None}
    problems, _ = time_problems([s[0] for s in samples], max_gap_s)
    bad = sum(not _finite(s[3]) for s in samples)
    clipped = sum(_clipped(s[3], profile["hardware"].get("gyro_range_dps")) for s in samples)
    problems += [f"{bad} samples have non-finite gyro values"] * bool(bad)
    problems += [f"{clipped} samples are clipped: turn more slowly"] * bool(clipped)
    if problems:
        return {**out, "result": "INVALID_DATA", "problems": problems}
    m, bias = as_mount(profile["mount"]), profile["gyro_bias_dps"]
    rates = [(s[0], dps_to_rad_s(m.to_body([g - b for g, b in zip(s[3], bias)]))) for s in samples]
    turned = math.fsum((t1 - t0) * (w0[2] + w1[2]) / 2 for (t0, w0), (t1, w1) in zip(rates, rates[1:]))
    moving = [w for _, w in rates if math.hypot(*w) >= MIN_TURN_RAD_S]
    out.update(moving_samples=len(moving), integrated_z_deg=round(math.degrees(turned), 3))
    if len(moving) < MIN_TURN_SAMPLES:
        return {**out, "result": "NO_TURN",
                "problems": [f"{len(moving)} samples at or above {MIN_TURN_RAD_S} rad/s, at least {MIN_TURN_SAMPLES} needed"]}
    share = [math.fsum(abs(w[i]) for w in moving) for i in range(3)]
    dominant = AXES[share.index(max(share))]
    mean_z = statistics.fmean(w[2] for w in moving)
    out.update(dominant_body_axis=dominant, yaw_share=round(share[2] / math.fsum(share), 4), mean_z_rad_s=round(mean_z, 6))
    if out["yaw_share"] < MIN_YAW_SHARE:
        return {**out, "result": "WRONG_AXIS",
                "problems": [f"rotation lies mostly on body {dominant}, body z share {out['yaw_share']} below {MIN_YAW_SHARE}"]}
    ok = math.copysign(1, mean_z) == want
    return {**out, "result": "OK" if ok else "SIGN_INVERTED",
            "problems": [] if ok else [f"{direction} turn gave {'negative' if want > 0 else 'positive'} body z"]}


def verify_turns(profile, left, right, max_gap_s=MAX_SAMPLE_GAP_S):
    """A copy of the profile with both turn checks. yaw_verified needs a VALID profile, body z consistent with
    gravity, the left turn positive and the right turn negative on body z. Body x stays unverified."""
    out = copy.deepcopy(profile)
    if profile["status"] != "VALID" or profile["mount"] is None:
        out["mount_problems"].append("turns not checked: the profile needs status VALID and a declared mount")
        return out
    checks = {d: turn_check(profile, s, d, max_gap_s) for d, s in (("left", left), ("right", right))}
    results = {c["result"] for c in checks.values()}
    out["turn_checks"] = checks
    out["axes"]["yaw_sign"] = "verified" if results == {"OK"} else "failed"
    if results == {"SIGN_INVERTED"}:
        out["mount_problems"].append("both turns have the opposite sign: body z points down, or the turn labels are swapped")
    out["mount_problems"] += [f"{d} turn {c['result']}: {'; '.join(c['problems'])}" for d, c in checks.items() if c["result"] != "OK"]
    out["yaw_verified"] = out["axes"]["yaw_sign"] == "verified" and out["axes"]["z_up"] == "consistent"
    return out


def body_rates(profile, samples, hardware):
    """Bias-corrected body z rates in rad/s for K2. gyro_z_rad_s is None, with a reason, unless it can be trusted."""
    mismatch = hardware_mismatch(profile["hardware"], hardware)
    blocked = ("PROFILE_REJECTED" if profile["status"] != "VALID" else "MOUNT_UNVERIFIED" if not profile["yaw_verified"]
               else "PROFILE_HARDWARE_MISMATCH" if mismatch else None)
    m = None if blocked else as_mount(profile["mount"])
    rows, prev = [], None
    for s in samples:
        t = s[0] if _number(s[0]) else None
        reason = blocked or ("TIME_INVALID" if t is None else "TIME_NOT_INCREASING" if prev is not None and t <= prev
                             else "VALUE_INVALID" if not _finite(s[3])
                             else "CLIPPED" if _clipped(s[3], hardware.get("gyro_range_dps")) else None)
        if t is not None and (prev is None or t > prev):
            prev = t
        z = None if reason else round(math.radians(m.to_body([g - b for g, b in zip(s[3], profile["gyro_bias_dps"])])[2]), 9)
        rows.append({"t_s": t, "gyro_z_rad_s": z, "valid": reason is None, "reason": reason})
    return {"profile_id": profile["profile_id"], "source": profile["source"], "body_frame": BODY_FRAME, "unit": "rad/s",
            "hardware_mismatch": mismatch, "invalid": dict(Counter(r["reason"] for r in rows if r["reason"])), "rows": rows}
