"""Warm-up curve and recording sufficiency of recorder sessions, read from their files, never from the sensor.

The sufficiency check only counts the windows and targets that split() would give each part. It scores no
solution, so the withheld final windows stay untouched. A session counts as physical evidence only if its
source is REAL_SENSOR. Synthetic sessions are reported but never counted as a physical result.

  python3 -B -m engineering.warmup recordings/imu-20261220T101500Z.jsonl --csv warmup.csv   (from ~/physical_ai)
"""
import argparse
import csv
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from engineering import datasets, experiments as ex  # noqa: E402

COLUMNS = ("utc", "t_s", "status", "imu_temp_c", "cpu_c", "gap_s")


def curve(path):
    """One row per window and the number of unreadable lines. t_s counts from the session start, by the
    recorder's monotonic clock where the file has it, otherwise by UTC. A value not measured stays None, never 0."""
    from rpi.pi_record import mean_temp_c
    rows, damaged, begin = [], 0, None
    with Path(path).open(encoding="ascii", errors="replace") as lines:
        for line in lines:
            try:
                raw = json.loads(line)
                if raw.get("kind") == "header" and raw.get("utc"):
                    begin = datetime.fromisoformat(raw["utc"]).timestamp()
                if raw.get("kind") != "window":
                    continue
                stamp = datetime.fromisoformat(raw["utc"]).timestamp()
                begin = stamp if begin is None else begin
                t = raw["mono_s"] if "mono_s" in raw else round(stamp - begin, 3)
                row = {"utc": raw["utc"], "t_s": t, "status": raw["status"], "imu_temp_c": mean_temp_c(raw),
                       "cpu_c": raw.get("cpu_c"), "gap_s": round(t - rows[-1]["t_s"], 3) if rows else None}
            except (ValueError, KeyError, TypeError, AttributeError):
                damaged += 1  # e.g. cut off by a power loss or still being written
                continue
            rows.append(row)
    return rows, damaged


def summary(rows, damaged=0):
    """Window rate, rejected windows by status (status other than RECORDED) and first and last IMU temperature."""
    temps = [r["imu_temp_c"] for r in rows if r["imu_temp_c"] is not None]
    span = rows[-1]["t_s"] - rows[0]["t_s"] if rows else 0
    rejected = Counter(r["status"] for r in rows if r["status"] != "RECORDED")
    if damaged:
        rejected["DAMAGED_LINE"] = damaged
    return {"windows": len(rows), "recorded": sum(r["status"] == "RECORDED" for r in rows), "rejected": dict(rejected),
            "duration_s": round(span, 1), "windows_per_min": round((len(rows) - 1) / span * 60, 2) if span > 0 else None,
            "first_imu_temp_c": temps[0] if temps else None, "last_imu_temp_c": temps[-1] if temps else None}


def sufficiency(path, horizon_s):
    """Whether the session's usable windows meet split(rows, horizon_s), with the counts behind it. Only counts:
    no estimate or error is computed for any target, so the final part stays locked."""
    data = datasets.from_recordings(path, "gyro_bias")
    rows = data.rows
    try:
        ex.split(rows, horizon_s)
        reason = None
    except ex.Insufficient as exc:
        reason = str(exc)
    cut, parts = ex.partition(rows, horizon_s)
    return {"sufficient": reason is None, "reason": reason, "source": data.source,
            "physical_evidence": reason is None and data.source == "REAL_SENSOR", "horizon_s": horizon_s,
            "usable_windows": len(rows), "untouched_final_windows": len(rows) - cut,
            "targets": {k: len(v) for k, v in parts.items()},
            "needs": {"usable_windows": ex.MIN_TOTAL, "history_windows_per_target": ex.MIN_HISTORY,
                      "untouched_final_windows": ex.MIN_FINAL,
                      "targets": {"development": ex.MIN_FINAL, "selection": ex.MIN_FINAL // 2, "final": ex.MIN_FINAL}},
            "not_usable": data.rejected}


def report(path, horizon_s=None):
    from rpi.pi_record import HORIZON_S, manifest
    m = manifest(path)
    return {"file": Path(path).name, "manifest": m, "warmup": summary(*curve(path)),
            "sufficiency": sufficiency(path, horizon_s or m["horizon_s"] or HORIZON_S)}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("path", type=Path, help="one recorder file, or a folder of imu-*.jsonl files checked one by one")
    p.add_argument("--csv", type=Path, help="also write the warm-up curve of every session to this CSV file")
    p.add_argument("--horizon-s", type=float, help="prediction gap in seconds, default the manifest's horizon_s, else 600")
    a = p.parse_args(argv)
    files = [a.path] if a.path.is_file() else sorted(a.path.glob("imu-*.jsonl"))
    if not files:
        p.error(f"no recorder file at {a.path}")
    print(json.dumps([report(f, a.horizon_s) for f in files], indent=1))
    if a.csv:
        with a.csv.open("w", newline="", encoding="ascii") as out:
            w = csv.DictWriter(out, ("file",) + COLUMNS)  # None becomes an empty cell
            w.writeheader()
            for f in files:
                w.writerows({"file": f.name, **row} for row in curve(f)[0])


if __name__ == "__main__":
    main()
