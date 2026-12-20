"""Read-only K3 diagnostics. A disagreement is evidence for a check, never a motor verdict."""
from collections import Counter
from dataclasses import asdict
import json
import math
import sqlite3

SENSORS = ("imu", "camera", "encoders")
TURN = .12
RATE_TOLERANCE = .12
RUN = 3


def direction(rate):
    if rate is None or not math.isfinite(rate):
        return None
    if abs(rate) < .025:
        return 0
    if abs(rate) < TURN:
        return None  # don't convert a possible slow drift into a stationary vote
    return 1 if rate > 0 else -1


def classify(row):
    w = row.window
    gyro, expected = w["gyro_z_rad_s"], w["expected_yaw_rad_s"]
    left, right = row.left_m_s, row.right_m_s
    enc = row.encoder_yaw_rad_s if None not in (left, right) else None
    vision = w["flow_direction"] if w["vision_quality"] == "good" else None
    votes = dict(imu=direction(gyro), camera=vision, encoders=direction(enc))
    if None in votes.values():
        return votes, "incomplete", None
    count = Counter(votes.values())
    if len(count) == 3:
        return votes, "ambiguous", None
    agreed = count.most_common(1)[0][0]
    if votes["imu"] == votes["encoders"] and abs(gyro - enc) > RATE_TOLERANCE:
        return votes, "rate_conflict", None
    if len(count) == 2:
        odd = next(name for name, vote in votes.items() if vote != agreed)
        # Image motion alone cannot distinguish a stationary sensor from low-rate movement.
        if not agreed or not votes[odd]:
            return votes, "ambiguous", None
        return votes, "sensor", odd
    if expected is None:
        return votes, "observed_only", None
    if max(abs(gyro - expected), abs(enc - expected)) < TURN:
        return votes, "consistent", None
    if (row.straight_motion and expected == 0 and agreed and left * right >= 0
            and abs(abs(left) - abs(right)) >= .05):
        return votes, "wheel", "left" if abs(left) < abs(right) else "right"
    return votes, "yaw_mismatch", None


class Monitor:
    """One ordered stream. Pass a stable session ID and a mounting-specific profile for persistence."""

    def __init__(self, source, profile, session, path=":memory:"):
        if source not in ("SYNTHETIC", "ARCHIVED_REAL", "REAL_SENSOR"):
            raise ValueError("Unknown source")
        if not all(isinstance(v, str) and v.strip() for v in (profile, session)):
            raise ValueError("Profile and session are required")
        self.source, self.session = source, session
        self.context = json.dumps([1, source, profile])
        self.db = sqlite3.connect(path, timeout=3)
        self.db.execute("""CREATE TABLE IF NOT EXISTS k3_observations(
            context TEXT, session TEXT, stamp REAL, evidence TEXT, result TEXT,
            PRIMARY KEY(context, session, stamp))""")
        last = self.db.execute("SELECT result FROM k3_observations WHERE context=? ORDER BY rowid DESC LIMIT 1",
                               (self.context,)).fetchone()
        self.trust = json.loads(last[0])["trust"] if last else dict.fromkeys(SENSORS, 1.)
        saved = self.db.execute("SELECT result FROM k3_observations WHERE context=? AND session=? ORDER BY stamp DESC LIMIT 1",
                                (self.context, session)).fetchone()
        self.last = json.loads(saved[0]) if saved else None
        if self.last:
            self.trust = self.last["trust"]

    def close(self):
        self.db.close()

    def update(self, row):
        stamp = row.window["t_s"]
        if row.source != self.source or not math.isfinite(stamp):
            raise ValueError("Wrong source or timestamp")
        key = (self.context, self.session, stamp)
        evidence = json.dumps(asdict(row), sort_keys=True, allow_nan=False)
        cached = self.db.execute("SELECT evidence,result FROM k3_observations WHERE context=? AND session=? AND stamp=?",
                                 key).fetchone()
        if cached:
            if cached[0] != evidence:
                raise ValueError("Conflicting observation at the same time")
            return dict(json.loads(cached[1]), replayed=True)
        if self.last and stamp <= self.last["t_s"]:
            raise ValueError("Out-of-order observation")
        prev = self.last or {}
        continuous = bool(prev and stamp - prev["t_s"] <= .5 and prev["frame_end"] == row.frame_ids[0])
        votes, kind, subject = classify(row)
        signature = [kind, subject, list(votes.values())]
        streak = prev["streak"] + 1 if continuous and prev["signature"] == signature else 1
        active = prev.get("active")
        event = None
        trust = self.trust.copy()
        if kind in ("wheel", "sensor") and streak >= RUN:
            if active != [kind, subject]:
                event = "suspected"
            active = [kind, subject]
            if kind == "sensor":
                trust[subject] *= .8
        elif kind == "consistent" and streak >= RUN:
            if active:
                event = "recovered"
            active = None
            for sensor in trust:
                trust[sensor] += .2 * (1. - trust[sensor])
        # A prior suspicion remains in the log, not as fresh attribution during dropout.
        confirmed = kind in ("wheel", "sensor") and streak >= RUN
        suspect = subject if confirmed else None
        trust = {s: round(max(.1, t), 6) for s, t in trust.items()}
        contributors = [s for s in SENSORS if votes[s] is not None and s != suspect]
        total = sum(trust[s] for s in contributors)
        weights = {s: round(trust[s] / total, 4) if s in contributors and total else 0. for s in SENSORS}
        if confirmed:
            check = {"imu": "check_gyro_bias", "camera": "check_camera",
                     "encoders": "verify_encoder"}.get(subject, "verify_encoder")
        elif row.window["expected_yaw_rad_s"] is None:
            check = "verify_command"
        elif kind == "consistent":
            check = "monitor"
        else:
            check = "repeat_observation"
        result = dict(t_s=stamp, frame_end=row.frame_ids[1], votes=votes, signature=signature, streak=streak,
                      status=("suspected_" + kind if confirmed else "pending" if kind in ("wheel", "sensor") else kind),
                      suspected_sensor=suspect if kind == "sensor" else None,
                      suspected_side=suspect if kind == "wheel" else None, active=active, event=event,
                      trust=trust, next_check=check,
                      advisory_weights=weights, replayed=False)
        with self.db:
            self.db.execute("INSERT INTO k3_observations VALUES(?,?,?,?,?)", (*key, evidence, json.dumps(result)))
        self.last, self.trust = result, result["trust"]
        return result

    def history(self, limit=10):
        records = self.db.execute("""SELECT session,result FROM k3_observations WHERE context=?
            AND json_extract(result,'$.event') IS NOT NULL ORDER BY rowid DESC LIMIT ?""", (self.context, limit))
        return [dict(session=session, **json.loads(result)) for session, result in records]


def diagnose(rows, *, path=":memory:", profile="temporary", session="temporary"):
    from contextlib import closing
    rows = list(rows)
    if not rows or len({r.source for r in rows}) != 1:
        raise ValueError("Expected one nonempty source")
    if any(a.window["t_s"] >= b.window["t_s"] for a, b in zip(rows, rows[1:])):
        raise ValueError("Expected increasing times")
    if str(path) != ":memory:" and "temporary" in (profile, session):
        raise ValueError("Persistent replay requires profile and session")
    with closing(Monitor(rows[0].source, profile, session, path)) as monitor:
        trace = [monitor.update(row) for row in rows]
        return dict(source=rows[0].source, latest=trace[-1], trace=trace, events=monitor.history())
