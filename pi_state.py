"""Unified live sensor state for camera, IMU and UWB.

Every measurement carries its time, provenance and a maximum age. Reading a state
applies the age limit, so stale evidence is reported as UNVERIFIED instead of
silently counting as a current measurement.
"""
import copy
import time
from datetime import datetime, timezone

OPERATIONAL, DEGRADED, CONNECTED = "OPERATIONAL", "DEGRADED", "CONNECTED"
UNAVAILABLE, BUSY, UNVERIFIED = "UNAVAILABLE", "BUSY", "UNVERIFIED"
LIVE = "LIVE MEASUREMENT"
MAX_AGE_S = {"camera": 30.0, "imu": 10.0, "uwb": 20.0}
SENSORS = tuple(MAX_AGE_S)
UWB_WINDOW_S = 4.0  # pi_uwb.capture reads for a fixed four seconds
IDENTITY = {
    "camera": {"model": "OV5647", "interface": "CSI (unicam)"},
    "imu": {"model": "MPU6500", "bus": 1, "address": "0x68", "expected_who_am_i": "0x70"},
    "uwb": {"model": "DWM3001C T2 tag", "usb": "1366:0105 (J-Link CDC)", "baud": 115200},
}
# UWB evidence ladder, weakest to strongest. POSITION_VERIFIED is not reachable in
# this build: no surveyed anchor layout or validated solver is deployed.
UWB_LEVELS = ("NO_USB_DEVICE", "UNIDENTIFIED_SERIAL", "MULTIPLE_JLINK", "JLINK_CANDIDATE",
              "JLINK_NO_T2_PACKETS", "T2_PACKETS_NO_USABLE_RANGES", "INSUFFICIENT_ANCHORS",
              "RANGING_AVAILABLE", "POSITION_VERIFIED")
MIN_ANCHORS_2D = 3


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def blank(sensor):
    return {"sensor": sensor, "identity": dict(IDENTITY[sensor]), "connection": "UNKNOWN",
            "status": UNVERIFIED, "valid": False, "measured_utc": None, "measured_mono": None,
            "age_s": None, "max_age_s": MAX_AGE_S[sensor], "stale": False, "sample_count": 0,
            "sample_rate_hz": None, "quality": {}, "failure_reasons": ["No live measurement yet"],
            "capabilities": [], "provenance": None, "raw_status": None}


def uwb_link(inventory):
    """Classify the UWB USB path from passive OS metadata only."""
    jlinks = [u for u in inventory.get("usb", []) if (u.get("vendor"), u.get("product_id")) == ("1366", "0105")]
    acm = [n for n in inventory.get("serial_nodes", []) if n.startswith(("ttyACM", "ttyUSB"))]
    if len(jlinks) > 1:
        return "MULTIPLE_JLINK"
    if jlinks:
        return "JLINK_CANDIDATE"
    return "UNIDENTIFIED_SERIAL" if acm else "NO_USB_DEVICE"


def _state(sensor, raw, status, provenance, now, **fields):
    s = blank(sensor)
    s.update(status=status, valid=status in (OPERATIONAL, DEGRADED), measured_utc=utc(),
             measured_mono=now, raw_status=raw.get("status"), failure_reasons=[],
             provenance={"source": LIVE, **provenance}, **fields)
    return s


def from_camera(raw, provenance, now):
    code = raw.get("status")
    if code == "FRAME_RECEIVED":
        mean, std = raw["luma_mean"], raw["luma_std"]
        reasons = (["Low contrast frame (luma std < 5)"] if raw.get("low_contrast") else []) + \
                  (["Very dark frame: lens covered or scene unlit"] if mean < 25 else []) + \
                  (["Overexposed frame"] if mean > 235 else [])
        s = _state("camera", raw, DEGRADED if reasons else OPERATIONAL, provenance, now,
                   connection=CONNECTED, sample_count=1,
                   quality={"luma_mean": mean, "luma_std": std, "low_contrast": raw.get("low_contrast"),
                            "resolution": raw.get("resolution")},
                   capabilities=["frame_capture"] if reasons else
                   ["frame_capture", "brightness_measurement", "occlusion_detection"])
        s["failure_reasons"] = reasons
        return s
    status = BUSY if code == "BUSY" else UNAVAILABLE
    s = _state("camera", raw, status, provenance, now,
               connection="NOT_DETECTED" if code == "NO_UNIQUE_OV5647" else "UNKNOWN")
    s["failure_reasons"] = [f"{code}: {str(raw.get('detail', ''))[-160:]}".rstrip(": ")]
    return s


def from_imu(raw, provenance, now):
    code = raw.get("status")
    responded = raw.get("who_am_i") == "0x70"
    if code == "SAMPLES_RECEIVED":
        elapsed, reads = raw.get("elapsed_s") or 0, raw.get("reads", 0)
        keys = ("accel_mean_g", "accel_scatter_g", "gyro_mean_dps", "gyro_scatter_dps",
                "acc_norm_mean_g", "acc_norm_std_g", "clipped", "accel_range_g", "gyro_range_dps")
        s = _state("imu", raw, DEGRADED if raw.get("clipped") else OPERATIONAL, provenance, now,
                   connection=CONNECTED, sample_count=reads, quality={k: raw.get(k) for k in keys},
                   sample_rate_hz=round((reads - 1) / elapsed, 1) if elapsed and reads > 1 else None,
                   capabilities=["motion_detection", "stationarity_check", "tilt_from_gravity", "angular_rate"])
        s["quality"]["window_s"] = elapsed
        s["identity"]["who_am_i"] = raw.get("who_am_i")
        if raw.get("clipped"):
            s["failure_reasons"] = ["Samples clipped at the configured range"]
            s["capabilities"] = ["motion_detection"]
        return s
    reasons = {
        "UNCHANGED_SAMPLES": "All samples identical: possible stuck sensor",
        "UNEXPECTED_ID": f"WHO_AM_I {raw.get('who_am_i')} is not the expected 0x70",
        "ASLEEP": "Sensor in sleep mode; this tool does not change configuration",
        "LIMITED_MODE": "Axes disabled or cycle mode; this tool does not change configuration",
        "NONSTANDARD_CONFIG": "Unexpected range/filter configuration",
        "CONFIG_CHANGED": "Configuration changed during sampling (another process?)",
        "BUSY": raw.get("reason", "Another IMU reader is running"),
    }
    status = BUSY if code == "BUSY" else DEGRADED if code == "UNCHANGED_SAMPLES" else UNAVAILABLE
    s = _state("imu", raw, status, provenance, now, connection=CONNECTED if responded else "UNKNOWN")
    s["valid"] = False  # no trusted samples were obtained
    s["failure_reasons"] = [f"{code}: {reasons.get(code, 'measurement not obtained')}"]
    return s


def from_uwb(raw, provenance, now):
    code = raw.get("status")
    quality = {k: raw.get(k) for k in ("port", "t2_packets", "invalid_lines", "other_lines",
                                       "max_anchors_per_packet", "range_statuses",
                                       "packets_by_valid_anchor_count", "raw_ranges")}
    quality["position"] = "NOT_COMPUTED"
    packets = raw.get("t2_packets") or 0
    common = dict(connection=CONNECTED, sample_count=packets, quality=quality,
                  sample_rate_hz=round(packets / UWB_WINDOW_S, 1) if packets else 0.0)
    if code == "RANGES_RECEIVED":
        enough = (raw.get("max_anchors_per_packet") or 0) >= MIN_ANCHORS_2D
        quality["level"] = "RANGING_AVAILABLE" if enough else "INSUFFICIENT_ANCHORS"
        s = _state("uwb", raw, OPERATIONAL if enough else DEGRADED, provenance, now,
                   capabilities=["t2_packet_stream", "uwb_ranging"], **common)
        if not enough:
            s["failure_reasons"] = [f"At most {raw.get('max_anchors_per_packet')} anchors per packet; "
                                    f"2D trilateration needs {MIN_ANCHORS_2D}"]
        return s
    if code == "T2_NO_VALID_RANGES":
        quality["level"] = "T2_PACKETS_NO_USABLE_RANGES"
        s = _state("uwb", raw, DEGRADED, provenance, now, capabilities=["t2_packet_stream"], **common)
        s["failure_reasons"] = ["T2 packets received but no anchor reported a usable range: "
                                + ", ".join(f"{k} x{v}" for k, v in (raw.get("range_statuses") or {}).items())]
        return s
    if code in ("NO_T2_PACKETS", "NO_COMPLETE_LINES"):
        quality["level"] = "JLINK_NO_T2_PACKETS"
        s = _state("uwb", raw, DEGRADED, provenance, now, **common)
        s["valid"] = False
        s["failure_reasons"] = [f"{code}: J-Link port open but no valid T2 JSON packets in {UWB_WINDOW_S:.0f} s"]
        return s
    status = BUSY if code in ("BUSY", "PORT_BUSY_OR_IO_ERROR") else UNAVAILABLE
    s = _state("uwb", raw, status, provenance, now,
               connection="NOT_DETECTED" if code == "NO_UNIQUE_JLINK" and not raw.get("candidates") else "UNKNOWN")
    s["quality"] = {"level": "MULTIPLE_JLINK" if len(raw.get("candidates") or []) > 1 else "UNVERIFIED",
                    "position": "NOT_COMPUTED"}
    s["failure_reasons"] = [f"{code}: {raw.get('detail', '')}".rstrip(": ")]
    return s


class Board:
    """Latest state per sensor plus passive inventory, with freshness applied on read."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.states = {s: blank(s) for s in SENSORS}
        self.inventory = None
        self.inventory_mono = None
        self.inventory_utc = None

    def record(self, state):
        self.states[state["sensor"]] = state

    def current(self, sensor):
        s = copy.deepcopy(self.states[sensor])
        if s["measured_mono"] is not None:
            s["age_s"] = round(self.clock() - s["measured_mono"], 1)
            if s["age_s"] > s["max_age_s"]:
                s.update(stale=True, valid=False, last_status=s["status"], status=UNVERIFIED,
                         capabilities=[], failure_reasons=[
                             f"Stale: measured {s['age_s']} s ago (limit {s['max_age_s']:.0f} s); "
                             "re-measure before use"])
        elif self.inventory is not None:
            link = self.link_status(sensor)
            if link == CONNECTED:
                s.update(status=CONNECTED, connection=CONNECTED,
                         failure_reasons=["Device present in OS inventory; data stream not verified"])
            elif link == "NOT_DETECTED":
                s.update(status=UNAVAILABLE, connection="NOT_DETECTED",
                         failure_reasons=[f"Not found in OS inventory ({self.uwb_link() if sensor == 'uwb' else 'no driver/device node'})"])
        return s

    def fresh(self, sensor):
        s = self.current(sensor)
        return s if s["valid"] else None

    def uwb_link(self):
        return uwb_link(self.inventory) if self.inventory is not None else None

    def link_status(self, sensor):
        inv = self.inventory or {}
        if sensor == "camera":
            ok = any(c.get("driver") == "ov5647" for c in inv.get("registered_i2c_clients", [])) and \
                any(k.startswith("unicam") for k in inv.get("video_interfaces", {}))
            return CONNECTED if ok else "NOT_DETECTED"
        if sensor == "uwb":
            link = self.uwb_link()
            return CONNECTED if link == "JLINK_CANDIDATE" else "NOT_DETECTED" if link == "NO_USB_DEVICE" else "UNKNOWN"
        # MPU6500 has no kernel driver; only the bus is visible passively.
        return "BUS_PRESENT" if "i2c-1" in inv.get("i2c_nodes", []) else "NOT_DETECTED"

    def inventory_age(self):
        return None if self.inventory_mono is None else self.clock() - self.inventory_mono

    def update_inventory(self, inventory):
        """Store passive inventory; return hardware change events and invalidate lost devices."""
        before = self.inventory
        before_links = {s: self.link_status(s) for s in SENSORS} if before is not None else None
        before_uwb = self.uwb_link()
        self.inventory, self.inventory_mono, self.inventory_utc = inventory, self.clock(), utc()
        if before is None:
            return []
        events = []
        usb = lambda inv: {f"{u.get('vendor')}:{u.get('product_id')} {u.get('product') or ''}".strip()
                           for u in inv.get("usb", [])}
        for name in sorted(usb(inventory) - usb(before)):
            events.append({"kind": "USB_ADDED", "device": name})
        for name in sorted(usb(before) - usb(inventory)):
            events.append({"kind": "USB_REMOVED", "device": name})
        if self.uwb_link() != before_uwb:
            events.append({"kind": "UWB_LINK_CHANGED", "sensor": "uwb", "before": before_uwb, "after": self.uwb_link()})
        for sensor in SENSORS:
            after = self.link_status(sensor)
            if before_links[sensor] != after:
                if sensor != "uwb":
                    events.append({"kind": "LINK_CHANGED", "sensor": sensor, "before": before_links[sensor], "after": after})
                if after != CONNECTED and self.states[sensor]["measured_mono"] is not None:
                    # A measurement taken before a disconnect is no longer current evidence.
                    s = blank(sensor)
                    s.update(status=UNAVAILABLE, connection=after, measured_utc=utc(),
                             measured_mono=self.clock(), raw_status="DISCONNECTED",
                             provenance={"source": "OS INVENTORY", "tool": "inventory_watch"},
                             failure_reasons=[f"Device disappeared from OS inventory at {self.inventory_utc}"])
                    self.states[sensor] = s
                    events.append({"kind": "MEASUREMENT_INVALIDATED", "sensor": sensor})
                elif after == CONNECTED and self.states[sensor].get("raw_status") == "DISCONNECTED":
                    self.states[sensor] = blank(sensor)  # reconnected: needs a new measurement
        return events

    def snapshot(self):
        return {s: self.current(s) for s in SENSORS}


def capabilities(board, layout_present=False):
    """System capabilities derived only from fresh, valid live measurements."""
    cam, imu, uwb = (board.fresh(s) for s in SENSORS)
    level = (uwb or {}).get("quality", {}).get("level")
    caps = {
        "frame_capture": (bool(cam), "OV5647 frame verified" if cam else "No fresh camera frame"),
        "occlusion_detection": (bool(cam) and cam["status"] == OPERATIONAL, "Needs a normal fresh frame as reference"),
        "motion_detection": (bool(imu), "MPU6500 samples verified" if imu else "No fresh IMU samples"),
        "tilt_from_gravity": (bool(imu) and imu["status"] == OPERATIONAL, "Needs fresh, unclipped IMU samples"),
        "uwb_packet_stream": (level in UWB_LEVELS[5:], f"UWB level {level or 'not measured'}"),
        "uwb_ranging": (level in ("INSUFFICIENT_ANCHORS", "RANGING_AVAILABLE"), f"UWB level {level or 'not measured'}"),
    }
    blockers = [] if level == "RANGING_AVAILABLE" else [f"UWB ranging from >= {MIN_ANCHORS_2D} anchors not available ({level or 'not measured'})"]
    if not layout_present:
        blockers.append("No surveyed anchor layout (anchor_layout.json) in ~/physical_ai")
    blockers.append("No validated position solver in this build")
    caps["absolute_position"] = (False, "; ".join(blockers))
    return {k: {"available": a, "evidence": e} for k, (a, e) in caps.items()}
