"""Bounded hardware diagnostics. No sensor configuration or actuator commands."""
import json
import time
import subprocess
from datetime import datetime, timezone

from rpi.pi_live import scan, system_check


def measure():
    data = scan()
    if data["usb"]=="JLINK_CANDIDATE":
        uwb = system_check("pi_uwb.py")
    else:
        uwb = {"status":"NO_JLINK_CANDIDATE"}
    data["uwb"] = uwb
    data["uwb_stream"] = uwb["status"]
    return data


def evaluate(row):
    camera, imu, uwb = (row[k] for k in ("camera","imu","uwb"))
    return {
        "camera": "LOW_CONTRAST" if camera.get("low_contrast") else camera["status"],
        "imu": "CLIPPED" if imu.get("clipped") else imu["status"],
        "uwb": uwb["status"],
    }


def aggregate(rows):
    states = [evaluate(row) for row in rows]
    counts = {name:sum(s[name]==ok for s in states) for name,ok in
              (("camera","FRAME_RECEIVED"),("imu","SAMPLES_RECEIVED"),("uwb","RANGES_RECEIVED"))}
    return dict(scans=len(rows),passing_scans=counts,
                t2_packets=sum(r["uwb"].get("t2_packets",0) for r in rows),
                last=states[-1],position="NOT_COMPUTED",
                result="ALL_CHECKS_PASSED" if min(counts.values())==len(rows) else "REVIEW_REQUIRED")


def propose(summary,choose):
    choices = {"camera":"Review illumination and camera availability.",
               "imu":"Check MPU6500 availability and sample quality.",
               "uwb":"Check the T2 connection and packet stream."}
    if summary["last"]["uwb"]=="T2_NO_VALID_RANGES":
        choices["uwb"]="T2 sent packets. Check anchor power and radio visibility."
    weak = [k for k,n in summary["passing_scans"].items() if n<summary["scans"]]
    if weak:
        choices = {k:choices[k] for k in weak}
    else:
        choices = {"motion":"Test rotation with --imu-motion.",
                   "cover":"Test reversible contrast changes with --cover-test.",
                   "range":"Compare raw ranges against measured antenna separations."}
    if len(choices)==1:
        return dict(source="rule",advice=next(iter(choices.values())))
    schema = {"type":"object","properties":{"intent":{"type":"string","enum":list(choices)}},
              "required":["intent"],"additionalProperties":False}
    key = choose("Suggest one follow-up for the sensor checks. "+json.dumps(choices),
                 json.dumps(summary),schema)
    return dict(source="Qwen",advice=choices[key])


def run(emit,read=measure,pause=time.sleep):
    rows = []
    for index in range(3):
        if index:
            pause(2)
        row = read()
        rows.append(row)
        emit({"round":index+1,**row})
    summary = aggregate(rows)
    emit({"summary":summary})
    return summary


def session(path,load_model,choose):
    with path.open("x",encoding="utf8") as log:
        def emit(event):
            line = json.dumps(dict(utc=datetime.now(timezone.utc).isoformat(),**event))
            print(line,file=log,flush=True)
            print(line,flush=True)
        summary = run(emit)
        def review(select):
            advice = propose(summary,select)
            emit(advice)
            return True
        try:
            if sum(n<summary["scans"] for n in summary["passing_scans"].values())==1:
                review(None)
            else:
                load_model(lambda pid: review(choose))
        except (OSError,ValueError,RuntimeError,KeyError,TypeError,SystemExit,subprocess.SubprocessError) as exc:
            emit(dict(source="Qwen",status="ADVICE_UNAVAILABLE",detail=str(exc)[:200]))
        emit({"finished":True,"result":summary["result"]})
