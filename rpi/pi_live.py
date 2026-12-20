"""On-demand Pi snapshots. No archived inputs or serial port access."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys

from rpi import pi_camera
from rpi import pi_inventory


def system_check(script, run=None):
    run = run or subprocess.run
    # smbus is installed for the Pi system interpreter, outside the model venv.
    try:
        proc = run([sys._base_executable, "-I", "-B",
                               str(Path(__file__).with_name(script))],
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=8)
        data = json.loads(proc.stdout)
        if isinstance(data,dict) and "status" in data:
            return data
    except subprocess.TimeoutExpired:
        return {"status":"TIMEOUT"}
    except (OSError,ValueError):
        pass
    return {"status":"CHECK_FAILED"}


def read_imu():
    return system_check("pi_imu.py")


def scan(inventory=pi_inventory.inventory, camera=pi_camera.check, imu=read_imu):
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        devices = inventory()
        ports = pi_inventory.evidence(devices)["usb_serial_nodes"]
        jlink = any((d["vendor"],d["product_id"])==("1366","0105") for d in devices["usb"])
        usb = "JLINK_CANDIDATE" if jlink else "UNIDENTIFIED_SERIAL" if ports else (
            "UNKNOWN" if devices["warnings"] else "NO_USB_SERIAL_DETECTED")
    except OSError:
        ports, usb = [], "UNKNOWN"
    frame, samples = camera(), imu()
    return {"source":"LIVE SNAPSHOT","started_utc":started,
            "camera":{k:frame[k] for k in ("status","sensor","luma_mean","luma_std","low_contrast") if k in frame},
            "imu":{k:samples[k] for k in ("status","sensor","reads","distinct_samples","elapsed_s","clipped") if k in samples},
            "usb":usb,"serial_nodes":ports,"uwb_stream":"NOT_TESTED","position":"NOT_VERIFIED"}


def options(snapshot):
    camera, imu = snapshot["camera"], snapshot["imu"]
    choices = {}
    if camera["status"]!="FRAME_RECEIVED":
        choices["check_camera"]="Check camera availability and retry when idle."
    elif camera.get("low_contrast"):
        choices["check_light"]="Check lighting and lens visibility before rescanning."
    else:
        choices["cover_test"]="Run --cover-test to verify a reversible change in contrast."
    if imu["status"]=="SAMPLES_RECEIVED" and not imu.get("clipped"):
        choices["motion_test"]="Run --imu-motion to test rotation and tilt."
    else:
        choices["check_imu"]="Review the IMU status and retry when idle and still."
    if snapshot["usb"]=="NO_USB_SERIAL_DETECTED":
        choices["check_tag"]="If UWB is needed, check the tag USB connection and rescan."
    else:
        choices["verify_usb"]="Check USB device identity before assuming UWB availability."
    return choices


def advise(snapshot,choose):
    choices = options(snapshot)
    schema = {"type":"object","properties":{"intent":{"type":"string","enum":list(choices)}},
              "required":["intent"],"additionalProperties":False}
    facts = {k:snapshot[k] for k in ("camera","imu","usb")}
    try:
        key = choose("Recommend one next diagnostic for the live sensors. Prioritize failed checks. "
                     +json.dumps(choices),json.dumps(facts),schema)
        if key in choices:
            return "Qwen suggestion only | "+choices[key]
    except (OSError,ValueError,KeyError,TypeError):
        pass
    return "Qwen suggestion unavailable. Measurements are shown above."


def interact(prompt,choose,measure=scan):
    previous = None
    print("LIVE | One frame, IMU samples and passive USB inventory per scan. No serial reads.",flush=True)
    while True:
        current = measure()
        print(json.dumps(current,indent=2),flush=True)
        state = {"camera":current["camera"]["status"],"low_contrast":current["camera"].get("low_contrast"),
                 "imu":current["imu"]["status"],"clipped":current["imu"].get("clipped"),
                 "usb":current["usb"],"serial_nodes":current["serial_nodes"]}
        if previous is not None:
            changes = {k:[previous[k],v] for k,v in state.items() if previous[k]!=v}
            print("Status changes | "+json.dumps(changes),flush=True)
        previous = state
        print(advise(current,choose),flush=True)
        if prompt("LIVE | Enter to scan again, q to exit:").strip():
            return True
