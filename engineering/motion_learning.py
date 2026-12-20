"""Synthetic, read-only wheel strategy experiment. No motor or device interface."""
import argparse
from contextlib import closing
import hashlib
import json
import math
from pathlib import Path
import sqlite3

from .motion import advance, demo, replay

METHODS = ("short_arc", "target_arc", "reestimate")
METHOD_DESCRIPTIONS = {
    "short_arc": "Make one short arc of 0.5 rad.",
    "target_arc": "Aim the arc endpoint toward the target once.",
    "reestimate": "Take small steps and recalculate the remaining heading.",
}
TOL = .025
TRACK = .4
RADIUS = TRACK / 2
MAX_ANGLE = math.pi


def observe(record):
    """Stop at the first confirmed discrepancy. Never consume subsequent recovery."""
    for i, sample in enumerate(record["samples"], 1):
        event = replay(dict(record, samples=record["samples"][:i]))["trace"][-1]
        if event["alert"]:
            side = event["suspect"]
            # Reject evidence of a rolling passive wheel for this locked-wheel model.
            if abs(sample[side + "_m_s"]) > .005 or event["pose"] is None:
                return None
            return {"side": side, "yaw_sign": 1 if sample["gyro_rad_s"] > 0 else -1,
                    "available": sorted(set(event["quality"]) - set(event["flags"])),
                    "track_m": record["track_m"]}
    return None


def target(angle, sign):
    return [RADIUS * math.sin(angle), sign * RADIUS * (1 - math.cos(angle))]


def angle_to(goal, sign):
    return min(MAX_ANGLE, max(0., math.atan2(goal[0], RADIUS - sign * goal[1])))


def trial(method, sign, goal, response):
    """Reset each simulated attempt to the alert frame, with the same actuator response."""
    desired = angle_to(goal, sign)
    pose = [0., 0., 0.]
    requested = 0.
    for _ in range(12 if method == "reestimate" else 1):
        remaining = desired - abs(pose[2])
        step = {"short_arc": .5, "target_arc": desired, "reestimate": min(.3, remaining)}[method]
        step = min(step, MAX_ANGLE - requested)
        if step <= 1e-9:
            break
        requested += step
        left, right = (0., .2) if sign > 0 else (.2, 0.)
        pose = advance(pose, left * response, right * response, TRACK, step / .5)
        if math.dist(pose[:2], goal) <= TOL:
            break
    distance = math.dist(pose[:2], goal)
    violation = abs(pose[2]) > MAX_ANGLE + 1e-9
    hit = distance <= TOL and not violation
    reward = 0. if violation else 1. if hit else .5 * max(0., 1 - distance / math.hypot(*goal))
    return dict(method=method, reached=hit, distance_m=round(distance, 6), angle=abs(pose[2]),
                violation=violation, reward=round(reward, 6), simulated_s=round(requested / .5, 4))


def hint(router, observation, goal):
    if router is None:
        return None, "offline"
    schema = {"type": "object", "properties": {"strategy": {"type": "string", "enum": list(METHODS)}},
              "required": ["strategy"], "additionalProperties": False}
    messages = [{"role": "system", "content": "Suggest one simulated arc strategy. short_arc turns 0.5 rad, "
                 "target_arc aims once, reestimate uses repeated observations. Return JSON only."},
                {"role": "user", "content": json.dumps(dict(observation=observation, goal_m=goal))}]
    reply, provider, _, _ = router.ask("motion_hint", messages, schema, 32)
    value = reply.get("strategy") if isinstance(reply, dict) else None
    return (value, provider) if value in METHODS else (None, "rules")


def run_order(order, sign, goal, response):
    trials = []
    for method in order:
        trials.append(trial(method, sign, goal, response))
        if trials[-1]["reached"]:
            break
    return dict(first=order[0], attempts=len(trials), reached=trials[-1]["reached"],
                distance_m=trials[-1]["distance_m"], trials=trials)


def connect(path):
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE IF NOT EXISTS motion_v1 (
        evidence TEXT PRIMARY KEY, context TEXT NOT NULL, decision TEXT NOT NULL, outcomes TEXT)""")
    return db


def weights(db, context):
    scores = dict.fromkeys(METHODS, .5)
    for outcomes, in db.execute("SELECT outcomes FROM motion_v1 WHERE context=? AND outcomes IS NOT NULL ORDER BY rowid",
                                (context,)):
        for item in json.loads(outcomes):
            key = item["method"]
            scores[key] = round(scores[key] + .2 * (item["reward"] - scores[key]), 8)
    return scores


def episode(db, record, goal, response, train=False, router=None, *, model_choice=None):
    if record.get("source") != "SYNTHETIC" or record.get("track_m") != TRACK:
        raise ValueError("Only the synthetic 0.4 m platform is supported")
    if not 0 < response <= 1 or len(goal) != 2 or not all(map(math.isfinite, goal)):
        raise ValueError("Invalid simulated conditions")
    obs = observe(record)
    if obs is None:
        return {"status": "insufficient_evidence"}
    sign = obs["yaw_sign"]
    if goal[0] < 0 or sign != (1 if obs["side"] == "left" else -1):
        return {"status": "unsupported_direction"}
    if math.hypot(*goal) <= TOL:
        return {"status": "already_at_goal"}
    if math.dist(target(angle_to(goal, sign), sign), goal) > TOL:
        return {"status": "unreachable"}
    context = json.dumps(["SYNTHETIC", 1, obs, goal[1] * sign > 0], sort_keys=True)
    scores = weights(db, context)
    evidence = hashlib.sha256(json.dumps([context, record["samples"], goal],
                                         sort_keys=True).encode()).hexdigest()
    previous = db.execute("SELECT decision,outcomes FROM motion_v1 WHERE evidence=?", (evidence,)).fetchone()
    if previous and not train:
        raise ValueError("Evaluation sample already used for training")
    if previous and previous[1] is not None:
        return dict(status="replayed", decision=json.loads(previous[0]), trials=json.loads(previous[1]),
                    scores_after=scores)
    if model_choice is not None:
        if train or model_choice[0] not in METHODS:
            raise ValueError("Expected an allowed strategy for evaluation")
        choice, provider = model_choice
    else:
        choice, provider = hint(router, obs, goal) if not previous else (None, "cached")
    cold = list(METHODS)
    warm = sorted(cold, key=lambda item: -scores[item])
    decision = dict(observation=obs, goal_m=goal, model_hint=choice, provider=provider, scores_before=scores,
                    orders={"fixed": ["short_arc"], "cold": cold, "warm": warm})
    if choice:
        decision["orders"]["model"] = sorted(METHODS, key=lambda item: item != choice)
    if train:
        if previous:
            decision = json.loads(previous[0])
        else:
            with db:
                db.execute("INSERT INTO motion_v1 VALUES(?,?,?,NULL)", (evidence, context, json.dumps(decision)))
        trials = run_order(decision["orders"]["warm"], sign, goal, response)["trials"]
        with db:
            db.execute("UPDATE motion_v1 SET outcomes=? WHERE evidence=? AND outcomes IS NULL",
                       (json.dumps(trials), evidence))
        return dict(status="trained", decision=decision, trials=trials, scores_after=weights(db, context))
    # All orders are frozen before testing; the evaluation cannot change the database.
    results = {arm: run_order(order, sign, goal, response) for arm, order in decision["orders"].items()}
    return dict(status="evaluated", decision=decision, results=results)


def single_anchor(side="left", speed=.2):
    record = demo(side)
    anchor = [1.8, .9, .35]
    record["anchor_xy_dz_m"] = anchor
    pose = [0., 0., 0.]
    for i, row in enumerate(record["samples"]):
        fault = 4 <= i <= 6
        left = 0. if fault and side == "left" else speed
        right = 0. if fault and side == "right" else speed
        pose = advance(pose, left, right, TRACK, .5)
        if row["left_m_s"] is not None:
            row["left_m_s"] = left
        row["right_m_s"] = right
        if row["gyro_rad_s"] is not None:
            row["gyro_rad_s"] = (right-left)/TRACK
        row["vision_rad_s"] = .98 * (right-left)/TRACK
        row.pop("uwb_xy_m")
        row["range_m"] = math.dist(pose[:2] + [0.], anchor) if i != 3 else 30.
    return record


def evaluation_case():
    return single_anchor("left", .22), target(1.7, 1), .94


def advice_inputs():
    record, goal, _ = evaluation_case()
    return {"observation": observe(record), "goal_m": [round(value, 3) for value in goal],
            "tolerance_m": TOL, "strategies": METHOD_DESCRIPTIONS}


def experiment(path, router=None, *, model_choice=None):
    with closing(connect(path)) as db:
        a = episode(db, single_anchor("left"), target(1.4, 1), .95, train=True)
        b = episode(db, single_anchor("right"), target(.55, -1), .95, train=True)
    with closing(connect(path)) as db:
        test = episode(db, *evaluation_case(), router=router, model_choice=model_choice)
        control = episode(db, single_anchor("left", .21), target(.5, 1), .94)
        unreachable = episode(db, single_anchor(), [1., 0.], .94)
        count = db.execute("SELECT count(*) FROM motion_v1 WHERE outcomes IS NOT NULL").fetchone()[0]
    return dict(source="SYNTHETIC", episodes=count, A1=a, B=b, A2=test, short_target=control,
                unreachable=unreachable, normal_alert=observe(single_anchor(None)) is not None)


def compact(result):
    def compare(block):
        return {arm: {k: value for k, value in row.items() if k != "trials"}
                for arm, row in block["results"].items()}
    return dict(source=result["source"], episodes=result["episodes"],
                angles={key: row["trials"][-1]["angle"] for key, row in result["A2"]["results"].items()},
                A1=result["A1"]["scores_after"], B=result["B"]["scores_after"],
                recalled=result["A2"]["decision"]["scores_before"],
                model_hint=result["A2"]["decision"]["model_hint"], provider=result["A2"]["decision"]["provider"],
                goal=result["A2"]["decision"]["goal_m"], A2=compare(result["A2"]),
                short_target=compare(result["short_target"]), unreachable=result["unreachable"]["status"],
                normal_alert=result["normal_alert"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--memory", type=Path, default=Path("motion_demo.sqlite3"))
    parser.add_argument("--trace", action="store_true")
    args = parser.parse_args()
    report = experiment(args.memory)
    print(json.dumps(report if args.trace else compact(report), indent=2))
