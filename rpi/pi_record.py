"""Bounded, read-only MPU6500 recorder for evidence that engineering experiments can reuse.

Raw samples go to an append-only JSONL file. No register is written. Each window takes the same
I2C lock as pi_imu and is refused while a RAPTOR reader runs. Recording pauses while an assistant
session runs its own IMU or location monitor, so there is one periodic reader from this project.

Each file starts with a session manifest in its header. The IMU temperature of the first RECORDED
window follows that window as a "start" row, because the header is written before any measurement.

  python3 -I -B rpi/pi_record.py --hours 8 --cycle pilot-1 --phase A1 --mount "x forward, z up" --imu-id board-1
  touch ~/physical_ai/recordings/STOP           (ask it to finish)
"""
import argparse
import base64
import json
import os
import secrets
import shutil
import sqlite3
import statistics
import struct
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rpi import pi_imu  # noqa: E402

FRAME = struct.Struct(">I7h")  # offset in 0.1 ms, then ax ay az temp gx gy gz as raw counts
TEMP_C = lambda raw: raw / 333.87 + 21.0  # MPU-6500 register map: 333.87 LSB/C, 21 C offset
PERIOD_S, SHORT_S, LONG_S, LONG_EVERY_S = 20, 2.5, 60, 900
MAX_MB, MIN_FREE_GB, MAX_CPU_C = 24, 5, 78
SCHEMA_VERSION, HORIZON_S, PHASES = 2, 600, ("A1", "B", "A2")
MANIFEST = ("session_id", "cycle_id", "phase", "source", "imu_id", "mount", "start_temp_c", "horizon_s", "schema_version",
            "stationarity_checked")


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def locked(path, table="/proc/locks"):
    """True if any process holds a lock on path. Reads the kernel table, so it never takes the lock itself."""
    try:
        node = os.stat(path)
        key = f"{os.major(node.st_dev):02x}:{os.minor(node.st_dev):02x}:{node.st_ino}"
        return any(key in line.split() for line in Path(table).read_text().splitlines())
    except FileNotFoundError:
        return False


def monitoring(base):
    """True while an assistant session runs its own IMU or location monitor. Other sessions may share the
    sensor, because both sides hold the same I2C lock for each window."""
    if not locked(base / "agent.lock"):
        return False
    try:
        db = sqlite3.connect(f"{(base / 'missions.sqlite3').resolve().as_uri()}?mode=ro", uri=True, timeout=1)
        try:
            return bool(db.execute("SELECT (SELECT COUNT(*) FROM missions) AND NOT (SELECT paused FROM settings WHERE id=1)").fetchone()[0])
        finally:
            db.close()
    except sqlite3.Error:
        return True  # state unknown: stay out of the way


def capture(bus, seconds, yield_to=lambda: False, clock=time.monotonic, pause=time.sleep):
    """Raw frames at about 50 Hz. Returns a partial window marked INTERRUPTED if asked to yield."""
    reg = lambda i: bus.read_byte_data(pi_imu.ADDRESS, i)
    if reg(0x75) != 0x70:
        return {"status": "UNEXPECTED_ID"}
    config = [reg(i) for i in (0x19, 0x1A, 0x1B, 0x1C, 0x1D, 0x6B, 0x6C)]
    gyro, accel = config[2], config[3]
    if config[5] & 0x70 or config[6] & 0x3F:
        return {"status": "ASLEEP_OR_LIMITED", "config": config}
    if (gyro | accel) & 0xE0 or gyro & 0x04:
        return {"status": "NONSTANDARD_CONFIG", "config": config}
    start, stamp, frames, status = clock(), utc(), [], "RECORDED"
    while clock() - start < seconds:
        if frames and len(frames) % 50 == 0 and yield_to():
            status = "INTERRUPTED"
            break
        data = bytes(bus.read_i2c_block_data(pi_imu.ADDRESS, 0x3B, 14))
        frames.append(FRAME.pack(int((clock() - start) * 10000), *struct.unpack(">7h", data)))
        pause(0.02)
    if config != [reg(i) for i in (0x19, 0x1A, 0x1B, 0x1C, 0x1D, 0x6B, 0x6C)]:
        return {"status": "CONFIG_CHANGED", "config": config}
    return {"status": status, "utc": stamp, "n": len(frames), "elapsed_s": round(clock() - start, 4),
            "config": config, "accel_range_g": 2 << ((accel >> 3) & 3), "gyro_range_dps": 250 << ((gyro >> 3) & 3),
            "raw": base64.b64encode(b"".join(frames)).decode("ascii")}


def decode(window):
    """Physical units from one recorded window: (t_s, accel_g, temp_c, gyro_dps) per sample."""
    a = window["accel_range_g"] / 32768
    g = window["gyro_range_dps"] / 250 / 131
    return [(t / 10000, (ax * a, ay * a, az * a), TEMP_C(temp), (gx * g, gy * g, gz * g))
            for t, ax, ay, az, temp, gx, gy, gz in FRAME.iter_unpack(base64.b64decode(window["raw"]))]


def mean_temp_c(window):
    """Mean IMU temperature (C) of a window's raw samples, None without samples. Never 0 for missing data."""
    temps = [TEMP_C(f[4]) for f in FRAME.iter_unpack(base64.b64decode(window.get("raw") or ""))]
    return round(statistics.fmean(temps), 2) if temps else None


def manifest(path):
    """Session manifest of one recorder file. Fields an older header lacks stay None. A header without a
    version is schema 1. Reading stops at the start row, so a long file is not read to its end."""
    out, recorded = dict.fromkeys(MANIFEST), False
    with Path(path).open(encoding="ascii", errors="replace") as lines:
        for line in lines:
            try:
                row = json.loads(line)
            except ValueError:
                continue  # e.g. cut off by a power loss
            kind = row.get("kind")
            if kind == "header":
                out.update({k: row.get(k) for k in MANIFEST}, schema_version=row.get("schema_version", 1))
                if out["schema_version"] < 2:
                    break  # no start row in this format
            elif kind == "start" or recorded:
                out["start_temp_c"] = row.get("start_temp_c") if kind == "start" else None
                break
            recorded = recorded or (kind == "window" and row.get("status") == "RECORDED" and bool(row.get("n")))
    return out


def cpu_c():
    try:
        return int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000
    except (OSError, ValueError):
        return None


def record(folder, hours, base, read=pi_imu.check, clock=time.monotonic, sleep=time.sleep, busy=None,
           cycle_id=None, phase=None, mount=None, imu_id=None, horizon_s=HORIZON_S):
    if phase not in (None, *PHASES):
        raise ValueError(f"phase must be one of {PHASES}")
    # Only the real sensor reader produces REAL_SENSOR data. Any injected reader is synthetic.
    source = "REAL_SENSOR" if read is pi_imu.check else "SYNTHETIC"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    stop_file = folder / "STOP"
    busy = busy or (lambda: monitoring(base))
    now = datetime.now(timezone.utc)
    session_id = f"{now:%Y%m%dT%H%M%SZ}-{secrets.token_hex(3)}"
    path = folder / f"imu-{now:%Y%m%dT%H%M%SZ}.jsonl"
    begin, last_long, misses, reason, started = clock(), None, 0, "TIME_LIMIT", False
    with path.open("x", encoding="ascii") as out:
        def write(row):
            out.write(json.dumps(row, separators=(",", ":")) + "\n")
            out.flush()
        write({"kind": "header", "schema_version": SCHEMA_VERSION, "session_id": session_id, "cycle_id": cycle_id, "phase": phase,
               "source": source, "sensor": "MPU6500", "bus": pi_imu.BUS, "address": hex(pi_imu.ADDRESS), "imu_id": imu_id, "mount": mount,
               "utc": utc(), "nominal_period_s": PERIOD_S, "frame": ">I7h offset_0.1ms ax ay az temp gx gy gz",
               "start_temp_c": None, "horizon_s": horizon_s,
               "stationarity": "ASSUMED, operator reported the device may stay still overnight", "stationarity_checked": False,
               "pid": os.getpid()})
        while clock() - begin < hours * 3600:
            if stop_file.exists():
                reason = "STOP_FILE"
                break
            if path.stat().st_size > MAX_MB * 1e6 or shutil.disk_usage(folder).free < MIN_FREE_GB * 1e9:
                reason = "STORAGE_LIMIT"
                break
            tick, temp = clock(), cpu_c()
            if busy():
                row = {"status": "YIELDED_TO_ASSISTANT"}
            elif temp is not None and temp >= MAX_CPU_C:
                row = {"status": "CPU_HOT"}
            else:
                long = last_long is None or tick - last_long >= LONG_EVERY_S
                row = read(lambda bus: capture(bus, LONG_S if long else SHORT_S, busy))
                if long and row["status"] == "RECORDED":
                    last_long = tick
            row.setdefault("utc", utc())
            write({"kind": "window", **row, "mono_s": round(tick - begin, 3), "cpu_c": temp,
                   "load1": round(os.getloadavg()[0], 2) if hasattr(os, "getloadavg") else None})
            if not started and row["status"] == "RECORDED" and row.get("n"):
                started = True
                write({"kind": "start", "session_id": session_id, "utc": row["utc"], "start_temp_c": mean_temp_c(row)})
            misses = 0 if row["status"] in ("RECORDED", "YIELDED_TO_ASSISTANT", "INTERRUPTED") else misses + 1
            # Back off on a sensor that does not answer instead of hammering the bus.
            sleep(max(0.5, min(600, PERIOD_S * 2 ** min(misses, 5)) - (clock() - tick)))
        write({"kind": "end", "reason": reason, "utc": utc()})
    return path


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--hours", type=float, default=8)
    p.add_argument("--cycle", help="cycle id shared by A1, B and A2, e.g. pilot-1")
    p.add_argument("--phase", choices=PHASES)
    p.add_argument("--mount", help="mounting direction, free text")
    p.add_argument("--imu-id", help="which IMU, e.g. the label on the board")
    a = p.parse_args()
    if not 0 < a.hours <= 12:
        p.error("--hours must be above 0 and at most 12")
    home = Path.home() / "physical_ai"
    if home.is_symlink() or not home.is_dir():
        sys.exit("Expected the project folder ~/physical_ai")
    os.umask(0o077)
    os.nice(15)
    import fcntl
    (home / "recordings").mkdir(mode=0o700, exist_ok=True)
    guard = open(home / "recordings/recorder.lock", "a")
    try:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("A recorder is already running")
    print(record(home / "recordings", a.hours, home, cycle_id=a.cycle, phase=a.phase, mount=a.mount, imu_id=a.imu_id), flush=True)
