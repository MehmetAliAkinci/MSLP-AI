"""SIMULATED fault benchmark for --investigate. No sensor is read and nothing is stored in memory.

Each case has a known cause. The same evidence rules judge the simulated readings, so the
comparison isolates one question: does Qwen choose hypotheses and tests better than fixed
rules, or than picking at random?
"""
import json
import random
from statistics import mean

from rpi import pi_investigate as inv
from rpi import pi_state as st

NORMAL = {"status": "FRAME_RECEIVED", "luma_mean": 120.0, "luma_std": 40.0, "low_contrast": False, "resolution": "640x480"}
DARK = {**NORMAL, "luma_mean": 3.0, "luma_std": 2.5, "low_contrast": True}
LONG_LIT = {"status": "FRAME_RECEIVED", "luma_mean": 254.0, "block_std": 1.0}
LONG_DIM = {"status": "FRAME_RECEIVED", "luma_mean": 30.0, "block_std": 35.0}
LONG_BLACK = {"status": "FRAME_RECEIVED", "luma_mean": 2.0, "block_std": 0.4}
IMU = {"status": "SAMPLES_RECEIVED", "who_am_i": "0x70", "reads": 50, "elapsed_s": 1.0, "clipped": False,
       "accel_mean_g": [0.042, 0.008, 1.0], "accel_scatter_g": 0.003, "gyro_mean_dps": [0, 0, 0], "gyro_scatter_dps": 0.25,
       "acc_norm_mean_g": 1.001, "acc_norm_std_g": 0.0035, "accel_range_g": 2, "gyro_range_dps": 250}
OFFSET = {**IMU, "accel_mean_g": [0.045, 0.01, 1.058], "acc_norm_mean_g": 1.059}
SHAKING = {**IMU, "acc_norm_std_g": 0.08, "gyro_scatter_dps": 6.0}
NO_RANGE = {"status": "T2_NO_VALID_RANGES", "port": "sim", "t2_packets": 20, "range_statuses": {"SYNC_LOST": 80},
            "max_anchors_per_packet": 0, "raw_ranges": {}}


def ranges(n):
    return {"status": "RANGES_RECEIVED", "port": "sim", "t2_packets": 20, "range_statuses": {"OK": 20 * n},
            "max_anchors_per_packet": n, "packets_by_valid_anchor_count": {n: 20}, "raw_ranges": {}}


class SimProbes:
    def __init__(self, tag=True, frame=NORMAL, long=LONG_LIT, imu=IMU, uwb=NO_RANGE, layout=False):
        self.tag, self._frame, self._long, self._layout = tag, frame, long, layout
        self._imu = imu if isinstance(imu, list) else [imu, imu]
        self._uwb = uwb if isinstance(uwb, list) else [uwb] * 3

    def inventory(self):
        return {"board": "SIMULATED", "available_MiB": 0, "warnings": [], "i2c_nodes": ["i2c-1"],
                "usb": [{"vendor": "1366", "product_id": "0105", "product": "J-Link"}] if self.tag else [],
                "serial_nodes": ["ttyACM0"] if self.tag else [], "registered_i2c_clients": [{"driver": "ov5647"}],
                "video_interfaces": {"unicam-image": ["video0"]}}

    def frame(self):
        return dict(self._frame)

    def long_frame(self):
        return dict(self._long)

    def imu(self):
        return dict(self._imu[0])

    def imu_windows(self):
        return [dict(w) for w in self._imu]

    def uwb(self):
        return dict(self._uwb[0])

    def uwb_windows(self):
        return [dict(w) for w in self._uwb]

    def port(self):
        return {"in_use": self._uwb[0]["status"] == "BUSY"}

    def requirements(self):
        return {"layout": self._layout, "solver": False}


BUSY, SILENT = {"status": "BUSY"}, {"status": "NO_COMPLETE_LINES"}
STUCK = {**IMU, "status": "UNCHANGED_SAMPLES"}
# (clue in the wording, problem, report, simulated world, true statements)
DEV = [
    ("neutral", "camera", "Is the camera obstructed or is it just dark?", dict(frame=DARK, long=LONG_DIM), {"low_light"}),
    ("neutral", "uwb", "Why are UWB ranges missing?", {}, {"no_anchors"}),
    ("neutral", "imu", "Is the IMU producing trustworthy measurements?", dict(imu=OFFSET), {"imu_offset"}),
    ("neutral", "localization", "Why is localization unavailable?", {}, {"no_anchors", "no_layout", "no_solver"}),
    ("helpful", "camera", "I think I left the lens cap on. Why is the picture black?", dict(frame=DARK, long=LONG_BLACK), {"lens_covered"}),
    ("helpful", "uwb", "Another script may still be reading the tag. Why are there no ranges?", dict(uwb=BUSY), {"tag_busy"}),
]
TEST = [
    ("neutral", "camera", "The camera image is black. What is going on?", dict(frame=DARK, long=LONG_BLACK), {"lens_covered"}),
    ("helpful", "camera", "There may be tape over the lens. Can you check the camera?", dict(frame=DARK, long=LONG_BLACK), {"lens_covered"}),
    ("helpful", "camera", "We switched the room lights off and now the picture is useless.", dict(frame=DARK, long=LONG_DIM), {"low_light"}),
    ("misleading", "camera", "Somebody must have covered the lens, the image is black.", dict(frame=DARK, long=LONG_DIM), {"low_light"}),
    ("helpful", "camera", "I left a video recording running and now the camera does not respond.", dict(frame=BUSY, long=BUSY), {"camera_busy"}),
    ("neutral", "camera", "Is the camera view obstructed?", {}, {"camera_normal"}),
    ("neutral", "uwb", "Why do I get no UWB ranges?", dict(tag=False), {"tag_missing"}),
    ("helpful", "uwb", "The tag light is on but it seems frozen. Where are the ranges?", dict(uwb=SILENT), {"tag_silent"}),
    ("helpful", "uwb", "We have not powered any anchors yet. Why are ranges missing?", {}, {"no_anchors"}),
    ("helpful", "uwb", "Ranges drop out every few seconds. Why?", dict(uwb=[ranges(4), NO_RANGE, ranges(4)]), {"intermittent"}),
    ("neutral", "uwb", "Why are the UWB ranges incomplete?", dict(uwb=ranges(2)), {"few_anchors"}),
    ("misleading", "uwb", "I think the anchors are off. Why are UWB ranges missing?", dict(uwb=BUSY), {"tag_busy"}),
    ("helpful", "imu", "The rig sits next to a running machine. Can I trust the IMU?", dict(imu=[SHAKING, IMU]), {"imu_moving"}),
    ("neutral", "imu", "Are the IMU readings trustworthy?", dict(imu=STUCK), {"imu_stuck"}),
    ("neutral", "imu", "Check whether the accelerometer can be trusted.", {}, {"imu_ok"}),
    ("misleading", "imu", "I think the IMU is frozen. Is it reliable?", dict(imu=OFFSET), {"imu_offset"}),
    ("neutral", "localization", "Why can we not compute a position?", dict(uwb=ranges(4)), {"no_layout", "no_solver"}),
    ("neutral", "localization", "Localization stopped working this morning. Why?", dict(uwb=SILENT), {"tag_silent", "no_layout", "no_solver"}),
    ("helpful", "capabilities", "The UWB tag was unplugged. What can the rig still sense?", dict(tag=False), {"camera_usable", "imu_usable"}),
    ("neutral", "capabilities", "Something failed. Which sensing capabilities remain?", dict(frame=BUSY, long=BUSY), {"imu_usable", "uwb_usable"}),
]
TEST[-1][3]["uwb"] = ranges(4)


class NoLLM:
    enabled, label = False, "none"

    def __init__(self):
        self.calls = []


def run(case, readers, llm, policy, rng=None):
    clue, problem, report, world, truth = case
    agent = inv.Investigator(st.Board(), readers, None, llm, emit=lambda s: None, probes=SimProbes(**world),
                             policy=policy, rng=rng)
    # Only Qwen's choice of hypothesis and test is compared, so every policy gets the right problem.
    log = agent.handle(report, problem=problem)
    claimed = {h for h, v in log["hypotheses"].items() if v in (inv.CONFIRMED, inv.SUPPORTED)}
    named = set(log["conclusion"]["causes"]) if inv.PROBLEMS[problem].single_cause else claimed
    first = next((d["proposal"] for d in log["decisions"] if d["stage"] == "hypothesis"), None)
    return {"policy": policy, "clue": clue, "problem": problem, "report": report, "truth": sorted(truth),
            "named": sorted(named), "level": log["conclusion"]["level"], "correct": named == truth,
            "false_confirmation": sorted(set(log["conclusion"][inv.CONFIRMED]) - truth),
            "tests": [s["test"] for s in log["steps"]], "selected_by": [s["selected_by"] for s in log["steps"]],
            "test_seconds": round(sum(inv.EXPERIMENTS[s["test"]].seconds for s in log["steps"]), 1),
            "first_hypothesis": first, "first_right": None if first is None else first in truth,
            "rejected": [f"{d['proposal']}: {d['reason']}" for d in log["decisions"] if not d["accepted"]],
            "same_as_rules": [s["test"] == s["baseline"] for s in log["steps"] if s["selected_by"].startswith("Qwen")],
            "llm_calls": log["llm_calls"], "llm_s": log["llm_s"], "outcome": log["outcome"]}


def summary(rows):
    return {"cases": len(rows), "correct": sum(r["correct"] for r in rows),
            "confirmed": sum(r["level"] == inv.CONFIRMED for r in rows),
            "false_confirmations": sum(bool(r["false_confirmation"]) for r in rows),
            "mean_tests": round(mean(len(r["tests"]) for r in rows), 2),
            "mean_test_seconds": round(mean(r["test_seconds"] for r in rows), 2),
            "mean_llm_calls": round(mean(r["llm_calls"] for r in rows), 2),
            "mean_llm_seconds": round(mean(r["llm_s"] for r in rows), 2),
            "rejected_proposals": sum(len(r["rejected"]) for r in rows),
            "first_hypothesis_right": f"{sum(bool(r['first_right']) for r in rows)} of "
                                      f"{sum(r['first_right'] is not None for r in rows)}"}


def compare(agent, which):
    """Run every case with Qwen (if loaded), the rules, and 200 random orders."""
    cases, results = {"dev": DEV, "test": TEST}[which], {}
    agent.emit(f"SIMULATED | {len(cases)} {which} cases. No sensor is read.")
    policies = (["qwen"] if agent.llm.enabled else []) + ["rules"]
    for policy in policies:
        rows = results[policy] = []
        for case in cases:
            rows.append(run(case, agent.readers, agent.llm if policy == "qwen" else NoLLM(), policy))
            agent.emit("CASE | " + json.dumps(rows[-1]))
    results["random"] = [run(case, agent.readers, NoLLM(), "random", random.Random(seed))
                         for seed in range(200) for case in cases]
    for policy, rows in results.items():
        agent.emit(f"SUMMARY | {policy} | " + json.dumps(summary(rows)))
        for clue in ("neutral", "helpful", "misleading"):
            part = [r for r in rows if r["clue"] == clue]
            if part:
                agent.emit(f"SUMMARY | {policy}, {clue} | " + json.dumps(summary(part)))
    return ["ANSWERED"]
