"""The engineering agent: persistent objectives, planned backwards from the evidence they need.

Each step runs one registered tool, saves the result and returns, so monitoring, cancellation and the
user's commands are never blocked for longer than one tool. Objectives end by checking their success
criteria against evidence. Running every tool is not success.
"""
import json
import os
import re
import time
from pathlib import Path

from . import datasets
from .providers import Evaluator, Router
from .experiments import Local
from .registry import Wait
from .resources import Governor
from .store import Store, utc
from .tools import default_registry

STATES = ("CREATED", "ANALYZING", "PLANNING", "WAITING_FOR_HARDWARE", "WAITING_FOR_DATA", "WAITING_FOR_CONDITIONS", "RUNNING_EXPERIMENT",
          "ANALYZING_RESULTS", "DEVELOPING_SOLUTION", "VALIDATING", "PAUSED", "BLOCKED", "COMPLETED", "FAILED", "STOPPED")
ENDED = {"BLOCKED", "COMPLETED", "FAILED", "STOPPED"}
TOOL_STATE = {"develop_solution": "DEVELOPING_SOLUTION", "validate_solution": "VALIDATING", "characterize_noise": "ANALYZING_RESULTS"}
MAX_ACTIVE, ATTEMPTS = 5, 2
CONTROL = re.compile(r"\b(move|drive|steer|spin (?:the|it|up)|motors?|actuators?|flash|reboot|shut ?down|delete|erase|install|apply|overwrite|configure)\b"
                     r"|\bwrite\b.*\b(?:calibration|registers?|config\w*|sensor|imu|firmware|files?)\b")
IMPROVE = re.compile(r"\b(improv\w*|reduc\w*|better|optimi[sz]\w*|develop\w*|calibrat\w*|minimi[sz]\w*|compensat\w*)\b")
# What an objective may ask for. Evidence that no registered tool provides is reported as a missing capability.
TOPICS = (
    (r"\bgyro\w*|\bangular rate|\bheading drift", ("validation:gyro_bias",)),
    (r"\baccel\w*|\bgravity\b|\btilt\b", ("validation:accel_rest",)),
    (r"\bimu\b|\binertial\b|\bmotion sensor", ("validation:gyro_bias", "validation:accel_rest")),
    (r"\bstandalone locali[sz]ation|\blocali[sz]ation\b|\bposition(ing)?\b", ("localization",)),
    (r"\buwb\b|\banchors?\b|\branging\b", ("uwb",)),
    (r"\bencoders?\b|\bodometry\b|\bwheel\b", ("wheel_encoder",)),
    (r"\bcamera calibration|\bintrinsics?\b|\blens distortion", ("camera_calibration",)),
    (r"\bmagnetometer\b|\bcompass\b", ("magnetometer",)),
)
CHOICES = {"gyroscope": "rotation, turning, spin or heading readings that are wrong, drift or have an offset",
           "accelerometer": "acceleration, gravity, down direction, level or tilt readings",
           "localization": "where the device is, its position in a room, and what limits that",
           "uwb": "the radio tag, anchors and measured distances",
           "unsupported": "anything else, such as writing, general knowledge, shopping or chat"}
CHOICE_EVIDENCE = {"gyroscope": "validation:gyro_bias", "accelerometer": "validation:accel_rest", "localization": "localization", "uwb": "uwb"}
TITLES = {"hardware": "Discover available sensors", "history": "Search earlier results", "dataset": "Check the recorded data",
          "noise": "Measure noise and drift", "solution": "Develop and select a solution", "validation": "Test the chosen solution on withheld data",
          "uwb": "Check UWB ranges", "localization": "Determine what limits localization"}
HELP = ("objective <text> | objectives | objective report <n> | pause / resume / stop / retry / recheck objective <n> | run objectives | "
        "experiments | findings | tools")


def horizon(text):
    """'for 20 minutes' or 'after 1 hour' sets how long an estimate must hold without new rest data."""
    m = re.search(r"\b(?:for|after|over|within)\s+(\d+)\s*(seconds?|s|minutes?|min|hours?|h)\b", text)
    if not m:
        return 600, False
    seconds = int(m[1]) * {"s": 1, "m": 60, "h": 3600}[m[2][0]]
    return min(14400, max(20, seconds)), True


class Context:
    """What a tool may use. Evidence comes from this objective only."""

    def __init__(self, core, goal, experiment_id=None):
        self.core, self.goal, self.experiment_id, self.deadline = core, goal, experiment_id, None
        self.readers, self.board, self.store, self.router = core.readers, core.board, core.store, core.router
        self.run_id, self.layout_path, self.progress = core.run_id, core.layout_path, core.progress
        self.request_samples, self.polled = core.request_samples, time.monotonic()

    def evidence(self, key):
        return (self.goal["evidence"].get(key) or {}).get("value")

    def dataset(self, quantity):
        return self.core.dataset(quantity)

    def check(self):
        self.core.check_cancel()
        now = time.monotonic()
        if self.deadline and now > self.deadline:
            raise TimeoutError("time limit reached")
        if now - self.polled > 15:
            self.polled = now
            if self.core.governor.tier() == "wait":
                raise Wait("The device is busy with other work", "WAITING_FOR_CONDITIONS", 60)

    def evaluator(self):
        return Evaluator(self.core.pc, Local(self.check, self.core.place))


class Core:
    def __init__(self, base, readers, board, live=None, emit=print, read=None, policy=None, check_cancel=lambda: None, progress=lambda t: None,
                 run_id="", layout_path=None, request_samples=lambda: None, providers=(), pc=None, registry=None, place="this device"):
        self.base, self.store = Path(base), Store(Path(base) / "engineering.sqlite3")
        self.readers, self.board, self.live, self.emit = readers, board, live, emit
        self.check_cancel, self.progress, self.run_id, self.layout_path = check_cancel, progress, run_id, layout_path
        self.request_samples, self.pc, self.place = request_samples, pc, place
        self.governor = Governor(read or (lambda: (4000, 40, 0)), policy or (lambda r: "1.7"), base)
        self.router, self.registry, self.cache = Router(providers, self.store), registry or default_registry(), {}
        for goal in self.active():
            if goal.get("running"):
                was = goal.pop("running")
                goal.update(state="PLANNING", due=0, next_action="Repeat the interrupted step")
                goal["failed_approaches"].append({"step": was["evidence"], "reason": "interrupted before it finished", "utc": utc()})
                self.note(goal, "interrupted", "recovery", f"{was['tool']} did not finish before the program ended. It is not counted as a result.")

    def close(self):
        self.store.close()

    # ---------- helpers ----------
    def note(self, goal, kind, source, detail):
        self.store.save(goal)
        self.store.event(goal["id"], kind, source, detail)
        self.emit(f"[OBJECTIVE {goal['id']}] {kind} | {source} | {detail}")
        self.publish()

    def active(self):
        return [g for g in self.store.goals() if g["state"] not in ENDED]

    def dataset(self, quantity):
        stamp, data = self.cache.get(quantity, (0, None))
        if data is None or time.monotonic() - stamp > 300:
            self.progress("Reading recorded data")
            data = datasets.best(self.base, quantity, lambda label: self.store.final_used_until(quantity, label))
            self.cache[quantity] = (time.monotonic(), data)
        return data

    def due(self, now=None):
        return next(iter(self.waiting(now)), None)

    def waiting(self, now=None):
        """Objectives that can act now, longest waiting first, so none starves."""
        now = now or time.time()
        return sorted((g for g in self.active() if g["state"] != "PAUSED" and g["due"] <= now), key=lambda g: (g["last_step"], g["id"]))

    # ---------- accepting an objective ----------
    def interpret(self, text):
        low = text.lower()
        if CONTROL.search(low):
            return None, "safety rule", "It asks to change or move hardware. Objectives may only measure, analyse and recommend."
        wanted = []
        for pattern, evidence in TOPICS:
            if re.search(pattern, low):
                wanted += [e for e in evidence if e not in wanted]
        if re.search(TOPICS[0][0], low) or re.search(TOPICS[1][0], low):  # 'IMU gyro' means the gyro only
            named = [e for p, ev in TOPICS[:2] if re.search(p, low) for e in ev]
            wanted = [e for e in wanted if e in named or not e.startswith("validation:")]
        if wanted:
            return wanted, "rules", "matched known engineering topics"
        # One topic. Asked for a list, the 4B model returned every topic for every question.
        schema = {"type": "object", "required": ["topic"], "additionalProperties": False,
                  "properties": {"topic": {"type": "string", "enum": list(CHOICES)}}}
        reply, name, location, why = self.router.ask("interpret", [
            {"role": "system", "content": "You sort engineering objectives for a sensor rig with a gyroscope, an accelerometer and a UWB radio "
             "tag. Choose the one topic the objective is mainly about.\n" + "\n".join(f"{k}: {v}" for k, v in CHOICES.items())},
            {"role": "user", "content": text}], schema, 20)
        topic = reply.get("topic") if reply else None
        if not isinstance(topic, str) or topic not in CHOICE_EVIDENCE:
            return None, name, "No registered capability matches this objective. " + ("" if reply else why)
        return [CHOICE_EVIDENCE[topic]], f"{name} ({location})", "topic chosen by a model: " + topic

    def create(self, text):
        text = " ".join(text.split())[:300]
        if len(text) < 4:
            return None, "Describe the engineering objective, for example: objective reduce the gyro bias error"
        same = next((g for g in self.active() if g["instruction"].lower() == text.lower()), None)
        if same:
            return same, f"Objective {same['id']} already covers this."
        if len(self.active()) >= MAX_ACTIVE:
            return None, f"{MAX_ACTIVE} objectives are active. Stop one first."
        wanted, source, why = self.interpret(text)
        if not wanted:
            return None, "Not accepted. " + why
        _, missing = self.registry.plan(wanted)
        hold, stated = horizon(text.lower())
        improve = bool(IMPROVE.search(text.lower()))
        goal = {"instruction": text, "objective": ("Improve: " if improve else "Evaluate: ") + text, "mode": "improve" if improve else "evaluate",
                "wanted": wanted, "required_capabilities": sorted({self.registry.provider(k)[0].name for k in self.registry.plan(wanted)[0]}),
                "missing_capabilities": missing, "hardware": None, "state": "CREATED", "due": 0, "last_step": 0, "running": None,
                "constraints": {"horizon_s": hold, "horizon_source": "instruction" if stated else "default", "hardware_access": "read only",
                                "calibration_changes": "none", "final_test": "withheld data, used once"},
                "success_criteria": self.criteria(wanted, improve), "metrics": ["RMS error on withheld windows", "95 % interval of the RMS ratio",
                                                                              "integrated error over 60 s", "CPU time per estimate"],
                "budget": {"solutions": 60, "rounds": 2 if improve else 1, "used": 0}, "evidence": {}, "blocked": {}, "attempts": {},
                "hypotheses": [], "planned": [], "completed": [], "failed_approaches": [], "best_solution": {}, "evidence_needed": [],
                "blockers": [], "next_action": "Plan the work", "report": None}
        self.store.add_goal(goal)
        self.refresh(goal)
        self.note(goal, "created", source, f"{why}. Needs {', '.join(wanted)}. An estimate must hold for {hold} s without new rest data.")
        return goal, f"Objective {goal['id']} accepted with {len(goal['subtasks'])} subtasks."

    @staticmethod
    def criteria(wanted, improve):
        out = []
        for key in wanted:
            base, _, q = key.partition(":")
            for quantity in ([q] if base == "validation" else ["gyro_bias"] if key == "localization" else []):
                name = datasets.QUANTITIES[quantity]["title"]
                out.append({"id": "tested:" + quantity, "text": f"{name}: the recommendation was tested on withheld real data"})
                if improve:
                    out.append({"id": "improved:" + quantity, "text": f"{name}: lower error than the current method, beyond uncertainty"})
            if key in ("uwb", "localization"):
                out.append({"id": "ranges", "text": "UWB: usable ranges from at least 3 anchors at once"})
            if key == "localization":
                out.append({"id": "truth", "text": "Position error measured against a reference trajectory"})
        return [{**c, "met": None} for c in out]

    def check_criteria(self, goal):
        for c in goal["success_criteria"]:
            kind, _, quantity = c["id"].partition(":")
            found = (goal["evidence"].get(("validation:" + quantity) if quantity else "uwb" if kind == "ranges" else "localization") or {}).get("value")
            if found is None:
                c["met"] = None
            elif kind == "tested":
                c["met"] = found["source"] == "REAL_SENSOR" and found["targets"] >= 20
            elif kind == "improved":
                c["met"] = found["verdict"] == "IMPROVED"
            elif kind == "ranges":
                c["met"] = found["max_anchors_per_packet"] >= 3
            else:
                c["met"] = not found["missing"]
        return goal["success_criteria"]

    # ---------- planning ----------
    def settled(self, goal, key):
        return key in goal["evidence"] or key in goal["blocked"]

    def refresh(self, goal):
        """Derive the subtasks from the registry and current evidence. Nothing here is a fixed script."""
        order, missing = self.registry.plan(goal["wanted"])
        now = time.time()
        for key in list(goal["evidence"]):
            tool, _ = self.registry.provider(key)
            old = tool and tool.valid_s and now - goal["evidence"][key]["at"] > tool.valid_s
            if old and any(key in self.registry.needs(k) and not self.settled(goal, k) for k in order):
                del goal["evidence"][key]  # expired and still needed by unfinished work
        for key in missing:
            goal["blocked"][key] = "No registered tool provides this"
        ready = []
        for key in order:
            tool, _ = self.registry.provider(key)
            needs = self.registry.needs(key)
            stuck = [n for n in needs if n in goal["blocked"]]
            if not self.settled(goal, key) and stuck and not tool.partial:
                goal["blocked"][key] = "Needs " + ", ".join(stuck)
            elif not self.settled(goal, key) and all(self.settled(goal, n) for n in needs):
                ready.append(key)
        goal["subtasks"] = [{"evidence": k, "title": TITLES.get(k.split(":")[0], k) + (f" ({datasets.QUANTITIES[k.split(':')[1]]['title'].lower()})" if ":" in k else ""),
                             "tool": getattr(self.registry.provider(k)[0], "name", None),
                             "status": "done" if k in goal["evidence"] else "blocked" if k in goal["blocked"] else "ready" if k in ready else "waiting",
                             "note": goal["blocked"].get(k) or (goal["evidence"].get(k) or {}).get("note", "")} for k in order + missing]
        goal["planned"] = [s["evidence"] for s in goal["subtasks"] if s["status"] in ("ready", "waiting")]
        goal["evidence_needed"] = [c["text"] for c in self.check_criteria(goal) if not c["met"]]
        return sorted(ready, key=lambda k: self.registry.provider(k)[0].duration_s)  # cheap information first

    # ---------- acting ----------
    def step(self, goal=None):
        """One tool for one objective. Returns the objective, or None if nothing was due."""
        goal = goal or self.due()
        if goal is None:
            return None
        goal["last_step"] = time.time()
        tier = self.governor.tier()
        if tier == "wait" or not self.governor.disk_ok():
            return self.pause_for(goal, Wait("Free memory, CPU, temperature or disk space is outside its limit", "WAITING_FOR_CONDITIONS", 30))
        ready = self.refresh(goal)
        if not ready:
            return self.conclude(goal)
        key = ready[0]
        tool, quantity = self.registry.provider(key)
        goal.update(state=TOOL_STATE.get(tool.name, "ANALYZING"), due=0, next_action=tool.description,
                    running={"tool": tool.name, "evidence": key, "utc": utc()})
        experiment = None
        if tool.experiment:
            data = self.dataset(quantity)
            experiment = self.store.begin(goal["id"], tool.name, quantity, {
                "horizon_s": goal["constraints"]["horizon_s"], "seed": 1 + goal["budget"]["used"], "solutions": goal["budget"]["solutions"],
                "source": data.source, "label": data.label, "profile": data.profile})
        self.progress(tool.description)
        self.note(goal, "selected", "planner", f"{tool.name}: {key} is needed and its inputs are ready"
                  + (f" ({len(ready)} choices, quickest first)" if len(ready) > 1 else ""))
        started, cpu = time.monotonic(), time.process_time()

        def finish(status, result=None, **fields):
            goal["running"] = None
            if experiment:
                self.store.finish(experiment, status, duration_s=round(time.monotonic() - started, 2), result=result,
                                  resources={"cpu_s": round(time.process_time() - cpu, 2), **self.governor.snapshot()}, **fields)
        try:
            record = self.registry.execute(tool, Context(self, goal, experiment), quantity)
        except Wait as wait:
            finish("DEFERRED", {"reason": wait.reason})
            return self.pause_for(goal, wait)
        except BaseException as exc:
            cancelled = type(exc).__name__ == "Cancelled"
            finish("CANCELLED" if cancelled else "FAILED", {"reason": type(exc).__name__})
            goal.update(state="PLANNING", due=time.time() + 60, next_action="Repeat the step that was stopped")
            self.note(goal, "cancelled" if cancelled else "error", "user" if cancelled else "system", f"{tool.name} stopped. No result was saved.")
            raise
        output = record["output"]
        if record["outcome"] == "OK":
            finish("COMPLETE", output, dataset=output.get("dataset"), location=output.get("executed_on", self.place))
            self.accept(goal, key, tool, quantity, output, experiment, record["duration_s"])
        else:
            finish(record["outcome"], {"reason": record["reason"], "output": output})
            goal["attempts"][key] = goal["attempts"].get(key, 0) + 1
            goal["failed_approaches"].append({"step": key, "reason": record["reason"], "utc": utc()})
            final = record["outcome"] in ("BLOCKED", "REFUSED") or goal["attempts"][key] >= ATTEMPTS
            if final:
                goal["blocked"][key] = record["reason"]
            self.refresh(goal)
            goal.update(state="PLANNING", next_action="Continue with independent work" if final else "Try this step once more", due=0 if final else time.time() + 15)
            self.note(goal, "blocked" if final else "failed", tool.name, record["reason"])
        return goal

    def accept(self, goal, key, tool, quantity, output, experiment, seconds):
        note = self.explain(tool.name, output)
        goal["evidence"][key] = {"value": output, "at": time.time(), "utc": utc(), "tool": tool.name, "experiment": experiment, "note": note}
        goal["completed"].append({"evidence": key, "experiment": experiment, "utc": utc(), "seconds": seconds})
        if tool.name == "discover_hardware":
            goal["hardware"] = output
        if tool.name == "characterize_noise":
            goal["hypotheses"] = [h for h in goal["hypotheses"] if h["quantity"] != quantity] + [
                {**h, "quantity": quantity, "result": "open"} for h in output["hypotheses"]]
            self.store.remember("noise", quantity, self.dataset(quantity).profile, note, False,
                                {"windows": output["windows"], "temperature": output.get("temperature")}, {"allan_dps": output.get("allan_dps")})
        if tool.name == "develop_solution":
            goal["hypotheses"] = [h for h in goal["hypotheses"] if h["quantity"] != quantity] + [{**h, "quantity": quantity} for h in output["hypotheses"]]
            goal["best_solution"][quantity] = {"solution": output["winner"], "status": "selected, not yet tested"}
        if tool.name == "validate_solution":
            self.learn(goal, quantity, output, experiment)
        self.refresh(goal)
        goal.update(state="PLANNING", due=0, next_action="Choose the next step")
        self.note(goal, "result", tool.name, f"{note} ({seconds} s)")

    @staticmethod
    def explain(name, o):
        if name == "discover_hardware":
            return f"IMU {o['imu']}, UWB {o['uwb']}, camera {o['camera']}"
        if name == "recall_findings":
            return f"{len(o['findings'])} earlier findings, {len(o['known_good'])} reusable solutions"
        if name == "inspect_dataset":
            return f"{o['windows']} windows over {o['hours']} h from {o['label']} ({o['source']}), rejected {sum(o['rejected'].values())}"
        if name == "characterize_noise":
            t = o.get("temperature")
            return (f"Spread is {o['spread_over_noise']} times white noise" + (f", {t['span_c']} C temperature span" if t else ", no temperature recorded"))
        if name == "develop_solution":
            tested = sum(r["development_rms"] is not None for r in o["table"])
            same = sum(r["reason"].startswith("same results") for r in o["rejected"])
            return (f"{tested} solutions tested, {same} more behaved like a tested one, {len(o['rejected']) - same} invalid, "
                    f"{o['model'].get('proposals', 0)} proposed by a model, selected {o['winner']}")
        if name == "validate_solution":
            v, m = o["versus_incumbent"], o["metrics"]
            return (f"{o['verdict']}: {o['winner']} {m[o['winner']]['rms']} {o['unit']} against current {m[o['incumbent']]['rms']} and raw {m['zero']['rms']} on "
                    f"{o['targets']} withheld windows, ratio {v['ratio']} (95 % {v['low']} to {v['high']})")
        if name == "check_uwb":
            return f"{o['level']}, at most {o['max_anchors_per_packet']} usable anchors, {o['packets']} packets"
        if name == "assess_localization":
            return "Missing: " + "; ".join(o["missing"])
        return "done"

    def learn(self, goal, quantity, o, experiment):
        real = o["source"] == "REAL_SENSOR"
        conditions = {"temperature_c": o["temperature_c"], "horizon_s": o["horizon_s"], "at_rest": "assumed", "source": o["source"]}
        winner, verdict = o["winner"], o["verdict"]
        self.store.record_trial(quantity, o, experiment)
        evidence = {"solution": o["recommended"], "versus_incumbent": o["versus_incumbent"], "metrics": o["metrics"], "targets": o["targets"]}
        if verdict in ("IMPROVED", "KEEP_CURRENT"):
            self.store.remember("solution", quantity, o["profile"], f"{o['recommended']} is recommended for a {o['horizon_s']:.0f} s hold", real, conditions, evidence, experiment)
        else:
            self.store.remember("rejected", quantity, o["profile"], f"{winner} did not beat {o['incumbent']} for a {o['horizon_s']:.0f} s hold ({verdict.lower().replace('_', ' ')})",
                                real, conditions, {**evidence, "solution": winner}, experiment)
            self.store.withdraw(quantity, o["profile"], winner, conditions)
            goal["failed_approaches"].append({"step": "solution:" + quantity, "reason": f"{winner}: {verdict}", "utc": utc()})
        goal["best_solution"][quantity] = {"solution": o["recommended"], "status": "tested on withheld data", "verdict": verdict, "estimate": o["current_estimate"],
                                           "unit": o["unit"], "rms": o["metrics"][o["recommended"]]["rms"], "experiment": experiment}

    def pause_for(self, goal, wait):
        self.cache.clear()
        goal.update(state=wait.state, due=time.time() + wait.seconds, running=None, next_action=f"Check again in {round(wait.seconds)} s")
        goal["waiting_for"] = wait.reason
        self.note(goal, "waiting", "planner", wait.reason)
        return goal

    def conclude(self, goal):
        """Nothing left to run. Decide from the criteria, not from the number of finished tools."""
        criteria = self.check_criteria(goal)
        failed = [c["id"].partition(":")[2] for c in criteria if c["id"].startswith("improved:") and c["met"] is False]
        goal["budget"]["used"] += bool(failed) or all(c["met"] for c in criteria)
        if failed and goal["budget"]["used"] < goal["budget"]["rounds"]:
            for q in failed:
                for kind in ("history", "dataset", "noise", "solution", "validation"):
                    goal["evidence"].pop(f"{kind}:{q}", None)
            goal["evidence"].pop("localization", None)
            self.cache.clear()
            self.refresh(goal)
            goal.update(state="PLANNING", due=0, next_action="Try other solutions. A new final test needs data recorded from now on")
            self.note(goal, "replanned", "planner", f"No measurable improvement yet. Round {goal['budget']['used'] + 1} of {goal['budget']['rounds']} needs new data")
            return goal
        loc = (goal["evidence"].get("localization") or {}).get("value")
        goal["blockers"] = [f"{k}: {v}" for k, v in goal["blocked"].items()] + (loc["missing"] if loc else [])
        uwb = (goal["evidence"].get("uwb") or {}).get("value")
        if uwb and not loc and uwb["max_anchors_per_packet"] < 3:
            goal["blockers"].append("UWB gives no usable ranges from 3 anchors. Check anchor power and radio visibility")
        for b in goal["blockers"]:
            self.store.remember("limitation", None, None, b, True, {}, {"objective": goal["id"]})
        state = "COMPLETED" if criteria and all(c["met"] for c in criteria) else "BLOCKED" if goal["blockers"] else "FAILED"
        unmet = [c["text"] for c in criteria if not c["met"]]
        goal.update(state=state, due=0, next_action={"COMPLETED": "None. Review the report", "BLOCKED": "Resolve the blockers, then retry objective " + str(goal["id"]),
                                                   "FAILED": "Review the report. The stated improvement was not shown"}[state])
        goal["report"] = self.write_report(goal)
        self.note(goal, "concluded", "criteria", state + (". Not met: " + "; ".join(unmet) if unmet else ". All success criteria met"))
        return goal

    # ---------- deliverable ----------
    def report(self, goal):
        day = lambda t: time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(t))
        mark = {True: "met", False: "not met", None: "no evidence"}
        out = [f"# Objective {goal['id']}: {goal['instruction']}", "", f"State: **{goal['state']}**. Written {utc()}.", "", "## Success criteria", ""]
        out += [f"- {c['text']}: {mark[c['met']]}" for c in goal["success_criteria"]]
        for quantity, spec in datasets.QUANTITIES.items():
            v = (goal["evidence"].get("validation:" + quantity) or {}).get("value")
            s = (goal["evidence"].get("solution:" + quantity) or {}).get("value")
            n = (goal["evidence"].get("noise:" + quantity) or {}).get("value")
            if not v or not s:
                continue
            unit, ratio = spec["unit"], v["versus_incumbent"]
            out += ["", f"## {spec['title']}", "", f"Recommendation: `{v['recommended']}`. Verdict: **{v['verdict']}**.", "",
                    f"Current estimate, from {v['source']} data: {v['current_estimate']} {unit}. It has not been applied to any device.", "",
                    f"Final test: {v['targets']} windows, {day(v['period'][0])} to {day(v['period'][1])}. These windows were withheld during development. Each prediction "
                    f"used only data at least {v['horizon_s']:.0f} s older. Reference: {spec['reference']}.", "",
                    f"| Solution | RMS error ({unit}) | Without window noise | Largest | CPU ms per estimate |", "|---|---|---|---|---|"]
            names = {v["winner"]: "selected", v["incumbent"]: "current method", "zero": "no correction"}
            for name, m in v["metrics"].items():
                out.append(f"| `{name}` ({names.get(name, '')}) | {m['rms']} | {m['rms_without_window_noise']} | {m['max_error']} | {m['cpu_ms']} |")
            out += ["", f"Selected against current: RMS ratio {ratio['ratio']}, 95 % interval {ratio['low']} to {ratio['high']} (block bootstrap, blocks of {ratio['block']}). "
                    f"The noise of one test window alone is {v['window_noise_floor']} {unit}."]
            if v["integrated_60s"]:
                out.append("Integrated over separate 60 s records at rest (mean): " + ", ".join(
                    f"`{k}` {d['mean_per_60s']} {unit.replace('/s', '')}{' s' if '/s' not in unit else ''} ({d['segments']} records)" for k, d in v["integrated_60s"].items()) + ".")
            repeated = sum(r["reason"].startswith("same results") for r in s["rejected"])
            out += ["", f"Development tested {sum(r['development_rms'] is not None for r in s['table'])} solutions on {s['counts']['development']} windows and chose on "
                    f"{s['counts']['selection']} later ones. {len(s['rejected']) - repeated} proposals were rejected and {repeated} behaved like a tested one. Evaluated on: {s['executed_on']}.", "",
                    "| Best on development data | Origin | Development RMS | Selection RMS |", "|---|---|---|---|"]
            out += [f"| `{r['solution']}` | {r['origin']} | {r['development_rms']} | {r.get('selection_rms', '')} |" for r in s["table"][:8]]
            if s["hypotheses"]:
                out += ["", "Hypotheses:", ""] + [f"- {h['text']}: {h['result']}" + (f" (RMS ratio {h['rms_ratio']})" if h.get("rms_ratio") else "") for h in s["hypotheses"]]
            if n and n.get("temperature"):
                out += ["", f"Temperature during recording: {n['temperature']['span_c']} C span."]
        if goal["blockers"]:
            out += ["", "## Blockers", ""] + ["- " + b for b in goal["blockers"]]
        if goal["failed_approaches"]:
            out += ["", "## Rejected or failed", ""] + [f"- {f['step']}: {f['reason']}" for f in goal["failed_approaches"]]
        out += ["", "## Limits", "", "- Rest is assumed, not independently measured. Slow constant rotation would look like bias.",
                "- Motion, vibration and temperatures outside the recorded range were not tested.", "- These results do not measure localization accuracy."]
        return "\n".join(out) + "\n"

    def write_report(self, goal):
        folder = self.base / "reports"
        folder.mkdir(mode=0o700, exist_ok=True)
        path = folder / f"objective-{goal['id']}.md"
        part = path.with_suffix(".part")
        part.write_text(self.report(goal), encoding="utf8")
        os.replace(part, path)
        return str(path)

    # ---------- commands and views ----------
    def run(self, limit=60):
        """Work until nothing is due. Used for one-shot commands."""
        count = 0
        while count < limit and self.due():
            self.check_cancel()
            self.step()
            count += 1
        return count

    def summary(self, goal):
        mark = {"done": "x", "blocked": "!", "ready": ">", "waiting": " "}
        lines = [f"Objective {goal['id']} | {goal['state']} | {goal['instruction']}"]
        lines += [f"  [{mark[s['status']]}] {s['title']}" + (f": {s['note']}" if s["note"] else "") for s in goal["subtasks"]]
        return "\n".join(lines + [f"  Next: {goal['next_action']}"])

    def control(self, verb, goal_id):
        goal = self.store.goal(goal_id)
        if not goal:
            return f"There is no objective {goal_id}."
        ended = goal["state"] in ENDED
        if verb == "retry" and ended:
            keep = {k: v for k, v in goal["evidence"].items() if k.split(":")[0] in ("validation", "solution", "noise", "dataset", "history")} if not any(
                c["id"].startswith("improved:") and c["met"] is False for c in goal["success_criteria"]) else {}
            goal["budget"]["used"] = 0
            goal.update(state="PLANNING", due=0, evidence=keep, blocked={}, attempts={}, blockers=[], next_action="Check what has changed")
            self.refresh(goal)
        elif verb == "recheck" and ended and any(k.startswith("solution:") for k in goal["evidence"]):
            # The frozen solutions meet only data recorded after their last final test. Nothing is tuned again.
            for key in [k for k in goal["evidence"] if k.startswith("validation:") or k == "localization"]:
                del goal["evidence"][key]
            goal["blocked"] = {k: v for k, v in goal["blocked"].items() if k.startswith("validation:") is False}
            goal["budget"]["used"] = goal["budget"]["rounds"]
            self.cache.clear()
            goal.update(state="PLANNING", due=0, blockers=[], attempts={}, next_action="Test the same solution on newer data")
            self.refresh(goal)
        elif verb == "pause" and not ended and goal["state"] != "PAUSED":
            goal.update(state="PAUSED", next_action="Waiting for resume")
        elif verb == "resume" and goal["state"] == "PAUSED":
            goal.update(state="PLANNING", due=0, next_action="Choose the next step")
        elif verb == "stop" and not ended:
            goal.update(state="STOPPED", due=0, next_action="None. Recorded results are kept")
        else:
            return f"Objective {goal_id} is {goal['state']}. {verb} does not apply."
        self.note(goal, verb, "user", goal["next_action"])
        return self.summary(goal)

    def command(self, line):
        """Answer an engineering command, or None if the text is not one."""
        text = line.strip()
        low = " ".join(text.lower().split()).rstrip(".")
        if low == "motion learning":
            from . import motion_learning as ml
            self.progress("Comparing simulated strategies and requesting a model suggestion")
            report = ml.compact(ml.experiment(self.base / "motion_demo.sqlite3", self.router))
            self.check_cancel()
            if self.live:
                self.live.update(motion_learning=report)
            return json.dumps(report, ensure_ascii=False)
        if low == "motion demo":
            from . import motion
            return json.dumps(motion.summary(motion.replay(motion.demo())), ensure_ascii=False)
        m = re.fullmatch(r"(pause|resume|stop|retry|recheck) objective (\d+)", low)
        if m:
            return self.control(m[1], int(m[2]))
        m = re.fullmatch(r"objective report (\d+)", low)
        if m:
            goal = self.store.goal(int(m[1]))
            return self.report(goal) if goal else f"There is no objective {m[1]}."
        if low in ("objectives", "objective"):
            return "\n\n".join(self.summary(g) for g in self.store.goals(8)) or "No objectives yet. " + HELP
        if low == "run objectives":
            count = self.run()
            return f"{count} steps.\n" + "\n\n".join(self.summary(g) for g in self.store.goals(3))
        if low == "experiments":
            return "\n".join(f"{e['id']} | objective {e['goal_id']} | {e['tool']} | {e['quantity']} | {e['status']} | {e['duration_s']} s | "
                             + (self.explain(e["tool"], e["result"]) if e["status"] == "COMPLETE" else str((e["result"] or {}).get("reason", "")))
                             for e in self.store.experiments(12)) or "No experiments yet."
        if low == "findings":
            return "\n".join(f"{f['id']} | {f['kind']} | {f['quantity'] or 'system'} | {'tested' if f['validated'] else 'observation'} | {f['statement']}"
                             for f in self.store.recall()) or "No findings yet."
        if low == "tools":
            return "\n".join(f"{t.name} | needs {', '.join(t.needs) or 'nothing'} | provides {t.provides} | {t.permission} | {t.description}"
                             for t in self.registry.tools.values())
        if low.startswith(("objective ", "objective:")):
            goal, message = self.create(text[10:].lstrip(" :"))
            return message + ("\n" + self.summary(goal) if goal else "")
        return None

    def publish(self):
        if not self.live:
            return
        goals = []
        for g in self.store.goals(6):
            goals.append({k: g.get(k) for k in ("id", "instruction", "state", "due", "subtasks", "success_criteria", "hypotheses", "best_solution", "blockers", "budget",
                                                "next_action", "constraints", "updated", "failed_approaches", "waiting_for", "report")})
        shown = []
        for e in self.store.experiments(12):
            r, item = e["result"] or {}, {k: e[k] for k in ("id", "goal_id", "tool", "quantity", "status", "started", "duration_s", "location", "resources")}
            item["summary"] = self.explain(e["tool"], r) if e["status"] == "COMPLETE" else r.get("reason", "")
            if e["status"] == "COMPLETE" and e["tool"] == "develop_solution":
                item["solutions"], item["rejected"], item["model"] = r["table"][:10], r["rejected"][:6], r["model"]
            if e["status"] == "COMPLETE" and e["tool"] == "validate_solution":
                item["test"] = {k: r[k] for k in ("verdict", "winner", "incumbent", "recommended", "metrics", "versus_incumbent", "unit", "targets", "period",
                                                  "source", "window_noise_floor", "integrated_60s")}
            shown.append(item)
        findings = [{k: f[k] for k in ("id", "utc", "kind", "quantity", "statement", "validated", "conditions")} for f in self.store.recall(limit=15)]
        self.live.update(core=json.loads(json.dumps({"goals": goals, "experiments": shown, "findings": findings, "events": self.store.events(limit=25),
            "model_calls": self.store.model_calls(), "resources": self.governor.snapshot(), "tools": [t.name for t in self.registry.tools.values()],
            "pc": {"paired": bool(self.pc and self.pc.link()), "last": self.pc.info if self.pc else {}}}, default=str)))
