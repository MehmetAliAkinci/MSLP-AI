"""One durable engineering objective. Only the worker thread reads or writes SQLite."""
import json
import math
import re
import statistics
import time

from rpi import pi_state as st
from rpi.pi_physical_agent import Cancelled, utc


GOALS = {
    "localization": "Improve standalone localization performance",
    "imu": "Evaluate IMU gyro bias",
    "uwb": "Diagnose UWB ranging",
}
EXAMPLES = "goal localization | goal imu | goal uwb | plan | retry goal | stop goal"
ACTIVE = {"RUNNING", "WAITING"}
LIMIT = 18


def recognize(text):
    key = text.lower().strip(" .?!")
    key = re.sub(r"^goal[: ]+|^please ", "", key)
    if key in GOALS:
        return key
    patterns = {
        "localization": r"(?:improve|evaluate|assess) (?:the )?(?:standalone )?(?:indoor )?locali[sz]ation(?: performance| accuracy)?(?: of this device)?(?: using (?:the )?available hardware)?",
        "imu": r"(?:improve|assess|evaluate|characterize|reduce) (?:the )?(?:imu|gyro|gyroscope)(?: gyro)?(?: performance| bias| drift| calibration)?",
        "uwb": r"(?:diagnose|assess|evaluate|check) (?:the )?uwb(?: ranging| performance| availability| range loss)?",
    }
    return next((k for k,p in patterns.items() if re.fullmatch(p,key)), None)


def compare(vectors):
    """Fit on five fixed samples, then score both candidates on the same three unseen windows."""
    assert len(vectors) == 8
    def score(bias):
        return math.sqrt(statistics.mean(math.dist(v,bias)**2 for v in vectors[5:]))
    scores = {"raw": score([0,0,0])}
    estimates = {}
    for name, fit in (("mean",statistics.mean), ("median",statistics.median)):
        estimates[name] = [fit(axis) for axis in zip(*vectors[:5])]
        scores[name] = score(estimates[name])
    best = min(scores, key=scores.get)
    return {"rms_dps":{k:round(v,6) for k,v in scores.items()}, "bias_dps":estimates,
            "lowest":best, "test_windows":3}


class Planner:
    def __init__(self, worker):
        self.w = worker
        self.db = worker.db
        self.db.execute("CREATE TABLE IF NOT EXISTS engineering_goals(id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
        row = self.db.execute("SELECT id,payload FROM engineering_goals ORDER BY id DESC LIMIT 1").fetchone()
        self.g = None
        if row:
            self.id, payload = row
            self.g = json.loads(payload)
            if self.active() and self.g["session"] != worker.agent.run_id:
                self.g.update(session=worker.agent.run_id, due=0, uwb=None, gyro=None,
                              after=self.latest(), attempts=0, windows=0, monitor_windows=0, rechecked=False)
                self.record("resume","policy","Session changed. Recheck hardware and use fresh samples.")

    def latest(self):
        return self.db.execute("SELECT COALESCE(MAX(id),0) FROM observations").fetchone()[0]

    def active(self):
        return self.g and self.g["state"] in ACTIVE

    def due(self):
        return self.active() and self.g["due"] <= time.time()

    def record(self, action, source, reason):
        g = self.g
        g["history"] = (g["history"] + [dict(utc=utc(),action=action,source=source,reason=reason)])[-30:]
        with self.db:
            self.db.execute("UPDATE engineering_goals SET payload=? WHERE id=?", (json.dumps(g),self.id))
        self.w.agent.live.update(engineering=json.loads(json.dumps(g)))
        self.w.agent.emit(f"[PLAN] {source} | {action} | {reason}")

    def summary(self):
        if not self.g:
            return "No engineering goal. "+EXAMPLES
        g = self.g
        trail = [f"{h['action']} ({h['source']}) - {h['reason']}" for h in g["history"][-5:]]
        if g["history"] and g["history"][-1]["reason"] == g["next"]:
            trail.pop()
        return "\n".join([g["title"]+" | "+g["state"], *trail, g["next"]])

    def new(self, kind):
        if self.active():
            return self.w.say("An objective is active. Use plan or stop goal before replacing it.")
        with self.db:
            self.id = self.db.execute("INSERT INTO engineering_goals(payload) VALUES('{}')").lastrowid
            self.g = dict(kind=kind,title=GOALS[kind],session=self.w.agent.run_id,state="RUNNING",
                          attempts=0, due=0, after=self.latest(), windows=0, uwb=None, gyro=None,
                          history=[], next="Inspect hardware and recorded results.")
            self.db.execute("UPDATE engineering_goals SET payload=? WHERE id=?", (json.dumps(self.g),self.id))
        self.record("start","user",self.g["title"])
        return self.step()

    def stop(self):
        if self.active():
            self.g.update(state="STOPPED", next="No further experiments scheduled for this goal.")
            self.record("stop","user","Existing sensor monitors are unchanged.")
        return self.w.say(self.summary(),"Engineering plan")

    def wait(self, why, seconds=15):
        self.g.update(state="WAITING", due=time.time()+seconds, next=f"Reassess in {seconds} s. "+why)
        self.record("wait","policy",why)
        self.w.agent.live.update(goal=self.g["title"], intent="engineering", answer=self.g["next"], busy=False)
        return "ANSWERED"

    def end(self, state, message):
        self.g.update(state=state, next=message)
        self.record("report","analysis",message)
        return self.w.say(self.summary(),"Engineering report")

    def samples(self):
        rows = self.db.execute("SELECT utc,state,result FROM observations WHERE id>? AND session=? "
                               "AND name='imu' ORDER BY id DESC LIMIT 8",(self.g["after"],self.g["session"]))
        from rpi.pi_assistant import advance_trial
        trial = {}
        for stamp,state,payload in reversed(rows.fetchall()):
            if state != "QUIET_WINDOW":
                trial.clear()
            else:
                advance_trial(trial,json.loads(payload),self.g["session"],stamp)
        return trial.get("vectors",[])

    def choose(self, options, tier):
        g, llm = self.g, self.w.agent.llm
        baseline = next(iter(options))
        if len(options)==1:
            return baseline, "policy"
        if tier in ("1.7","0.6") and llm.enabled and hasattr(llm,"choose_experiment"):
            try:
                selected = llm.choose_experiment({"objective":g["title"],"hardware":g["hardware"],
                    "previous_gyro_rms_dps":g["prior_rms"], "quiet_windows":g["windows"]},options)
                self.w.agent.check_cancel()
                if selected in options:
                    return selected, llm.label
            except Cancelled:
                raise
            except Exception as exc:
                self.w.agent.check_cancel()
                return baseline, "fallback: "+type(exc).__name__
            return baseline, "fallback: invalid proposal"
        return baseline,"policy: model unavailable or restricted"

    def step(self):
        if self.w.paused() or not self.active():
            return self.w.say(self.summary(),"Engineering plan")
        try:
            return self.evaluate()
        except Cancelled:
            self.g.update(due=time.time()+15, state="WAITING",next="Retry in 15 s.")
            self.record("cancel","user","Interrupted observation discarded.")
            raise
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            return self.end("BLOCKED","Experiment stopped: "+type(exc).__name__+". Inspect hardware and use retry goal.")

    def evaluate(self):
        from rpi.pi_assistant import policy
        w,g = self.w,self.g
        agent = w.agent
        tier = policy(w.read())
        if tier == "wait":
            return self.wait("Preserving resources for the user.",30)
        board = agent.board
        board.update_inventory(agent.readers.inventory())
        agent.check_cancel()
        hw = {"imu":board.link_status("imu"),"uwb":board.uwb_link()}
        if g.get("hardware") != hw:
            if g.get("hardware"):
                g.update(after=self.latest(),uwb=None,gyro=None,windows=0,monitor_windows=0,rechecked=False)
            g.update(hardware=hw, prior_rms=w.report["residual_rms_dps"] if w.report else None)
            self.record("inventory","policy",f"IMU {hw['imu']}, UWB {hw['uwb']}. Historical gyro residual: {g['prior_rms']} deg/s.")
        g["state"]="RUNNING"
        use_imu = g["kind"] != "uwb" and hw["imu"] == "BUS_PRESENT"
        use_uwb = g["kind"] != "imu" and hw["uwb"] == "JLINK_CANDIDATE"
        vectors = self.samples() if use_imu else []
        g["windows"] = len(vectors)
        if len(vectors)==8 and not g["gyro"]:
            self.score(vectors)
        options = {}
        if use_uwb and not g["uwb"]:
            options["uwb"] = "Check usable anchor ranges before claiming metric position."
        if use_imu and not g["gyro"]:
            monitor = self.db.execute("SELECT due FROM missions WHERE name='imu'").fetchone()
            if monitor is None:
                options["imu"] = "Collect quiet data to compare gyro corrections on unseen windows."
            elif "uwb" in options:
                options["uwb"] = "IMU monitoring is active. Check UWB ranges while it collects samples."
            else:
                # No new experiment is required until the monitor produces a window.
                latest = self.db.execute("SELECT MAX(id) FROM observations WHERE name='imu' AND id>?",
                                         (g["after"],)).fetchone()[0]
                if latest and latest != g.get("last_monitor_id"):
                    g["last_monitor_id"] = latest
                    g["monitor_windows"] = g.get("monitor_windows",0) + 1
                    if g["monitor_windows"] >= LIMIT:
                        return self.end("BLOCKED","No consistent trial after 18 monitor windows. Check motion and sensor access.")
                delay = min(16, max(2, math.ceil(monitor[0] - time.time()) + 1))
                return self.wait(f"Using existing IMU monitor. {len(vectors)}/8 quiet windows.", delay)
        if use_uwb and g["gyro"] and g["uwb"] and not board.fresh("uwb") and not g.get("rechecked"):
            options["uwb"] = "Earlier UWB evidence expired during the IMU trial. Check ranges again."
        if not options:
            return self.report()
        if g["attempts"] >= LIMIT:
            return self.end("BLOCKED","Trial budget exhausted. Check motion and sensor access, then retry goal.")
        if len(options)>1 and g["attempts"]:
            del options["imu"]  # Cover the other candidate before repeating an IMU check.
        if len(options)>1 and g["prior_rms"] is None:
            options = dict(reversed(list(options.items())))
        action,source = self.choose(options,tier)
        if policy(w.read())=="wait":
            return self.wait("Load increased during planning.",30)
        g.update(attempts=g["attempts"]+1,due=time.time()+15,next=options[action])
        self.record(action,source,options[action])
        if action=="uwb":
            control = getattr(agent.live,"control",None)
            if control:
                control.progress("Testing UWB anchor visibility")
            raw = agent.readers.uwb()
            agent.check_cancel()
            state = st.from_uwb(raw, {"tool":"engineering_goal","run_id":agent.run_id},board.clock())
            board.record(state)
            level = state["quality"].get("level") or raw["status"]
            g["rechecked"] = bool(g["uwb"])
            g["uwb"] = level
            self.record("uwb result","sensor",f"{level}. Max usable anchors per packet: {raw.get('max_anchors_per_packet',0)}.")
        else:
            w.observe("imu")
            agent.check_cancel()
            vectors = self.samples()
            g["windows"] = len(vectors)
            if len(vectors)==8:
                self.score(vectors)
            else:
                return self.wait(f"{len(vectors)}/8 quiet windows. Keep the device still and available.")
        if action=="imu" and use_uwb and g["uwb"] and not board.fresh("uwb"):
            return self.wait("Refresh the UWB result after the IMU trial.",2)
        if (use_imu and not g["gyro"]) or (use_uwb and not g["uwb"]):
            return self.wait("Continue with the remaining sensor.",2)
        return self.report()

    def score(self, vectors):
        self.g["gyro"] = result = compare(vectors)
        r = result["rms_dps"]
        self.record("gyro comparison","analysis",
                    f"RMS assuming rest (deg/s): raw {r['raw']}, mean {r['mean']}, median {r['median']}. "
                    f"Lowest on 3 test windows: {result['lowest']}. No calibration applied.")

    def report(self):
        g = self.g
        if g["kind"]=="localization" and not g["gyro"]:
            self.record("imu","policy","No usable IMU bus. Inertial performance remains untested.")
        if g["kind"]=="imu":
            if not g["gyro"]:
                return self.end("BLOCKED","IMU bus unavailable. Check I2C and retry goal.")
            return self.end("COMPLETE","Static comparison complete. Motion and temperature performance remain untested.")
        level = g["uwb"] or g["hardware"]["uwb"]
        if level == "RANGING_AVAILABLE" and not self.w.agent.board.fresh("uwb"):
            return self.end("BLOCKED","UWB result expired. Retry goal for a new measurement.")
        if level != "RANGING_AVAILABLE":
            remedy = ("Check anchor power and radio visibility." if level in
                      ("T2_PACKETS_NO_USABLE_RANGES","INSUFFICIENT_ANCHORS") else "Check tag connection and serial access.")
            return self.end("BLOCKED",level+". "+remedy+" Retry goal after correction.")
        if g["kind"]=="uwb":
            return self.end("COMPLETE","At least three usable ranges observed together. Coordinates not verified.")
        layout = self.w.agent.layout_path
        missing = "" if layout and layout.is_file() else "Survey anchor positions. "
        return self.end("BLOCKED",missing+"A validated solver and reference trajectory are required to assess XY error.")
