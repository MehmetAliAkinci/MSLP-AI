"""Short, read-only MPU6500 check using the Pi's existing python3-smbus."""
import json
import math
import os
from pathlib import Path
import statistics
import struct
import sys
import time

BUS = 1
ADDRESS = 0x68
LOCK = f"/tmp/raptor-i2c-{BUS}-{ADDRESS:#04x}.lock"


def imu_a_accel_g(raw_g):
    """RAPTOR IMU-A validated_default v1.0.0, native sensor axes, ±2 g."""
    bias = (0.416504, 0.080752, 0.277667)
    scale = (1.00174802, 1.00182631, 1.02279698)
    return [(x-b/9.80665)/s for x,b,s in zip(raw_g,bias,scale,strict=True)]


def calibrated_sample(bus, count=50):
    raw = sample(bus,count)
    if raw["status"]!="SAMPLES_RECEIVED":
        return raw
    if raw["accel_range_g"]!=2 or raw["gyro_range_dps"]!=250:
        return {"status":"PROFILE_RANGE_MISMATCH"}
    corrected = imu_a_accel_g(raw["accel_mean_g"])
    return dict(raw,profile="IMU-A validated_default (accelerometer mean only)",
                corrected_accel_mean_g=corrected,corrected_mean_vector_norm_g=math.hypot(*corrected))

def sample(bus, count=50, pause=time.sleep):
    def reg(index):
        return bus.read_byte_data(ADDRESS, index)

    identity = reg(0x75)
    info = dict(bus=BUS, address=hex(ADDRESS), who_am_i=hex(identity))
    if identity != 0x70:
        return dict(info, status="UNEXPECTED_ID")
    info["sensor"] = "MPU6500"
    power = reg(0x6B)
    if power & 0x40:
        return dict(info, status="ASLEEP")
    disabled = reg(0x6C) & 0x3F
    if disabled or power & 0x30:
        return dict(info, status="LIMITED_MODE", power=hex(power), disabled=hex(disabled))
    gyro, accel = reg(0x1B), reg(0x1C)
    if (gyro | accel) & 0xE0 or gyro & 0x04:
        return dict(info, status="NONSTANDARD_CONFIG", gyro=hex(gyro), accel=hex(accel))
    ai, gi = (accel >> 3) & 3, (gyro >> 3) & 3
    a_scale = (16384,8192,4096,2048)[ai]
    g_scale = (131,65.5,32.8,16.4)[gi]
    frames = []
    start = time.monotonic()
    for i in range(count):
        if i:
            pause(0.02)
        data = bytes(bus.read_i2c_block_data(ADDRESS,0x3B,14))
        if len(data) != 14:
            return dict(info, status="SHORT_READ", received=len(data))
        frames.append(struct.unpack(">7h",data))
    if (gyro,accel) != (reg(0x1B),reg(0x1C)):
        return dict(info, status="CONFIG_CHANGED")
    norms = [math.sqrt(sum(x*x for x in row[:3]))/a_scale for row in frames]
    def means(rows,scale):
        return [round(statistics.mean(axis)/scale,5) for axis in zip(*rows)]
    def spread(rows,scale):
        return round(math.sqrt(sum(statistics.pvariance(axis) for axis in zip(*rows)))/scale,5)
    unique = len({r[:3]+r[4:] for r in frames})
    return dict(info,status="SAMPLES_RECEIVED" if unique > 1 else "UNCHANGED_SAMPLES",
                reads=count, distinct_samples=unique, elapsed_s=round(time.monotonic()-start,3),
                accel_range_g=2<<ai,gyro_range_dps=250<<gi,
                accel_mean_g=means([r[:3] for r in frames],a_scale),
                accel_scatter_g=spread([r[:3] for r in frames],a_scale),
                gyro_scatter_dps=spread([r[4:] for r in frames],g_scale),
                clipped=any(abs(v)>=32767 for r in frames for v in r[:3]+r[4:]),
                acc_norm_mean_g=round(statistics.mean(norms),5),
                acc_norm_std_g=round(statistics.pstdev(norms),5),
                gyro_mean_dps=means([r[4:] for r in frames],g_scale),
                last_raw_ax_ay_az_temp_gx_gy_gz=frames[-1])


def classify(base, window):
    # Relative to the operator's resting pose. No displacement or yaw estimate.
    a, b = base["accel_mean_g"], window["accel_mean_g"]
    rate = math.hypot(math.dist(base["gyro_mean_dps"],window["gyro_mean_dps"]),
                      window["gyro_scatter_dps"])
    angle = None
    if window["clipped"]:
        state = "CLIPPED"
    elif rate >= max(4, 5*base["gyro_scatter_dps"]):
        state = "ROTATION"
    elif (window["accel_scatter_g"] >= max(.025,5*base["accel_scatter_g"]) or
          abs(window["acc_norm_mean_g"]-base["acc_norm_mean_g"]) > .12 or math.hypot(*b)<.5):
        state = "MOTION_OR_VIBRATION"
    else:
        cosine = sum(x*y for x,y in zip(a,b))/(math.hypot(*a)*math.hypot(*b))
        angle = round(math.degrees(math.acos(max(-1,min(1,cosine)))),1)
        state = "TILTED_STILL" if angle >= 10 else "STILL"
    return dict(state=state,gyro_rms_dps=round(rate,2),relative_tilt_deg=angle,
                accel_scatter_g=window["accel_scatter_g"])


def motion_test(bus, read=sample):
    print("BASELINE | Keep still for 3 seconds",flush=True)
    base = read(bus,150)
    if base["status"]!="SAMPLES_RECEIVED":
        return base
    if (base["clipped"] or base["accel_scatter_g"]>.02 or base["gyro_scatter_dps"]>1 or
        math.hypot(*base["gyro_mean_dps"])>5 or not .8 < math.hypot(*base["accel_mean_g"]) < 1.2):
        return dict(status="UNSTABLE_BASELINE",measurement=base)
    print("Gyro reference (deg/s)",base["gyro_mean_dps"],flush=True)
    phases = {}
    for label, cue in [("rest","Keep still"), ("turn","Slowly tilt 30-45 degrees"),
                       ("hold","Hold the tilt still"), ("return","Return to the initial pose"),
                       ("end","Keep still")]:
        print(label.upper()+" | "+cue+" (~4 s)",flush=True)
        states = []
        for _ in range(8):
            w = read(bus,25)
            if w["status"]!="SAMPLES_RECEIVED":
                return w
            if any(w[k]!=base[k] for k in ("gyro_range_dps","accel_range_g")):
                return {"status":"CONFIG_CHANGED"}
            event = classify(base,w)
            print(json.dumps(event),flush=True)
            states.append(event["state"])
        phases[label] = {state:states.count(state) for state in sorted(set(states))}
    return dict(status="TEST_COMPLETE",window_counts=phases)


def check(reader=sample):
    import fcntl
    try:
        from smbus import SMBus
    except ImportError:
        return {"status":"SMBUS_UNAVAILABLE"}
    try:
        fd = os.open(LOCK,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            for cmd in Path("/proc").glob("[0-9]*/cmdline"):
                try:
                    args = cmd.read_bytes().split(b"\0")
                except OSError:
                    continue
                if any(Path(os.fsdecode(a)).name in {
                    "imu_test.py","imu_calib.py","imu_odom.py","live.py",
                    "calibrate_record.py","record_sensors.py"} for a in args[:5]):
                    return {"status":"BUSY","reason":"Possible IMU reader running"}
            bus = SMBus(BUS)
            try:
                return reader(bus)
            finally:
                bus.close()
        finally:
            os.close(fd)
    except BlockingIOError:
        return {"status":"BUSY"}
    except OSError as exc:
        return {"status":"IO_ERROR","bus":BUS,"address":hex(ADDRESS),"detail":str(exc)}


def pose_test(read=check, prompt=input):
    poses = {}
    base = None
    for name, cue in [("BASE","Place the MPU6500 flat"),
                      ("TILT","Lift one edge of the MPU6500 by about 45 degrees and hold"),
                      ("RETURN","Place the MPU6500 back in its original pose")]:
        # Acquire the shared lock only while reading, never while waiting.
        if prompt(f"{name} | {cue}. Enter to measure for 1 s (q to exit): ").strip():
            return {"status":"CANCELLED"}
        frame = read()
        if frame["status"]!="SAMPLES_RECEIVED":
            return frame
        if base is None:
            if not .8 < math.hypot(*frame["accel_mean_g"]) < 1.2 or math.hypot(*frame["gyro_mean_dps"])>5:
                return {"status":"CHECK_BASELINE","measurement":frame}
            base = frame
        if any(frame[k]!=base[k] for k in ("gyro_range_dps","accel_range_g")):
            return {"status":"CONFIG_CHANGED"}
        event = classify(base,frame)
        event["xyz_g"] = frame["accel_mean_g"]
        print(json.dumps({name:event}),flush=True)
        if (event["relative_tilt_deg"] is None or frame["accel_scatter_g"]>.02
                or frame["gyro_scatter_dps"]>1):
            return {"status":"UNSTABLE_POSE","phase":name}
        poses[name] = event["relative_tilt_deg"]
    if poses["TILT"] < 10:
        status = "NO_CLEAR_TILT"
    elif poses["RETURN"] > 5:
        status = "BASELINE_NOT_RESTORED"
    else:
        status = "TILT_AND_RETURN"
    return {"status":status,"relative_tilt_deg":poses}


if __name__=="__main__":
    result = check(motion_test if "--motion" in sys.argv else
                   calibrated_sample if "--imu-a" in sys.argv else sample)
    print(json.dumps(result,indent=2))
    raise SystemExit(0 if result["status"] in ("SAMPLES_RECEIVED","TEST_COMPLETE") else 1)
