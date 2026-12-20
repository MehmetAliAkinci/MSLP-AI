"""Read-only bridge to the existing RAPTOR session and its offline engine."""
import json
import re
from pathlib import Path
import sys

SESSION = "Demo1_r1_20261215_001718"
ROOT = Path.home()/"raptor/fusion_root"
TASKS = {
    "motion": "Recorded stationary state and accepted ZUPT / ZARU updates",
    "uwb": "Recorded UWB fix availability, dropouts and final status",
    "fusion": "Recorded fused tag position and filter updates",
    "summary": "Overall end-of-session report combining motion, UWB and fusion",
    "unsupported": "Any other operation, live data, edits or device commands",
}


def records(path):
    with path.open(encoding="utf8") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def session_dir(root):
    path = root/"fusion/data/sessions"/SESSION
    if not path.is_dir():
        raise FileNotFoundError(f"Demo1 session missing: {path}")
    return path


def replay(root):
    # Executed in a separate interpreter with bytecode writing disabled.
    sys.dont_write_bytecode = True
    path = session_dir(root)
    sys.path.insert(0,str(root.resolve()))
    from fusion.uwb_ins.engine import UwbInsEngine
    from fusion.uwb_ins.config import UwbInsConfig
    from localization.coordinate_system import load_config
    events = records(path/"inputs.jsonl")
    first = next(events)
    init = first["value"]["init"]
    if first.get("name")!="session_begin" or init["mode"]!="manual":
        raise ValueError("Expected Demo1 manual initial pose")
    start = dict(source="manual",x=init["x0_m"],y=init["y0_m"],yaw_deg=init["yaw0_deg"])
    cfg = UwbInsConfig().with_set(["mode=fused","inertial.profile=B","inertial.algorithm=S3_nhc_zupt_zaru"])
    last = {}
    def accept(row):
        if row.get("type")=="estimate":
            last.clear()
            last.update(row)
    engine = UwbInsEngine(cfg, load_config(path/"arena.yaml"), start, emit=accept)
    engine.submit(first)
    for event in events:
        engine.submit(event)
    engine.finish()
    summary = engine.summary()
    return {"source":"offline recomputation","profile":"B","failed":summary.get("failed"),
            "inputs":summary["counts"], **extract(last,summary["filter_counts"])}


def extract(last,counts):
    motion = last.get("motion") or {}
    updates = motion.get("counts") or {}
    valid = last.get("status") in ("VALID","DEGRADED")
    return {"motion":{"algorithm":last.get("algorithm"),"stationary_at_end":motion.get("stationary"),
                      "stationary_s":motion.get("stationary_s"),
                      "zupt_accepted":updates.get("zupt_accepted"),"zaru_accepted":updates.get("zaru_accepted")},
            "fusion":{"status":last.get("status"),"t_s":last.get("t_s"),
                      "tag_x_m":last.get("tag_x") if valid else None,"tag_y_m":last.get("tag_y") if valid else None,
                      "uwb_updates":counts.get("uwb_updates"),"resets":counts.get("resets")}}


def recorded(root):
    last, counts, statuses = {}, {}, {}
    uwb = {}
    last_xy_ns = None
    for row in records(session_dir(root)/"outputs.jsonl"):
        if row.get("kind")=="uwb_ins" and row.get("engine")=="fused" and row.get("type")=="estimate":
            last = row
        elif row.get("kind")=="estimate" and row.get("source")=="uwb":
            uwb = row
            final = row["status"]
            if final in ("FIX","DEGRADED") and row.get("x_m") is not None and row.get("y_m") is not None:
                last_xy_ns = row.get("t_ns")
            statuses[final] = statuses.get(final,0)+1
        elif row.get("kind")=="summary":
            counts = row.get("uwb_ins",{}).get("fused",{}).get("filter_counts",{})
    def seconds_since(t):
        end = last.get("t_ns")
        if isinstance(t,int) and isinstance(end,int):
            return round((end-t)/1e9,4)
    return {"source":"recorded Demo1, not live", "uwb":{"status_counts":statuses,"final_status":uwb.get("status"),
            "reason":uwb.get("reason"),"anchors_used":uwb.get("anchors_used"),
            "fusion_minus_uwb_s":seconds_since(uwb.get("t_ns")),
            "fusion_minus_last_uwb_xy_s":seconds_since(last_xy_ns)},
            **extract(last,counts)}


def summary(report):
    motion, uwb, fusion = (report[k] for k in ("motion","uwb","fusion"))
    state = {True:"stationary",False:"not stationary"}.get(motion.get("stationary_at_end"),"unknown")
    lines = ["Demo1 | Recorded end state", f"Motion was {state}."]
    if state=="stationary" and motion.get("stationary_s") is not None:
        lines.append(f"Stationary duration was {motion['stationary_s']:.2f} s.")
    lines.append(f"Final UWB status was {uwb.get('final_status') or 'unknown'}.")
    if uwb.get("final_status")=="NO_FIX" and (uwb.get("reason") or "").startswith("fewer_than_3_usable_anchors"):
        lines.append(f"Fewer than three anchors were usable. Anchors used: {uwb.get('anchors_used')}.")
    lines.append(f"Final fusion status was {fusion.get('status') or 'unknown'}.")
    x,y = fusion.get("tag_x_m"),fusion.get("tag_y_m")
    if x is not None and y is not None:
        lines.append(f"Estimated tag position was X={x:.4f} m, Y={y:.4f} m.")
    age = uwb.get("fusion_minus_last_uwb_xy_s")
    if age is not None and age>=0:
        lines.append(f"Last UWB coordinates preceded the final fusion estimate by {age:.2f} s.")
    lines.append("These reports cannot confirm position accuracy.")
    return "\n".join(lines)


_MOTION_QUERY = re.compile(
    r"was\s+(?:(?:the\s+)?(?:robot|vehicle|rover)|it)\s+"
    r"(?:stationary|moving|still|stopped|at rest)"
    r"(?:\s+at the end(?: of (?:the )?(?:recording|log|session|run))?"
    r"|\s+when (?:the )?(?:recording|session|run) ended)?\s*\??",
    re.IGNORECASE,
)


def interact(report, prompt, choose, guard):
    schema = {"type":"object","properties":{"intent":{"type":"string","enum":list(TASKS)}},
              "required":["intent"],"additionalProperties":False}
    print("Demo1 | RECORDED DATA ONLY | Ask in English or use /summary /motion /uwb /fusion. q exits.",flush=True)
    while True:
        question = prompt("RAPTOR > ").strip()
        if not question or question.lower() in ("q","exit","quit"):
            return True
        if len(question)>180:
            print("Maximum question length: 180 characters.")
            continue
        if question.startswith("/"):
            raw = question[1:]
            source = "manual"
        elif _MOTION_QUERY.fullmatch(question):
            raw = "motion"
            source = "rule"
        else:
            raw = choose("Choose a read-only report for this archived session. "+json.dumps(TASKS),question,schema)
            source = "Qwen"
        tool = guard(question,raw) if raw in TASKS else "unsupported"
        print(json.dumps({"selector":source,"raw":raw,"tool":tool}),flush=True)
        if tool=="unsupported":
            print("Only archived reports are available. Try /summary.")
            continue
        if tool=="summary":
            print(summary(report),flush=True)
            continue
        result = {tool:report[tool]}
        if tool=="motion":
            stationary = report[tool].get("stationary_at_end")
            state = {True:"stationary", False:"not stationary"}.get(stationary,"unknown")
            print(f"Demo1 | Recorded motion state at the end: {state}.",flush=True)
        if tool in ("uwb","fusion"):
            result["final_uwb_status"] = report["uwb"]["final_status"]
            result["final_fusion_status"] = report["fusion"]["status"]
        print(json.dumps(result,indent=2),flush=True)


if __name__=="__main__":
    report = replay(ROOT) if "--recompute" in sys.argv else recorded(ROOT)
    print(json.dumps(report,indent=2,allow_nan=False))
    if report.get("failed"):
        raise SystemExit(1)
