"""Single-owner Pi worker. Persist missions independently of the deployment directory."""
from datetime import datetime
import json
import math
import os
from pathlib import Path
import sqlite3
import statistics
import time

from rpi import pi_planner
from rpi import pi_explore
from rpi import pi_physical_agent as pa
from rpi.pi_agent import MODEL_ALIAS
import pi_setup
from rpi import pi_tools


def cpu_ticks():
    fields = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
    return sum(fields), fields[3] + fields[4]


def resources():
    try:
        total, idle = cpu_ticks()
        time.sleep(.2)
        end, rest = cpu_ticks()
        cpu = round(100 * (1 - (rest-idle)/(end-total)), 1)
    except (OSError, ValueError, IndexError, ZeroDivisionError):
        cpu = 100
    m = pi_setup.metrics(os.getpid())
    return (m.get("MemAvailable_KiB") or 0)//1024, m.get("temp_C", 100), cpu


def policy(reading):
    ram, temp, cpu = reading
    if ram < 700 or temp >= 78 or cpu >= 90:
        return "wait"
    if ram < 1300 or temp >= 72 or cpu >= 70:
        return "rules"
    if ram < 2200 or temp >= 65 or cpu >= 45:
        return "0.6"
    return "1.7"


class AdaptiveLLM(pa.LLM):
    """On-demand classification and bounded experiment selection."""
    def __init__(self, base, runtime, hashes):
        super().__init__()
        self.base, self.runtime, self.hashes = base, runtime, hashes

    control = None

    def cool(self):
        # Resource policy checks temperature before loading either model.
        if self.control:
            self.control.check()
        return 0

    def complete(self, text):
        return self.infer(lambda: pa.LLM.complete(self, text), "Interpreting request")

    def choose_experiment(self, facts, options):
        from rpi.pi_agent import constrained_choice
        schema = {"type":"object", "properties":{"intent":{"type":"string","enum":list(options)}},
                  "required":["intent"], "additionalProperties":False}
        instruction = ("Choose the most informative next sensor test for the objective. "
                       "Prefer an untested source over repeating an unsuccessful test. "
                       "Historical results are not live. Return one allowed intent. "+json.dumps(options))
        return self.infer(lambda: constrained_choice(instruction, json.dumps(facts), schema),
                          "Selecting next experiment")

    def ask_json(self, messages, schema, max_tokens):
        """One bounded JSON reply for the engineering core, with the same load, guard and unload steps."""
        def invoke():
            data = self.post("/v1/chat/completions", {"model":MODEL_ALIAS, "temperature":0, "max_tokens":max_tokens,
                "chat_template_kwargs":{"enable_thinking":False}, "messages":messages,
                "response_format":{"type":"json_schema","json_schema":{"name":"reply","strict":True,"schema":schema}}})
            return json.loads(data["choices"][0]["message"]["content"])
        # One low-priority thread needs over a minute to read the instructions (measured on forge-pi).
        usual, self.timeout = self.timeout, 160
        try:
            return self.infer(invoke, "Understanding the objective")
        finally:
            self.timeout = usual

    def infer(self, invoke, stage):
        tier = policy(resources())
        sizes = {"1.7": ("1.7", "0.6"), "0.6": ("0.6",)}.get(tier, ())
        if not (self.base/"llama-b13435.tar.gz").is_file():
            raise RuntimeError("No cached inference runtime")
        for size in sizes:
            if self.control:
                self.control.progress(f"Verifying Qwen3 {size}B")
            model = self.base/f"Qwen3-{size}B-Q4_K_M.gguf"
            if model.is_symlink() or not model.is_file() or pi_setup.digest(model, self.control.check if self.control else None) != self.hashes[size]:
                continue
            answer = []
            def query(pid):
                if self.control:
                    self.control.progress(f"{stage} with Qwen3 {size}B")
                answer.append(invoke())
                return True
            self.label = model.stem
            guard = {"reserve_mib": 850, "max_temp": 75}
            try:
                exe = self.runtime()
                current = policy(resources())
                if current in ("rules", "wait") or (size == "1.7" and current != "1.7"):
                    continue
                if self.control:
                    self.control.progress(f"Loading Qwen3 {size}B")
                print("Loading", self.label, "for one request", flush=True)
                pi_setup.local(None, (exe, model), query, guard=guard, **({"control": self.control} if self.control else {}),
                               server_args=("-t","1","-c",str(pa.CONTEXT),"-np","1","-b","128","-ub","128"))
                return answer[0]
            except (SystemExit, RuntimeError, OSError, TimeoutError) as exc:
                if self.control:
                    self.control.check()
                if not guard.get("memory_stop"):
                    raise RuntimeError(str(exc)) from exc
        raise RuntimeError("Resource limits or no suitable cached model")


def imu_window(raw):
    if raw.get("status") != "SAMPLES_RECEIVED":
        return "WAIT_SENSOR", {"sensor": raw.get("status")}
    gyro = raw["gyro_mean_dps"]
    if (raw["clipped"] or raw["reads"] < 40 or raw["distinct_samples"] < 10
            or not .90 <= raw["acc_norm_mean_g"] <= 1.10
            or raw["acc_norm_std_g"] > pi_tools.ACC_STD_LIMIT_G
            or raw["gyro_scatter_dps"] > pi_tools.GYRO_SCATTER_LIMIT_DPS
            or math.hypot(*gyro) > 3 or raw["accel_scatter_g"] > .03):
        return "WAIT_STILL", {"sensor": raw["status"]}
    window = {k: raw[k] for k in (
        "gyro_mean_dps", "gyro_scatter_dps", "acc_norm_std_g", "reads",
        "elapsed_s", "accel_range_g", "gyro_range_dps", "sensor")}
    if "accel_mean_g" in raw:
        window["accel_mean_g"] = raw["accel_mean_g"]
    if "last_raw_ax_ay_az_temp_gx_gy_gz" in raw:
        window["temp_c"] = round(raw["last_raw_ax_ay_az_temp_gx_gy_gz"][3]/333.87+21, 2)
    return "QUIET_WINDOW", window


def advance_trial(trial, sample, session, stamp):
    """Five quiet windows fit the bias. The next three only evaluate it."""
    profile = (session, sample["sensor"], sample["accel_range_g"], sample["gyro_range_dps"])
    now = datetime.fromisoformat(stamp).timestamp()
    if (trial.get("profile") != profile or "report" in trial
            or not 0 <= now - trial["time"] <= 60):
        trial.clear()
    vectors = trial.get("vectors", []) + [sample["gyro_mean_dps"]]
    if len(vectors) <= 5 and any(math.dist(v, vectors[-1]) >= .25 for v in vectors[:-1]):
        vectors = vectors[-1:]
    trial.update(profile=profile, time=now, vectors=vectors)
    if len(vectors) == 5:
        trial["bias"] = [statistics.median(axis) for axis in zip(*vectors)]
    if len(vectors) == 8:
        held = vectors[5:]
        def rms(offset):
            return math.sqrt(statistics.mean(math.dist(v, offset)**2 for v in held))
        raw, residual = rms([0,0,0]), rms(trial["bias"])
        trial["report"] = dict(utc=stamp, session=session, sensor=profile[1],
            accel_range_g=profile[2], gyro_range_dps=profile[3], bias_dps=trial["bias"],
            raw_rms_dps=round(raw,6), residual_rms_dps=round(residual,6),
            reduction_pct=round(100*(1-residual/raw),2) if raw > 1e-9 else None,
            improved=residual < raw)


def format_report(report):
    if not report:
        return "No complete gyro trial yet. Collect 5 quiet windows for fitting and 3 for testing."
    delta = report["reduction_pct"]
    change = f"{delta}% reduction" if delta is not None else "zero baseline"
    return (f"Recorded gyro trial | {report['utc']} | {report['sensor']} | 5 fit + 3 test windows\n"
            f"Fixed bias XYZ (deg/s): {report['bias_dps']}\n"
            f"RMS of window mean rates assuming rest: {report['raw_rms_dps']} -> "
            f"{report['residual_rms_dps']} deg/s ({change}). No calibration applied.")


TASKS = {"imu": 15, "location": 60}
HELP = pi_planner.EXAMPLES + " | objective <text> | objectives | objective report <n> | experiments | findings | " + ("imu report: latest recorded trial | imu / location: observe once | start imu / start location: repeat | "
        "stop imu / stop location | cancel: stop this operation | priority: pause all work | resume | status | q")


class Assistant:
    core = None  # the engineering core, attached by start()

    def __init__(self, agent, db, wifi=False, read=resources):
        self.agent, self.db, self.read = agent, db, read
        self.explorer = pi_explore.Explorer(agent.board, agent.readers, agent.memory,
            pi_explore.ExploreLLM(enabled=False), emit=agent.emit, layout_path=agent.layout_path,
            live=agent.live, wifi_sudo=wifi)
        db.executescript("""
        CREATE TABLE IF NOT EXISTS missions(name TEXT PRIMARY KEY, due REAL);
        CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY, paused INTEGER);
        INSERT OR IGNORE INTO settings VALUES(1,0);
        CREATE TABLE IF NOT EXISTS observations(id INTEGER PRIMARY KEY, name TEXT, utc TEXT,
            state TEXT, result TEXT, session TEXT);
        """)

        self.trial, self.report = {}, None
        # Replay old observations without rewriting them or mixing deployment sessions.
        for session, stamp, state, payload in db.execute(
                "SELECT session,utc,state,result FROM observations WHERE name='imu' ORDER BY id"):
            if state != "QUIET_WINDOW":
                self.trial.clear()
                continue
            sample = json.loads(payload)
            if sample.get("holdout"):
                self.report = sample["holdout"]
                self.trial.clear()
                continue
            advance_trial(self.trial, sample, session, stamp)
            if "report" in self.trial:
                self.report = self.trial["report"]
        if self.trial.get("profile", (None,))[0] != agent.run_id:
            self.trial.clear()

        self.planner = pi_planner.Planner(self)

    def paused(self):
        return bool(self.db.execute("SELECT paused FROM settings WHERE id=1").fetchone()[0])

    def say(self, answer, goal="Assistant"):
        self.agent.emit(answer)
        self.agent.live.update(goal=goal, intent=goal, answer=answer, busy=False, timeline=[], decisions=[])
        return "ANSWERED"

    def publish_missions(self):
        scheduled = dict(self.db.execute("SELECT name,due FROM missions"))
        tasks = {}
        for name, interval in TASKS.items():
            row = self.db.execute("SELECT utc,state,result FROM observations WHERE name=? ORDER BY id DESC LIMIT 1",
                                  (name,)).fetchone()
            tasks[name] = dict(interval=interval, due=scheduled.get(name), last=row[0] if row else None,
                               state=row[1] if row else None, result=json.loads(row[2]) if row else None)
        self.agent.live.update(engineering=json.loads(json.dumps(self.planner.g)), missions=dict(paused=self.paused(), tasks=tasks,
            gyro_report=self.report, gyro_windows=len(self.trial.get("vectors", []))))

    def status(self):
        tasks = [r[0] for r in self.db.execute("SELECT name FROM missions ORDER BY name")]
        rows = list(self.db.execute("SELECT name, utc, state FROM observations ORDER BY id DESC LIMIT 5"))
        return self.say(f"Priority pause: {self.paused()} | active: {tasks} | RAM MiB, C, CPU %: {self.read()} | latest: {rows}")

    def observe(self, name):
        if self.paused():
            return self.say("Paused. Use resume.")
        # Reserve the next slot before starting so cancellation cannot trigger an immediate retry.
        self.defer(name)
        self.publish_missions()
        control = getattr(self.agent.live, "control", None)
        if control:
            control.mission = name
            control.progress("Sampling IMU" if name == "imu" else "Reading camera, Wi-Fi, IMU and UWB")
        tier = policy(self.read())
        outcome = "ANSWERED"
        trial = {}
        stamp = None
        if tier == "wait" or (name == "location" and tier == "rules"):
            state, result = "WAIT_RESOURCES", {"task": name}
        elif name == "imu":
            raw = self.agent.readers.imu()
            self.agent.check_cancel()
            board = self.agent.board
            board.record(pa.st.from_imu(raw, {"tool":"imu","run_id":self.agent.run_id}, board.clock()))
            state, result = imu_window(raw)
            stamp = pa.utc()
            if state == "QUIET_WINDOW":
                trial = self.trial.copy()
                advance_trial(trial, result, self.agent.run_id, stamp)
                if "bias" in trial:
                    result["unverified_bias_candidate_dps"] = trial["bias"]
                result["trial_window"] = len(trial["vectors"])
                if "report" in trial:
                    result["holdout"] = trial["report"]
        else:
            log = self.explorer.handle("Where am I?")
            outcome = log["outcome"]
            hint = log.get("place") not in (None, "unclear") or log.get("names")
            state = "ERROR" if outcome == "ERROR" else ("PLACE_HINT" if hint else "UNKNOWN")
            result = {"look": log.get("id"), "place": log.get("place"), "coordinates": None}
        self.agent.check_cancel()
        with self.db:
            self.db.execute("INSERT INTO observations(name,utc,state,result,session) VALUES(?,?,?,?,?)",
                            (name, stamp or pa.utc(), state, json.dumps(result), self.agent.run_id))
            self.db.execute("UPDATE missions SET due=? WHERE name=?", (time.time()+TASKS[name], name))
            self.db.execute("DELETE FROM observations WHERE id <= (SELECT max(id)-5000 FROM observations)")
        if name == "imu":
            self.trial = trial
            if "report" in trial:
                self.report = trial["report"]
                return self.say(format_report(self.report), "IMU holdout")
        if name == "imu" or state == "WAIT_RESOURCES":
            self.say(f"{state} {json.dumps(result)}", name)
        return outcome

    def defer(self, name):
        with self.db:
            self.db.execute("UPDATE missions SET due=? WHERE name=?", (time.time()+TASKS[name], name))

    def due(self):
        if not self.paused():
            row = self.db.execute("SELECT name FROM missions WHERE due<=? ORDER BY due LIMIT 1", (time.time(),)).fetchone()
            if self.planner.due() and not row:
                return "continue goal"
            if row:
                return row[0]
            if self.core and self.core.due():
                return "continue objective"

    def attach_core(self, base, pc_link=lambda: None):
        """The core shares this worker thread, so it never competes with the sensor tasks."""
        from engineering.core import Core
        from engineering.providers import OnDemandPi, PairedPC
        from rpi.pi_record import locked
        def progress(stage):
            control = getattr(self.agent.live, "control", None)
            if control:
                control.progress(stage)
        def request_samples():
            if not self.paused() and not locked(base/"recordings/recorder.lock"):
                with self.db:
                    added = self.db.execute("INSERT OR IGNORE INTO missions VALUES('imu',0)").rowcount
                if added:
                    self.agent.emit("[OBJECTIVE] IMU monitoring started to collect the missing data. Use stop imu to end it.")
        pc = PairedPC(pc_link)
        self.core = Core(base, self.agent.readers, self.agent.board, self.agent.live, self.agent.emit, self.read, policy,
            self.agent.check_cancel, progress, self.agent.run_id, self.agent.layout_path, request_samples,
            [pc, OnDemandPi(self.agent.llm, lambda: self.core.governor.tier())], pc, place="Raspberry Pi")
        # Read on every dashboard request, because the PC can come and go between engineering steps.
        self.agent.live.pc = lambda: {"paired": bool(pc_link()), "last": dict(pc.info)}
        self.core.publish()
        return self.core

    def tick(self):
        name = self.due()
        if name:
            self.command(name)

    def command(self, line):
        # Keep conversational replies separate from periodic sensor and planner updates.
        if line.startswith("ask ") or line.startswith("objective ") or line in ("findings","objectives","experiments","tools","imu report"):
            live = self.agent.live
            question = line[4:] if line.startswith("ask ") else line
            live.append("conversation",dict(role="user",text=question,utc=pa.utc()),limit=24)
            try:
                outcome = self._command(line)
                self.agent.check_cancel()
                reply = live.snapshot().get("answer") or "No response available."
            except pa.Cancelled:
                live.append("conversation",dict(role="assistant",text="Cancelled.",utc=pa.utc()),limit=24)
                raise
            live.append("conversation",dict(role="assistant",text=reply[:14000],utc=pa.utc()),limit=24)
            return outcome
        return self._command(line)

    def _command(self, line):
        if line.startswith("ask "):
            text = line[4:].strip()
            if self.paused():
                return self.say("Paused. Resume before requesting new observations.")
            if text.lower().rstrip(" ?.").strip() in ("where am i","where are you","location","what is my location"):
                return self.observe("location")
            if policy(self.read()) == "wait":
                return self.say("Waiting for resources. Please try again later.")
            return self.agent.handle(text)["outcome"]
        key = " ".join(line.strip(" ?.").lower().split())
        if key == "plan":
            return self.say(self.planner.summary(),"Engineering plan")
        if key == "stop goal":
            return self.planner.stop()
        if key == "imu report":
            return self.say(format_report(self.report), "Recorded IMU trial")
        if key == "status":
            return self.status()
        if self.core:
            if key == "continue objective" or (key == "run objectives" and self.paused()):
                if self.paused():
                    return self.say("Paused. Use resume.")
                goal = self.core.step()
                if goal:
                    self.agent.live.update(goal=goal["instruction"], intent="engineering objective", answer=self.core.summary(goal))
                return "ANSWERED"
            answer = self.core.command(line)
            if answer is not None:
                return self.say(answer, "Engineering objectives")
        if key == "help":
            return self.say(HELP)
        if key in ("priority","resume"):
            with self.db:
                self.db.execute("UPDATE settings SET paused=?", (key == "priority",))
            return self.status()
        for name in TASKS:
            if key == "stop "+name:
                with self.db:
                    self.db.execute("DELETE FROM missions WHERE name=?", (name,))
                return self.status()
            if key == "start "+name:
                with self.db:
                    self.db.execute("INSERT OR REPLACE INTO missions VALUES(?,0)", (name,))
                return self.observe(name)
        if self.paused():
            return self.say("Paused. Use resume.")
        if key == "continue goal":
            return self.planner.step() if self.planner.due() else self.say(self.planner.summary())
        if key == "retry goal" and self.planner.g:
            return self.planner.new(self.planner.g["kind"])
        if key.startswith(("goal ", "goal:", "improve ", "evaluate ", "assess ", "diagnose ", "characterize ", "reduce ", "please ")):
            objective = pi_planner.recognize(key)
            if objective:
                return self.planner.new(objective)
            if key.startswith(("goal ", "goal:")):
                if self.core:
                    return self.say(self.core.command("objective "+line.strip()[5:]), "Engineering objectives")
                return self.say("Unsupported objective. "+pi_planner.EXAMPLES)
        if key in ("where am i","where are you","location"):
            return self.observe("location")
        if key == "imu":
            return self.observe("imu")
        if policy(self.read()) == "wait":
            return self.say("WAIT_RESOURCES")
        return self.agent.handle(line)["outcome"]


class ServiceReader:
    """Stands in for the terminal in service mode. Ends on SIGTERM, so it needs no open window."""
    def __init__(self):
        import signal
        import threading
        self.stop = threading.Event()
        signal.signal(signal.SIGTERM, lambda *_: self.stop.set())

    def readline(self, timeout):
        return False if self.stop.wait(timeout) else None


def service_log(base):
    """Bounded log for service mode: at most 3 MB on the SD card."""
    import logging.handlers
    log = logging.getLogger("physical_ai")
    log.setLevel(logging.INFO)
    log.propagate = False
    log.handlers = [logging.handlers.RotatingFileHandler(base/"service.log", maxBytes=10**6, backupCount=2)]
    log.handlers[0].setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    return lambda text: None if str(text).startswith("[") and str(text)[1:2].isdigit() else log.info("%s", text)


def pc_link(base):
    """Port and token of the paired PC, written by pi4.py while the SSH connection is open."""
    for path in (pi_setup.ROOT/"pc_link.json", base/"pc_link.json"):
        try:
            link = json.loads(path.read_text(encoding="utf8"))
            if type(link["port"]) is int and isinstance(link["token"], str):
                return link
        except (OSError, ValueError, KeyError, TypeError):
            pass


def start(base, args, runtime, hashes):
    from rpi import pi_activity
    mode = "Assistant | " + ("rules only" if args.no_llm else "adaptive Qwen on demand")
    def job(agent):
        if not args.no_llm:
            agent.llm = AdaptiveLLM(base, runtime, hashes)
        db, worker = sqlite3.connect(base/"missions.sqlite3"), None
        try:
            service = getattr(args, "service", False)
            if service:
                agent.emit = service_log(base)
            worker = Assistant(agent, db, args.wifi_sudo)
            control = pi_activity.bind(worker)
            worker.attach_core(base, lambda: pc_link(base))
            if args.ask:
                return [pi_activity.run_one(worker, control, line) for line in args.ask]
            agent.emit(HELP)
            worker.status()
            return pi_activity.interact(worker, control, ServiceReader() if service else pa.LineReader())
        finally:
            if worker and worker.core:
                worker.core.close()
            db.close()
    return pa.main(use_llm=False, base=base, job=job, assistant_mode=mode)
