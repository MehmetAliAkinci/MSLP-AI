"""Read Linux device metadata without opening device nodes or probing buses."""
import json
from pathlib import Path
import re


def inventory(root=Path("/")):
    warnings = []

    def read(file, optional=False):
        try:
            data = file.read_text(encoding="utf8", errors="replace")
            return " ".join(data.strip("\x00\n").split())[:120]
        except OSError as exc:
            if not optional or not isinstance(exc, FileNotFoundError):
                warnings.append(f"{file}: {exc.strerror}")
            return None

    def entries(directory, pattern, optional=False):
        try:
            return sorted(p for p in (root/directory).iterdir()
                          if re.fullmatch(pattern, p.name))
        except OSError as exc:
            if not optional or not isinstance(exc, FileNotFoundError):
                warnings.append(f"{directory}: {exc.strerror}")
            return []

    usb = []
    for node in entries("sys/bus/usb/devices", r"\d+-[\d.]+"):
        usb.append(dict(port=node.name, vendor=read(node/"idVendor"),
                        product_id=read(node/"idProduct"), product=read(node/"product", True)))
    clients = []
    for node in entries("sys/bus/i2c/devices", r"\d+-[0-9a-fA-F]{4}"):
        driver = node/"driver"
        clients.append(dict(address=node.name, name=read(node/"name"),
                            driver=driver.resolve().name if driver.is_symlink() else None))
    video = {}
    for node in entries("sys/class/video4linux", r"(video|v4l-subdev)\d+", True):
        video.setdefault(read(node/"name") or "unknown", []).append(node.name)
    mem = (root/"proc/meminfo").read_text().splitlines()
    return {
        "board": read(root/"proc/device-tree/model"),
        "available_MiB": next((int(x.split()[1])//1024 for x in mem if x.startswith("MemAvailable:")), None),
        "usb": usb,
        "serial_nodes": [p.name for p in entries("dev",r"tty(ACM|USB|AMA|S)\d+|serial\d+")],
        "i2c_nodes": [p.name for p in entries("dev",r"i2c-\d+")],
        "registered_i2c_clients": clients,
        "video_interfaces": video,
        "network_interfaces": [p.name for p in entries("sys/class/net",r".+") if p.name != "lo"],
        "warnings": warnings,
        "scope": "OS metadata only. Empty lists do not prove absence. Sensor identities and data streams are unverified.",
    }


def evidence(data):
    clients = data["registered_i2c_clients"]
    video = data["video_interfaces"]
    sensors = ("ov5647", "imx219", "imx477", "imx708")
    cameras = [c["driver"] for c in clients if c["driver"] in sensors
               and any(v.startswith(c["driver"]+" ") for v in video)]
    return {
        "camera_drivers": cameras,
        "unicam_nodes": video.get("unicam-image", []),
        "usb_serial_nodes": [n for n in data["serial_nodes"] if n.startswith(("ttyUSB","ttyACM"))],
        "imu_driver_candidates": [c["driver"] for c in clients if c["driver"] and
                                  c["driver"].startswith(("mpu", "inv_mpu", "lsm9", "icm"))],
        "i2c_bus_count": len(data["i2c_nodes"]),
        "inventory_warnings": len(data["warnings"]),
        "streams_tested": False,
    }


def recommend(facts, choose):
    options = {"check_connections": "Review hardware connections and sensor configuration."}
    if facts["camera_drivers"] and facts["unicam_nodes"]:
        options["check_frame"] = "Test one camera frame when the camera is idle."
    if facts["usb_serial_nodes"]:
        options["identify_serial"] = "Identify USB serial hardware before assuming UWB."
    if facts["imu_driver_candidates"]:
        options["verify_imu"] = "Verify the candidate IMU and its data stream."
    if len(options) == 1:
        return {"source":"Python", "proposal":options["check_connections"]}
    schema = {"type":"object","properties":{"intent":{"type":"string","enum":list(options)}},
              "required":["intent"],"additionalProperties":False}
    # Only derived flags and counts go to the model, never arbitrary USB names.
    flags = {key:len(value) if isinstance(value,list) else value for key,value in facts.items()}
    decision = choose("Select one suggested next check for a sensor demo. Prioritize a "
                      "detected camera with a capture node, then serial or IMU candidates. "
                      "Use check_connections only if no specific test applies. "+json.dumps(options),
                      json.dumps(flags),schema)
    if decision not in options:
        raise ValueError("Unknown diagnostic proposal")
    return {"source":"Qwen", "choice":decision, "proposal":options[decision]}


def assess(pid):
    from rpi.pi_agent import constrained_choice
    facts = evidence(inventory())
    print(json.dumps(facts, indent=2))
    print(json.dumps(recommend(facts, constrained_choice), indent=2))
    print("Recommendation only. No sensor opened. No live position verified.")
    return True


if __name__ == "__main__":
    print(json.dumps(inventory(), indent=2, ensure_ascii=True))
