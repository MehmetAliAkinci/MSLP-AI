"""Registered diagnostic tools for the Physical AI agent.

Every tool is bounded and read-only: it either reads a sensor once with fixed
duration and no configuration writes, or computes over evidence already held.
No tool accepts free-form arguments, runs shell text, or commands hardware.
"""
import concurrent.futures
import math
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from rpi import pi_state as st

READ_DEVICE = "read_only_device"    # one bounded sensor read, no configuration writes
READ_COMPUTE = "read_only_compute"  # analysis of held evidence, no device access
AUTONOMOUS = (READ_DEVICE, READ_COMPUTE)
INVENTORY_MAX_AGE_S = 30.0
# Provisional stationarity limits over one ~1 s window. Verified at rest on forge-pi:
# |a| std 0.0032 g, gyro scatter 0.26 dps. Motion thresholds are not yet field-tuned.
ACC_STD_LIMIT_G = 0.02
GYRO_SCATTER_LIMIT_DPS = 2.0
NO_ARGS = {"type": "object", "properties": {}, "additionalProperties": False}


@dataclass
class Readers:
    inventory: object
    camera: object
    imu: object
    uwb: object
    metrics: object


def default_readers():
    from rpi import pi_camera
    from rpi import pi_inventory
    from rpi import pi_live
    from rpi.pi_agent import metrics
    return Readers(inventory=pi_inventory.inventory, camera=pi_camera.check,
                   imu=lambda: pi_live.system_check("pi_imu.py"),
                   uwb=lambda: pi_live.system_check("pi_uwb.py"),
                   metrics=lambda: metrics(os.getpid()))


@dataclass
class Context:
    board: st.Board
    readers: Readers
    memory: object = None
    request_id: int = 0
    run_id: str = ""
    layout_path: Path = None
    attempted: dict = field(default_factory=dict)  # tool -> outcome, this request only
    results: dict = field(default_factory=dict)    # tool -> output, this request only
    refreshed: set = field(default_factory=set)    # sensors read a second time after expiring

    def layout_present(self):
        return self.layout_path is not None and Path(self.layout_path).is_file()


@dataclass(frozen=True)
class Tool:
    name: str
    purpose: str
    permission: str
    timeout_s: float
    produces: str
    needs: tuple
    outputs: tuple
    precondition: object
    run: object
    touches: tuple = ()
    inputs: dict = field(default_factory=lambda: dict(NO_ARGS))


# ---------- preconditions (return None when satisfied, else a reason) ----------

def _inventory(ctx):
    age = ctx.board.inventory_age()
    if age is None or age > INVENTORY_MAX_AGE_S:
        return "Hardware inventory missing or stale; run discover_hardware first"
    return None


def _camera_pre(ctx):
    return _inventory(ctx) or (None if ctx.board.link_status("camera") == st.CONNECTED else
                               "OV5647 not registered with unicam in the OS inventory")


def _imu_pre(ctx):
    return _inventory(ctx) or (None if ctx.board.link_status("imu") == "BUS_PRESENT" else
                               "I2C bus 1 device node not present")


def _uwb_pre(ctx):
    link = ctx.board.uwb_link()
    return _inventory(ctx) or (None if link == "JLINK_CANDIDATE" else f"No unique J-Link candidate ({link})")


def _fresh(sensor, label):
    return lambda ctx: None if ctx.board.fresh(sensor) else f"No fresh valid {label}; run check_{sensor} first"


def _uwb_analysis_pre(ctx):
    if _inventory(ctx):
        return _inventory(ctx)
    measured = ctx.board.current("uwb")["measured_mono"] is not None and not ctx.board.current("uwb")["stale"]
    if ctx.board.uwb_link() == "JLINK_CANDIDATE" and not (measured or "check_uwb" in ctx.attempted):
        return "J-Link present but its packet stream is not measured; run check_uwb first"
    return None


def _localization_pre(ctx):
    return None if "analyze_uwb_availability" in ctx.attempted else "Run analyze_uwb_availability first"


def _compare_pre(ctx):
    if ctx.memory is None:
        return "Experiment memory unavailable"
    if not any(ctx.board.fresh(s) for s in st.SENSORS):
        return "No fresh measurement to compare"
    if ctx.memory.previous_board(ctx.request_id) is None:
        return "No previous experiment with live measurements in memory"
    return None


# ---------- device tools ----------

def _device(sensor, builder):
    def run(ctx):
        raw = getattr(ctx.readers, sensor)()
        state = builder(raw, {"tool": "check_" + sensor, "run_id": ctx.run_id, "request_id": ctx.request_id},
                        ctx.board.clock())
        ctx.board.record(state)
        read_ok = state["valid"] or raw.get("status") in ("NO_T2_PACKETS", "NO_COMPLETE_LINES", "UNCHANGED_SAMPLES")
        return {"outcome": "SUCCESS" if read_ok else "NO_MEASUREMENT", "status": state["status"],
                "raw_status": state["raw_status"], "sample_count": state["sample_count"],
                "sample_rate_hz": state["sample_rate_hz"], "quality": state["quality"],
                "failure_reasons": state["failure_reasons"], "failure_reason": "; ".join(state["failure_reasons"])
                if not read_ok else None}
    return run


def discover_hardware(ctx):
    inv = ctx.readers.inventory()
    events = ctx.board.update_inventory(inv)
    cams = [c["driver"] for c in inv.get("registered_i2c_clients", []) if c.get("driver")]
    return {"outcome": "SUCCESS", "board": inv.get("board"), "available_MiB": inv.get("available_MiB"),
            "usb_devices": [f"{u.get('vendor')}:{u.get('product_id')} {u.get('product') or ''}".strip()
                            for u in inv.get("usb", [])],
            "serial_nodes": inv.get("serial_nodes", []), "camera_drivers": cams,
            "i2c_bus_1": "i2c-1" in inv.get("i2c_nodes", []), "uwb_link": ctx.board.uwb_link(),
            "changes": events, "scope": inv.get("scope")}


# ---------- analysis tools ----------

def analyze_camera_quality(ctx):
    s = ctx.board.fresh("camera")
    mean, std = s["quality"]["luma_mean"], s["quality"]["luma_std"]
    if mean < 25:
        verdict, why = "DARK", "Very dark frame: lens covered, cap on, or scene unlit"
    elif mean > 235:
        verdict, why = "OVEREXPOSED", "Frame near saturation"
    elif std < 5:
        verdict, why = "LOW_CONTRAST", "Almost uniform frame: defocused, blocked or blank scene"
    else:
        verdict, why = "NORMAL", "Brightness and contrast within normal range"
    return {"outcome": "SUCCESS", "assessment": verdict, "explanation": why, "luma_mean": mean,
            "luma_std": std, "measurement_age_s": s["age_s"],
            "limits": {"dark_mean_below": 25, "overexposed_mean_above": 235, "low_contrast_std_below": 5}}


def analyze_imu_stability(ctx):
    s = ctx.board.fresh("imu")
    q = s["quality"]
    moving = q["acc_norm_std_g"] > ACC_STD_LIMIT_G or q["gyro_scatter_dps"] > GYRO_SCATTER_LIMIT_DPS
    ax, ay, az = q["accel_mean_g"]
    norm = math.sqrt(ax * ax + ay * ay + az * az)
    tilt = round(math.degrees(math.acos(max(-1.0, min(1.0, az / norm)))), 1) if norm else None
    return {"outcome": "SUCCESS", "assessment": "MOTION_DETECTED" if moving else "STATIONARY",
            "window_s": q.get("window_s"), "samples": s["sample_count"],
            "acc_norm_std_g": q["acc_norm_std_g"], "gyro_scatter_dps": q["gyro_scatter_dps"],
            "limits": {"acc_norm_std_g": ACC_STD_LIMIT_G, "gyro_scatter_dps": GYRO_SCATTER_LIMIT_DPS},
            "tilt_from_vertical_deg": tilt, "gyro_mean_dps": q["gyro_mean_dps"],
            "measurement_age_s": s["age_s"],
            "caveat": "One ~1 s window. Slow constant motion can look stationary. Gyro mean includes "
                      "uncalibrated bias. Thresholds are provisional."}


EXPLAIN = {
    "NO_USB_DEVICE": "No USB serial device is connected, so UWB cannot be measured. Connect the T2 tag USB cable.",
    "UNIDENTIFIED_SERIAL": "A serial device exists, but it is not the J-Link 1366:0105 used by the T2 tag. It was not opened.",
    "MULTIPLE_JLINK": "More than one J-Link is connected. The agent will not guess which one is the tag.",
    "JLINK_CANDIDATE": "A J-Link is connected, but its packet stream is not verified.",
    "JLINK_NO_T2_PACKETS": "The J-Link port opened but produced no valid T2 packets in 4 s. The tag firmware may not be streaming.",
    "T2_PACKETS_NO_USABLE_RANGES": "The tag is alive and streams T2 packets, but no anchor returned a usable distance.",
    "INSUFFICIENT_ANCHORS": "Ranges were received, but from fewer than 3 anchors per packet: not enough for 2D trilateration.",
    "RANGING_AVAILABLE": "Ranges from at least 3 anchors were received. A position still needs a surveyed anchor layout and a validated solver.",
}
RANGE_HINTS = {
    "SYNC_LOST": "tag not synchronised with the anchor network (anchors off, out of range, or different configuration)",
    "TIMEOUT": "anchor did not answer in its slot",
    "RADIO_ERROR": "radio error reported by the tag",
    "INVALID": "invalid range reported by the tag",
    "ZERO_DISTANCE": "zero distance reported",
}
RESTORE = {
    "NO_USB_DEVICE": "Connect the T2 tag (J-Link USB) to the Pi, then ask again.",
    "UNIDENTIFIED_SERIAL": "Connect the T2 tag; the present serial device is not a J-Link.",
    "MULTIPLE_JLINK": "Leave only the T2 tag J-Link connected.",
    "JLINK_CANDIDATE": "Close any other program using the port and rerun check_uwb.",
    "JLINK_NO_T2_PACKETS": "Power-cycle the tag by USB reconnect and confirm it runs the T2 firmware (no firmware change is made here).",
    "T2_PACKETS_NO_USABLE_RANGES": "Power at least 3 anchors, keep them in line of sight of the tag, confirm the anchor network configuration, then rerun check_uwb.",
    "INSUFFICIENT_ANCHORS": "Power or reposition anchors so at least 3 are ranged in the same packet.",
    "RANGING_AVAILABLE": "Provide a surveyed anchor_layout.json and a validated solver before claiming position.",
}


def uwb_assessment(board):
    link = board.uwb_link()
    s = board.current("uwb")
    level, measured = link, None
    if link == "JLINK_CANDIDATE":
        level = "JLINK_CANDIDATE"
        if s["measured_mono"] is not None and not s["stale"]:
            measured = s
            if s["quality"].get("level") in st.UWB_LEVELS:
                level = s["quality"]["level"]
    q = (measured or {}).get("quality", {})
    statuses = q.get("range_statuses") or {}
    return {"level": level, "ladder": f"{st.UWB_LEVELS.index(level) + 1}/{len(st.UWB_LEVELS)}",
            "explanation": EXPLAIN[level],
            "tag_streaming": st.UWB_LEVELS.index(level) >= st.UWB_LEVELS.index("T2_PACKETS_NO_USABLE_RANGES"),
            "t2_packets": q.get("t2_packets"), "packet_rate_hz": (measured or {}).get("sample_rate_hz"),
            "range_statuses": statuses, "max_anchors_per_packet": q.get("max_anchors_per_packet"),
            "anchors_with_ranges": sorted((q.get("raw_ranges") or {}).keys()),
            "range_status_meaning": {k: RANGE_HINTS.get(k, "see protocol") for k in statuses},
            "measurement_status": (measured or s)["status"],
            "measurement_reasons": (measured or s)["failure_reasons"],
            "measurement_age_s": (measured or {}).get("age_s"), "restore": RESTORE[level],
            "position": "NOT_COMPUTED", "hardware_fault_claimed": False}


def analyze_uwb_availability(ctx):
    return {"outcome": "SUCCESS", **uwb_assessment(ctx.board)}


def verified(ctx, sensor):
    """(state, wording) when the sensor is fresh, or was measured within this request; else (None, None)."""
    if ctx.board.fresh(sensor):
        return ctx.board.fresh(sensor), "verified now"
    raw = ctx.board.states[sensor]
    if raw["valid"] and ctx.attempted.get("check_" + sensor) == "SUCCESS":
        return raw, f"verified {ctx.board.clock() - raw['measured_mono']:.0f} s ago in this request"
    return None, None


def evaluate_localization_capability(ctx):
    # Use this request's UWB finding: the raw reading can expire while the model picks alternatives.
    a = ctx.results["analyze_uwb_availability"]
    layout = ctx.layout_present()
    reqs = [{"requirement": "T2 tag streaming packets", "met": a["tag_streaming"]},
            {"requirement": f">= {st.MIN_ANCHORS_2D} anchors ranged in one packet", "met": a["level"] == "RANGING_AVAILABLE"},
            {"requirement": "Surveyed anchor layout (anchor_layout.json)", "met": layout},
            {"requirement": "Validated position solver deployed in this build", "met": False}]
    (imu, imu_when), (cam, cam_when) = verified(ctx, "imu"), verified(ctx, "camera")
    alternatives = [
        (f"MPU6500 {imu_when}: stationarity/motion detection and tilt from gravity. It gives no absolute "
         "coordinates; integrating acceleration drifts within seconds.") if imu else
        "MPU6500 not verified in this request; motion detection unconfirmed.",
        (f"OV5647 {cam_when}: frame capture and scene or occlusion change detection. A monocular camera gives "
         "no absolute indoor coordinates without a known reference such as surveyed fiducial markers (not deployed).")
        if cam else "OV5647 not verified in this request.",
    ]
    return {"outcome": "SUCCESS", "absolute_position_possible": all(r["met"] for r in reqs),
            "position": "NOT_COMPUTED", "uwb_level": a["level"], "requirements": reqs,
            "blocking": [r["requirement"] for r in reqs if not r["met"]], "alternatives": alternatives,
            "relative_capabilities": {"imu": imu["status"] if imu else "UNVERIFIED",
                                      "camera": cam["status"] if cam else "UNVERIFIED"},
            "restore_uwb": a["restore"]}


def compare_previous_measurements(ctx):
    prev = ctx.memory.previous_board(ctx.request_id)
    changes, details = [], {}
    for sensor in st.SENSORS:
        p, c = prev["board"].get(sensor, {}), ctx.board.current(sensor)
        entry = {"previous": {"status": p.get("status"), "measured_utc": p.get("measured_utc")},
                 "current": {"status": c["status"], "measured_utc": c["measured_utc"], "age_s": c["age_s"]}}
        if c["measured_mono"] is None or c["stale"]:
            entry["comparison"] = "Not re-measured now; no comparison made"
            details[sensor] = entry
            continue
        if p.get("measured_utc") is None:
            entry["comparison"] = "Not measured in the previous experiment; no comparison made"
            details[sensor] = entry
            continue
        pq, cq = p.get("quality") or {}, c["quality"]
        if p.get("status") != c["status"]:
            changes.append(f"{sensor}: {p.get('status')} -> {c['status']}")
        if sensor == "camera" and p.get("valid") and c["valid"]:
            d = round(cq["luma_mean"] - pq["luma_mean"], 2)
            entry["luma_mean_delta"] = d
            if abs(d) >= 20:
                changes.append(f"camera: mean brightness changed by {d:+.1f}")
        if sensor == "imu" and p.get("valid") and c["valid"]:
            entry["acc_norm_std_delta_g"] = round(cq["acc_norm_std_g"] - pq["acc_norm_std_g"], 5)
            entry["gyro_scatter_delta_dps"] = round(cq["gyro_scatter_dps"] - pq["gyro_scatter_dps"], 4)
            was = pq["acc_norm_std_g"] > ACC_STD_LIMIT_G or pq["gyro_scatter_dps"] > GYRO_SCATTER_LIMIT_DPS
            now = cq["acc_norm_std_g"] > ACC_STD_LIMIT_G or cq["gyro_scatter_dps"] > GYRO_SCATTER_LIMIT_DPS
            if was != now:
                changes.append(f"imu: {'moving' if was else 'stationary'} -> {'moving' if now else 'stationary'}")
        if sensor == "uwb" and pq.get("level") != cq.get("level"):
            changes.append(f"uwb: {pq.get('level')} -> {cq.get('level')}")
        if sensor == "uwb":
            entry["t2_packets"] = {"previous": pq.get("t2_packets"), "current": cq.get("t2_packets")}
        details[sensor] = entry
    usb = lambda inv: {f"{u.get('vendor')}:{u.get('product_id')}" for u in (inv or {}).get("usb", [])}
    if prev.get("inventory") is not None and ctx.board.inventory is not None:
        for d in sorted(usb(ctx.board.inventory) - usb(prev["inventory"])):
            changes.append(f"usb: {d} added")
        for d in sorted(usb(prev["inventory"]) - usb(ctx.board.inventory)):
            changes.append(f"usb: {d} removed")
    return {"outcome": "SUCCESS", "previous_request": prev["request_id"], "previous_utc": prev["utc"],
            "previous_source": "EXPERIMENT MEMORY (recorded earlier)", "current_source": st.LIVE,
            "changes": changes, "details": details,
            "not_compared": [f"{k}: {v['comparison']}" for k, v in details.items() if "comparison" in v]}


def generate_system_report(ctx):
    snap = ctx.board.snapshot()
    m = ctx.readers.metrics()
    return {"outcome": "SUCCESS",
            "sensors": {k: {"status": v["status"], "age_s": v["age_s"], "sample_rate_hz": v["sample_rate_hz"],
                            "reasons": v["failure_reasons"]} for k, v in snap.items()},
            "capabilities": st.capabilities(ctx.board, ctx.layout_present()),
            "system": {"mem_available_MiB": (m.get("MemAvailable_KiB") or 0) // 1024, "temp_C": m.get("temp_C")}}


# Topological order: a tool appears after every producer of evidence it needs.
CATALOG = (
    Tool("discover_hardware", "List USB, serial, I2C and camera devices from OS metadata", READ_DEVICE, 5,
         "inventory", (), ("usb_devices", "serial_nodes", "uwb_link", "changes"), lambda ctx: None,
         discover_hardware, ("sysfs",)),
    Tool("check_camera", "Capture one OV5647 frame and measure brightness", READ_DEVICE, 35, "camera",
         ("inventory",), ("status", "raw_status"), _camera_pre, _device("camera", st.from_camera), ("camera",)),
    Tool("check_imu", "Read 50 MPU6500 samples over one second", READ_DEVICE, 10, "imu", ("inventory",),
         ("status", "raw_status"), _imu_pre, _device("imu", st.from_imu), ("imu",)),
    Tool("check_uwb", "Read T2 tag packets for four seconds", READ_DEVICE, 10, "uwb", ("inventory",),
         ("status", "raw_status"), _uwb_pre, _device("uwb", st.from_uwb), ("uwb",)),
    Tool("analyze_camera_quality", "Judge frame brightness and contrast", READ_COMPUTE, 5, "camera_quality",
         ("camera",), ("assessment",), _fresh("camera", "camera frame"), analyze_camera_quality),
    Tool("analyze_imu_stability", "Decide whether the device is stationary", READ_COMPUTE, 5, "imu_stability",
         ("imu",), ("assessment",), _fresh("imu", "IMU samples"), analyze_imu_stability),
    Tool("analyze_uwb_availability", "Explain UWB packet and anchor availability", READ_COMPUTE, 5,
         "uwb_availability", ("inventory", "uwb"), ("level", "explanation"), _uwb_analysis_pre,
         analyze_uwb_availability),
    Tool("evaluate_localization_capability", "Decide if absolute position is possible", READ_COMPUTE, 5,
         "localization", ("uwb_availability",), ("absolute_position_possible", "blocking"), _localization_pre,
         evaluate_localization_capability),
    Tool("compare_previous_measurements", "Compare with the previous stored experiment", READ_COMPUTE, 5,
         "comparison", ("inventory",), ("changes",), _compare_pre, compare_previous_measurements),
    Tool("generate_system_report", "Summarise sensor health and capabilities", READ_COMPUTE, 5, "report",
         ("inventory",), ("sensors", "capabilities"), lambda ctx: _inventory(ctx), generate_system_report),
)
REGISTRY = {t.name: t for t in CATALOG}
ORDER = {t.name: i for i, t in enumerate(CATALOG)}
PRODUCER = {t.produces: t.name for t in CATALOG}
SENSOR_EVIDENCE = {"camera": "camera", "imu": "imu", "uwb": "uwb"}


def evidence_ready(key, ctx):
    """True when evidence was collected in this request, or cannot be measured on the present hardware.

    Readings from an earlier request never count: the scene may have changed since then.
    """
    if key in SENSOR_EVIDENCE:
        if PRODUCER[key] in ctx.attempted:
            return True
        return ctx.board.inventory is not None and ctx.board.link_status(key) == "NOT_DETECTED" or \
            (key == "uwb" and ctx.board.uwb_link() not in (None, "JLINK_CANDIDATE"))
    return PRODUCER[key] in ctx.attempted


def expired(tool, ctx):
    """Sensors this tool needs whose reading is missing or aged out. Each is re-read at most once."""
    return [e for e in tool.needs if e in SENSOR_EVIDENCE and (
        not evidence_ready(e, ctx) or
        (ctx.attempted.get(PRODUCER[e]) == "SUCCESS" and ctx.board.current(e)["stale"] and e not in ctx.refreshed))]


def execute(tool, ctx):
    """Run one registered tool with permission, precondition, timeout and output checks."""
    start = time.monotonic()
    record = {"tool": tool.name, "permission": tool.permission, "output": None, "failure_reason": None}
    if tool.permission not in AUTONOMOUS:
        record.update(outcome="REJECTED", failure_reason="Not permitted to run autonomously")
    elif (reason := tool.precondition(ctx)):
        record.update(outcome="PRECONDITION_FAILED", failure_reason=reason)
    else:
        pool = concurrent.futures.ThreadPoolExecutor(1)
        try:
            out = pool.submit(tool.run, ctx).result(timeout=tool.timeout_s)
            missing = [k for k in ("outcome",) + tool.outputs if k not in out]
            if missing:
                record.update(outcome="FAILED", failure_reason="Malformed output, missing " + ",".join(missing))
            else:
                record.update(outcome=out["outcome"], output=out, failure_reason=out.get("failure_reason"))
        except concurrent.futures.TimeoutError:
            record.update(outcome="TIMEOUT", failure_reason=f"Exceeded {tool.timeout_s} s")
        except Exception as exc:  # a tool failure must not end the agent loop
            record.update(outcome="FAILED", failure_reason=f"{type(exc).__name__}: {exc}"[:300])
        finally:
            pool.shutdown(wait=False)
    record["duration_s"] = round(time.monotonic() - start, 3)
    ctx.attempted[tool.name] = record["outcome"]
    if record["output"] is not None:
        ctx.results[tool.name] = record["output"]
    return record
