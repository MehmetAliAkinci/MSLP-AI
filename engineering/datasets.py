"""Turn recorded measurements into rows. Source, configuration and rejected windows stay visible."""
import json
import math
import sqlite3
import statistics
from collections import Counter
from datetime import datetime
from pathlib import Path

from .solutions import Row

QUANTITIES = {
    "gyro_bias": {"title": "Gyroscope bias", "unit": "deg/s", "field": "gyro_mean_dps", "scatter": "gyro_scatter",
                  "reference": "zero rotation while the device is assumed to rest"},
    "accel_rest": {"title": "Accelerometer rest vector", "unit": "g", "field": "accel_mean_g", "scatter": "accel_scatter",
                   "reference": "a constant gravity vector while the device is assumed to rest"},
}
ACC_STD_G, GYRO_SCATTER_DPS, MAX_RATE_DPS, MOVED_G, LONG_S = .02, 2.0, 3.0, .03, 30


def _window(raw):
    """Statistics of one recorder window, or the reason it cannot be used."""
    from rpi.pi_record import decode
    samples = decode(raw)
    if len(samples) < 40:
        return None, "too few samples"
    acc, gyro = list(zip(*(s[1] for s in samples))), list(zip(*(s[3] for s in samples)))
    if len({s[1] + s[3] for s in samples}) < 2:
        return None, "unchanged samples"
    if (max(abs(x) for a in acc for x in a) >= raw["accel_range_g"] * .999
            or max(abs(x) for a in gyro for x in a) >= raw["gyro_range_dps"] * .999):
        return None, "clipped"
    out = {"gyro_mean_dps": [statistics.fmean(a) for a in gyro], "accel_mean_g": [statistics.fmean(a) for a in acc],
           "gyro_scatter": math.sqrt(sum(statistics.pvariance(a) for a in gyro)),
           "accel_scatter": math.sqrt(sum(statistics.pvariance(a) for a in acc)),
           "temp": statistics.fmean(s[2] for s in samples), "n": len(samples)}
    norms = [math.hypot(*s[1]) for s in samples]
    if not .9 <= statistics.fmean(norms) <= 1.1 or statistics.pstdev(norms) > ACC_STD_G:
        return None, "motion (acceleration)"
    if out["gyro_scatter"] > GYRO_SCATTER_DPS or math.hypot(*out["gyro_mean_dps"]) > MAX_RATE_DPS:
        return None, "motion (rotation)"
    return out, None


class Dataset:
    def __init__(self, quantity, source, label, profile, rows, long_rows=(), rejected=None, continuous=()):
        self.quantity, self.source, self.label, self.profile = quantity, source, label, profile
        self.rows, self.long_rows, self.rejected, self.continuous = rows, long_rows, dict(rejected or {}), continuous

    def summary(self):
        from .experiments import dataset_id
        rows, temps = self.rows, [r.temp for r in self.rows if r.temp is not None]
        return {"quantity": self.quantity, "source": self.source, "label": self.label, "profile": self.profile,
                "id": dataset_id(rows), "windows": len(rows), "long_windows": len(self.long_rows), "rejected": self.rejected,
                "from": rows[0].t if rows else None, "to": rows[-1].t if rows else None,
                "hours": round((rows[-1].t - rows[0].t) / 3600, 2) if rows else 0,
                "temperature_c": [round(min(temps), 2), round(max(temps), 2)] if temps else None}


def from_recordings(folder, quantity):
    """Recorder files, or one file, with the newest configuration and pose. Rows before a move have another rest reference."""
    spec, windows, rejected, config, source = QUANTITIES[quantity], [], Counter(), None, "UNKNOWN"
    folder = Path(folder)
    for path in [folder] if folder.is_file() else sorted(folder.glob("imu-*.jsonl")):
        with path.open(encoding="ascii", errors="replace") as lines:
            for line in lines:
                try:
                    raw = json.loads(line)
                    if raw.get("kind") == "header":
                        source = raw.get("source", "UNKNOWN")
                    if raw.get("kind") != "window":
                        continue
                    stats, why = _window(raw) if raw["status"] == "RECORDED" else (None, raw["status"])
                    if not why:
                        stats["t"] = datetime.fromisoformat(raw["utc"]).timestamp() + raw["elapsed_s"]
                        key = (source, raw["accel_range_g"], raw["gyro_range_dps"], tuple(raw["config"]))
                except (ValueError, KeyError, TypeError, AttributeError):
                    stats, why = None, "damaged line"  # e.g. cut off by a power loss
                if why:
                    rejected[why] += 1
                    continue
                if config != key:
                    rejected["older configuration"] += len(windows)
                    config, windows = key, []
                stats["raw"] = raw if raw["elapsed_s"] > LONG_S else None
                windows.append(stats)
    windows.sort(key=lambda w: w["t"])
    start = max((i for i in range(1, len(windows))
                 if math.dist(windows[i]["accel_mean_g"], windows[i - 1]["accel_mean_g"]) > MOVED_G), default=0)
    rejected["before the device moved"] += start
    windows = windows[start:]

    def rows(long):
        return [Row(w["t"], tuple(w[spec["field"]]), w[spec["scatter"]], w["n"], w["temp"]) for w in windows if bool(w["raw"]) is long]
    profile = config and {"sensor": "MPU6500", "accel_range_g": config[1], "gyro_range_dps": config[2], "registers": list(config[3])}
    return Dataset(quantity, source if config else "NONE", "recorder files", profile, rows(False), rows(True),
                   {k: v for k, v in rejected.items() if v}, [w["raw"] for w in windows if w["raw"]])


def from_monitor(db, quantity):
    """Quiet windows saved by the assistant's IMU monitor (1 s each)."""
    field, rows, rejected, profile = QUANTITIES[quantity]["field"], [], Counter(), None
    for stamp, state, text in db.execute("SELECT utc,state,result FROM observations WHERE name='imu' ORDER BY id"):
        w = json.loads(text)
        if state != "QUIET_WINDOW" or field not in w:
            rejected[state if state != "QUIET_WINDOW" else "quantity not saved"] += 1
            continue
        now = {"sensor": w["sensor"], "accel_range_g": w["accel_range_g"], "gyro_range_dps": w["gyro_range_dps"], "registers": None}
        if now != profile:
            rejected["older configuration"] += len(rows)
            profile, rows = now, []
        t = datetime.fromisoformat(stamp).timestamp()
        if not rows or t > rows[-1].t:
            rows.append(Row(t, tuple(w[field]), w["gyro_scatter_dps"], w["reads"], w.get("temp_c")))
    return Dataset(quantity, "REAL_SENSOR" if rows else "NONE", "assistant monitor", profile, rows,
                   rejected={k: v for k, v in rejected.items() if v})


def best(base, quantity, used_until=lambda label: None):
    """The source that can support a new final test, then the larger one. Sources are not mixed, because
    their windows differ in length and noise."""
    found, folder, path = [], Path(base) / "recordings", Path(base) / "missions.sqlite3"
    if folder.is_dir():
        found.append(from_recordings(folder, quantity))
    if path.is_file():
        db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
        try:
            found.append(from_monitor(db, quantity))
        except sqlite3.OperationalError:
            pass  # no observations yet
        finally:
            db.close()

    def usefulness(d):
        untouched = sum(r.t > (used_until(d.label) or 0) for r in d.rows)
        return len(d.rows) >= 80 and untouched >= 20, min(untouched, 20), len(d.rows)
    return max(found, key=usefulness, default=Dataset(quantity, "NONE", "no recording", None, []))


ALLAN_SIZES = (1, 5, 25, 50, 125, 250, 500)


def allan(values, sizes=ALLAN_SIZES):
    """Overlapping Allan deviation of one evenly sampled axis, None where the record is too short."""
    total = [0.0]
    for v in values:
        total.append(total[-1] + v)
    out = []
    for m in sizes:
        terms = [((total[i + 2 * m] - 2 * total[i + m] + total[i]) / m) ** 2 for i in range(len(values) - 2 * m + 1)]
        out.append(math.sqrt(math.fsum(terms) / (2 * len(terms))) if len(terms) > 2 * m else None)
    return out


def characterize(data):
    """Noise, drift and temperature facts that decide which solutions are worth trying."""
    rows = data.rows
    if len(rows) < 10:
        return {"windows": len(rows), "enough": False}
    axes = list(zip(*(r.v for r in rows)))
    noise = math.sqrt(statistics.fmean(r.s ** 2 / r.n for r in rows))
    steps = math.sqrt(statistics.fmean(math.dist(a.v, b.v) ** 2 for a, b in zip(rows, rows[1:])) / 2)
    spread, k = math.sqrt(sum(statistics.pvariance(a) for a in axes)), max(3, len(rows) // 10)
    out = {"windows": len(rows), "enough": True, "window_noise_if_white": round(noise, 6), "window_to_window": round(steps, 6),
           "total_spread": round(spread, 6), "spread_over_noise": round(spread / noise, 2) if noise else None,
           "change_first_to_last_tenth": [round(statistics.fmean(a[-k:]) - statistics.fmean(a[:k]), 6) for a in axes]}
    if all(r.temp is not None for r in rows):
        temps = [r.temp for r in rows]
        mid, fits = statistics.fmean(temps), []
        power = math.fsum((t - mid) ** 2 for t in temps)
        for a in axes:
            centre = statistics.fmean(a)
            slope = math.fsum((t - mid) * (x - centre) for t, x in zip(temps, a)) / power if power else 0
            var = math.fsum((x - centre) ** 2 for x in a)
            fits.append({"per_c": round(slope, 6), "r2": round(slope ** 2 * power / var, 3) if var else 0})
        out["temperature"] = {"span_c": round(max(temps) - min(temps), 2), "axes": fits}
    if data.continuous and data.quantity == "gyro_bias":
        from rpi.pi_record import decode
        found, interval = [], []
        for raw in data.continuous[:12]:
            samples = decode(raw)
            interval.append((samples[-1][0] - samples[0][0]) / (len(samples) - 1))
            found.append([allan([s[3][i] for s in samples]) for i in range(3)])
        dt = statistics.fmean(interval)
        out["allan_dps"] = {f"{m * dt:.2f}": [round(math.sqrt(statistics.fmean(w[a][j] ** 2 for w in found)), 6) for a in range(3)]
                            for j, m in enumerate(ALLAN_SIZES) if all(x[j] is not None for w in found for x in w)}
        out["allan_segments"] = len(found)
    return out
