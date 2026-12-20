"""Bounded MSLP agent loop running on the Pi.

Observe -> Interpret -> Plan -> Validate -> Execute -> Evaluate -> Remember.

Python measures and decides facts. Requests with one clear meaning are routed by
fixed patterns. Every other request is interpreted by the local LLM, which picks
one intent from a fixed list. Each intent has a fixed evidence plan. Every
decision is labelled with its source.
"""
import concurrent.futures
import hashlib
import json
import os
import re
import select
import threading
import time
import urllib.request
import uuid
from datetime import datetime, timezone

from rpi import pi_router
from rpi import pi_state as st
from rpi import pi_tools as tools
from rpi.pi_agent import MODEL_ALIAS

MAX_ACTIONS = 12
MAX_REQUEST_CHARS = 200
MODEL_LABEL = "Qwen3-1.7B-Q4_K_M"
# Inference starts below HOT_C. Above it the call waits, for a bounded time, until COOL_C.
HOT_C, COOL_C, REFUSE_C = 74.0, 68.0, 80.0
INFERENCE_WAIT_S, CYCLE_WAIT_S = 15, 600
CONTEXT, MAX_ANSWER_TOKENS, LLM_TIMEOUT_S = 1024, 8, 60
PREPARE_TIMEOUT_S = 300  # reading uncached instructions takes one to two minutes
INTENTS = {
    "sensors": "Which sensors are available or connected now",
    "position": "Determine the device location, position or coordinates",
    "camera": "Anything about sight: whether the camera works, what it can see, image quality, darkness, a covered lens",
    "stationary": "Whether the device is still, moving or tilted",
    "uwb_why": "Why UWB ranging or positioning is unavailable",
    "changes": "What changed since an earlier scan",
    "alternative": "What else can be used or relied on instead of UWB, anchors or positioning",
    "full_diagnostic": "Complete check of all hardware",
    "unsupported": "Not about this rig's sensors (writing, general knowledge, chat), or requests to move, configure, calibrate or control hardware",
}
GOAL_EVIDENCE = {
    "sensors": ("camera", "imu", "uwb", "report"),
    "position": ("camera_quality", "imu_stability", "uwb_availability", "localization"),
    "camera": ("camera_quality",),
    "stationary": ("imu_stability",),
    "uwb_why": ("uwb_availability",),
    "changes": ("camera", "imu", "uwb", "comparison"),
    "alternative": ("camera_quality", "imu_stability", "uwb_availability", "localization"),
    "full_diagnostic": ("camera_quality", "imu_stability", "uwb_availability", "localization", "comparison", "report"),
    "unsupported": (),
    "adaptation": ("uwb_availability", "localization"),
}
SYSTEM = (
    "You are the request classifier of a Raspberry Pi sensor rig. It has a camera, a motion sensor and a UWB "
    "radio tag that measures distances to anchors. People may speak to the rig as if it were a person. "
    "Decide what the request is really asking for and reply with one intent name only.\nIntents: " +
    json.dumps(INTENTS) +
    "\nExamples:\nCould you recognise my face from here? -> camera\nAre you wobbling? -> stationary\n"
    "Which room is this? -> position\nThe tag reports no distances, what is wrong? -> uwb_why\n"
    "The radio is dead, what now? -> alternative\nAnything new compared with yesterday? -> changes\n"
    "What is attached to you? -> sensors\nTest everything you have. -> full_diagnostic\n"
    "Make the motor spin faster. -> unsupported\nTell me a joke. -> unsupported")
RULES = (  # order matters; used as fallback and as a recorded cross-check only
    ("changes", r"\bchang|\bsince\b|\bdiffer|\bprevious\b|\blast (scan|time|check)"),
    ("alternative", r"alternativ|instead|fallback|\bbackup\b|\botherwise\b"),
    ("uwb_why", r"\bwhy\b.*\b(uwb|position|locali[sz]|anchor|rang)|\b(uwb|anchor)s?\b.*\b(unavailable|fail|not work|broken)"),
    ("full_diagnostic", r"\bcomplete\b|\bfull\b|\ball (the )?hardware|\beverything\b|\bdiagnos"),
    ("position", r"position|\blocat|where am i|where is|coordinat|locali[sz]"),
    ("stationary", r"stationary|moving|\bstill\b|motion|\btilt|vibrat|\bimu\b|acceler|gyro"),
    ("camera", r"camera|image|\bframe|picture|\blens\b|\bsee\b"),
    ("sensors", r"sensor|available|connected|hardware|devices|inventory"),
)


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def rule_intent(text):
    from rpi.pi_agent import read_only_choice
    if read_only_choice(text, "x") == "unsupported":
        return "unsupported"
    low = text.lower()
    return next((intent for intent, pattern in RULES if re.search(pattern, low)), "unsupported")


class LLM:
    """One bounded classification call to the local llama-server started by pi_setup.local."""

    system, context, cache_name = SYSTEM, CONTEXT, "intent"

    def __init__(self, enabled=True, http=None, url=None, label=MODEL_LABEL, temperature=lambda: None):
        from rpi.pi_agent import HTTP, URL
        self.enabled, self.http, self.url, self.label = enabled, http or HTTP, url or URL, label
        self.temperature, self.timeout = temperature, LLM_TIMEOUT_S
        self.calls = []

    def post(self, path, payload):
        req = urllib.request.Request(self.url + path, json.dumps(payload).encode(), {"Content-Type": "application/json"})
        with self.http.open(req, timeout=self.timeout) as res:
            return json.load(res)

    def complete(self, text):
        # The grammar allows only an intent name, so a reply is a few tokens and always valid.
        return self.post("/v1/chat/completions", {
            "model": MODEL_ALIAS, "temperature": 0, "max_tokens": MAX_ANSWER_TOKENS, "id_slot": 0, "cache_prompt": True,
            "chat_template_kwargs": {"enable_thinking": False},
            "grammar": "root ::= " + " | ".join(json.dumps(i) for i in INTENTS),
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": text}]})

    def cool(self):
        """Wait a bounded time for a hot CPU. Returns the seconds waited."""
        start, temp = time.monotonic(), self.temperature()
        if temp is not None and temp >= HOT_C:
            while time.monotonic() - start < INFERENCE_WAIT_S and (self.temperature() or 0) >= COOL_C:
                time.sleep(1)
            if (self.temperature() or 0) >= REFUSE_C:
                raise RuntimeError(f"CPU still at or above {REFUSE_C:.0f} C")
        return round(time.monotonic() - start, 2)

    def classify(self, text):
        if not self.enabled:
            raise RuntimeError("LLM disabled")
        call = {"ok": False, "latency_s": 0.0, "cooldown_s": 0.0}
        self.calls.append(call)
        call["cooldown_s"] = self.cool()
        start = time.monotonic()
        try:
            body = self.complete(text)
            raw, timings = body["choices"][0]["message"]["content"], body.get("timings") or {}
            call.update(prompt_tokens=timings.get("prompt_n"), cached_tokens=timings.get("cache_n"),
                        generated_tokens=timings.get("predicted_n"))
            if raw.strip() not in INTENTS:
                raise ValueError("invalid intent " + raw[:80])
            call["ok"] = True
            return raw.strip()
        finally:
            call["latency_s"] = round(time.monotonic() - start, 2)

    def prepare(self, folder, identity):
        """Put the fixed instructions in the model cache: restored from disk if possible, else evaluated."""
        start = time.monotonic()
        key = hashlib.sha256(json.dumps([self.system, self.context, identity]).encode()).hexdigest()[:16]
        saved = folder / f"{self.cache_name}-{key}.bin"
        if saved.is_file() and not saved.is_symlink():
            try:
                if self.post("/slots/0?action=restore", {"filename": saved.name}).get("n_restored", 0) > 0:
                    return "restored", round(time.monotonic() - start, 1)
            except (OSError, ValueError):
                pass  # unreadable or from another build: evaluate again
        self.timeout = PREPARE_TIMEOUT_S
        try:
            self.complete("warm-up")
        finally:
            self.timeout = LLM_TIMEOUT_S
        try:
            part = f"{saved.name}.{os.getpid()}.part"
            self.post("/slots/0?action=save", {"filename": part})
            os.replace(folder / part, saved)
        except (OSError, ValueError):
            pass  # only the next start is slower
        return "evaluated", round(time.monotonic() - start, 1)


def server_args(folder, threads, context=CONTEXT):
    return ("-t", str(threads), "-c", str(context), "-b", "256", "-ub", "256", "-np", "1", "--cache-ram", "0",
            "--slot-save-path", str(folder))


class LiveView:
    """Thread-safe state shared with the dashboard."""

    def __init__(self):
        self.lock = threading.Lock()
        self.source = None  # recomputed on every read so ages and staleness are current
        self.data = {"conversation": [], "goal": None, "intent": None, "timeline": [], "answer": None, "events": [], "decisions": [],
                     "board": {}, "capabilities": {}, "inventory": None, "perf": {}, "mode": None,
                     "started_utc": utc(), "busy": False}

    def update(self, **fields):
        with self.lock:
            self.data.update(fields)

    def append(self, key, item, limit=60):
        with self.lock:
            self.data[key] = (self.data[key] + [item])[-limit:]

    def snapshot(self):
        with self.lock:
            data = dict(self.data)
        if self.source:
            data.update(self.source())
        return json.loads(json.dumps(data, default=str))


class Cancelled(RuntimeError):
    pass


class Agent:
    def check_cancel(self):
        if getattr(self.live, "control", None):
            self.live.control.check()

    LLM = LLM
    intro = ("AGENT | Ask in English. Examples: 'What sensors are currently available?', 'Can you determine my "
             "position?', 'Is the device currently stationary?'. Type q to quit.")

    def __init__(self, board, readers, memory, llm, emit=print, layout_path=None, run_id=None,
                 live=None, max_actions=MAX_ACTIONS):
        self.board, self.readers, self.memory, self.llm = board, readers, memory, llm
        self.emit, self.layout_path, self.max_actions = emit, layout_path, max_actions
        self.run_id = run_id or uuid.uuid4().hex[:12]
        self.live = live or LiveView()
        self.decisions, self.server_metrics = [], None
        self.perf = {"requests": 0, "tool_calls": 0, "tool_success": 0, "tool_failed": 0,
                     "precondition_blocked": 0, "tool_latency_s": {}, "llm_fallbacks": 0,
                     "routed_by_rules": 0, "interpreted_by_llm": 0, "llm_changed_intent": 0,
                     "min_mem_available_MiB": None, "max_temp_C": None}

    # ---------- helpers ----------
    def step(self, kind, text, **data):
        if getattr(self.live, "control", None) and kind != "ANSWER":
            self.live.control.progress({"GOAL":"Understanding request", "INTERPRET":"Planning checks",
                                        "OBSERVE":"Observing hardware", "EXECUTE":"Evaluating evidence"}.get(kind, kind.title()))
        self.emit(f"[{kind}] {text}")
        self.live.append("timeline", {"utc": utc(), "kind": kind, "text": text, **data})

    def decide(self, stage, source, proposal, baseline, final, latency=None):
        """Ledger: what was proposed, what rules alone would do, and what was actually used."""
        entry = {"stage": stage, "source": source, "proposal": proposal, "rules_only": baseline,
                 "final": final, "llm_changed_outcome": source == "llm" and final != baseline,
                 "latency_s": latency}
        self.decisions.append(entry)
        self.live.append("decisions", entry)

    def resources(self):
        m = self.readers.metrics()
        mem = (m.get("MemAvailable_KiB") or 0) // 1024 or None
        temp = m.get("temp_C")
        p = self.perf
        if mem is not None:
            p["min_mem_available_MiB"] = mem if p["min_mem_available_MiB"] is None else min(mem, p["min_mem_available_MiB"])
        if temp is not None:
            p["max_temp_C"] = temp if p["max_temp_C"] is None else max(temp, p["max_temp_C"])
        out = {"mem_available_MiB": mem, "temp_C": temp, "agent_rss_MiB": (m.get("VmRSS_KiB") or 0) // 1024}
        if self.server_metrics:
            out["llm_rss_MiB"] = (self.server_metrics().get("VmRSS_KiB") or 0) // 1024
        return out

    def publish(self, ctx=None):
        self.live.update(board=self.board.snapshot(), inventory=self.board.inventory,
                         capabilities=st.capabilities(self.board, ctx.layout_present() if ctx else False),
                         perf=self.performance())

    def context(self, request_id):
        return tools.Context(self.board, self.readers, self.memory, request_id, self.run_id, self.layout_path)

    # ---------- stages ----------
    def run_tool(self, ctx, name, source):
        return self.note(ctx, name, source, tools.execute(tools.REGISTRY[name], ctx))

    def note(self, ctx, name, source, record):
        res = self.resources()
        p = self.perf
        p["tool_calls"] += 1
        p["tool_success"] += record["outcome"] == "SUCCESS"
        p["tool_failed"] += record["outcome"] in ("FAILED", "TIMEOUT", "NO_MEASUREMENT", "REJECTED")
        p["precondition_blocked"] += record["outcome"] == "PRECONDITION_FAILED"
        p["tool_latency_s"].setdefault(name, []).append(record["duration_s"])
        summary = summarize(name, record)
        self.step("EXECUTE", f"{name} [{source}] -> {record['outcome']} in {record['duration_s']} s | {summary}",
                  tool=name, source=source, outcome=record["outcome"], duration_s=record["duration_s"])
        if self.memory:
            self.memory.log_action(ctx.request_id, utc=utc(), tool=name, selection_source=source,
                                   validation="accepted", outcome=record["outcome"],
                                   failure_reason=record["failure_reason"], measurement=record["output"],
                                   duration_s=record["duration_s"], resources=res)
        self.publish(ctx)
        return record

    def observe(self, ctx):
        record = self.run_tool(ctx, "discover_hardware", "observe_step")
        events = (record["output"] or {}).get("changes") or []
        if events:
            self.report_events(events)
        return events

    def interpret(self, text):
        """Return (intent, source, raw model reply). Guard first, then clear forms, then Qwen."""
        rule = rule_intent(text)
        if self._change_request(text):
            self.decide("intent", "safety_guard", None, rule, "unsupported")
            self.step("INTERPRET", "Safety guard: request asks to change or control hardware -> unsupported",
                      source="safety_guard")
            return "unsupported", "safety_guard", None
        intent, reason = pi_router.route(text)
        if intent:
            self.perf["routed_by_rules"] += 1
            self.decide("intent", "router", None, rule, intent)
            self.step("INTERPRET", f"Clear request: routed to {intent} without the model", source="router")
            return intent, "router", None
        raw = None
        try:
            raw = intent = self.llm.classify(text)
            call = self.llm.calls[-1]
            source = "llm"
            self.perf["interpreted_by_llm"] += 1
            self.perf["llm_changed_intent"] += intent != rule
            note = "agrees" if intent == rule else f"differs (rule says {rule})"
            waited = f", after {call['cooldown_s']} s cooling" if call.get("cooldown_s", 0) >= 1 else ""
            self.step("INTERPRET", f"Needs interpretation ({reason}): {self.llm.label} intent={intent} "
                      f"({call['latency_s']} s{waited}); keyword cross-check {note}", source=source)
        except Cancelled:
            raise
        except Exception as exc:
            intent, source = rule, "rule_fallback"
            self.perf["llm_fallbacks"] += self.llm.enabled
            self.step("INTERPRET", f"LLM unavailable ({str(exc)[:80]}); keyword rule intent={intent}", source=source)
        self.decide("intent", source, raw, rule, intent, self.llm.calls[-1]["latency_s"] if source == "llm" else None)
        return intent, source, raw

    @staticmethod
    def _change_request(text):
        from rpi.pi_agent import read_only_choice
        return read_only_choice(text, "x") == "unsupported"

    def plan(self, intent, ctx):
        """Fixed evidence plan for the intent, dependencies first."""
        order = []

        def need(evidence):
            tool = tools.PRODUCER[evidence]
            if tools.evidence_ready(evidence, ctx) or tool in order:
                return
            for dep in tools.REGISTRY[tool].needs:
                need(dep)
            order.append(tool)

        for e in GOAL_EVIDENCE[intent]:
            need(e)
        order.sort(key=tools.ORDER.get)
        self.step("PLAN", "required evidence: " + ", ".join(order), source="policy", plan=order)
        return order

    def measure(self, ctx, names):
        """Read independent sensors at the same time. They are on separate buses."""
        with concurrent.futures.ThreadPoolExecutor(len(names)) as pool:
            records = list(pool.map(lambda n: tools.execute(tools.REGISTRY[n], ctx), names))
        for name, record in zip(names, records):
            self.note(ctx, name, "policy", record)

    # ---------- request ----------
    def handle(self, text, intent=None, intent_source=None):
        text = " ".join(str(text).split())[:MAX_REQUEST_CHARS]
        start = time.monotonic()
        self.perf["requests"] += 1
        request_id = self.memory.start_request(utc(), self.run_id, text) if self.memory else self.perf["requests"]
        ctx = self.context(request_id)
        self.decisions = []
        self.live.update(goal=text, intent=None, timeline=[], decisions=[], answer=None, busy=True)
        self.emit("")
        self.step("GOAL", text)
        raw, outcome, failure = None, "ANSWERED", None
        try:
            if intent is None:
                intent, intent_source, raw = self.interpret(text)
            self.check_cancel()
            self.live.update(intent=intent)
            if intent == "unsupported":
                answer = compose("unsupported", ctx, self.board)
                if intent_source == "rule_fallback" and self.llm.enabled:
                    outcome, failure = "INCOMPLETE", "language model unavailable"
                    answer = "I could not interpret this request because the language model is unavailable right now. " + answer
            else:
                self.observe(ctx)
                queue = [(n, "policy") for n in self.plan(intent, ctx)]
                checks = [n for n, _ in queue if n.startswith("check_")]
                if len(checks) > 1:
                    self.measure(ctx, checks)
                    queue = [q for q in queue if q[0] not in checks]
                while queue:
                    self.check_cancel()
                    name, source = queue.pop(0)
                    if len(ctx.attempted) >= self.max_actions:
                        self.step("VALIDATE", f"Action budget {self.max_actions} reached; skipping {name}")
                        outcome, failure = "BUDGET_EXHAUSTED", f"budget {self.max_actions}"
                        break
                    if name in ctx.attempted and source != "stale_evidence":
                        self.step("VALIDATE", f"{name} already attempted ({ctx.attempted[name]}); repeat prevented")
                        continue
                    if (self.board.inventory_age() or 0) > tools.INVENTORY_MAX_AGE_S / 2:
                        self.observe(ctx)  # a slow sensor can outlast the inventory
                    stale = tools.expired(tools.REGISTRY[name], ctx)
                    if stale:
                        ctx.refreshed.update(stale)
                        expired = [tools.PRODUCER[e] for e in stale]
                        self.step("VALIDATE", f"{', '.join(expired)} needed again: evidence expired before {name}")
                        queue[:0] = [(n, "stale_evidence") for n in expired] + [(name, source)]
                        continue
                    self.run_tool(ctx, name, source)
                self.check_cancel()
                answer = compose(intent, ctx, self.board)
                missing = [f"{t}: {ctx.attempted[t]}" for t in (tools.PRODUCER[e] for e in GOAL_EVIDENCE[intent])
                           if ctx.attempted.get(t, "SUCCESS") not in ("SUCCESS", "NO_MEASUREMENT")
                           and not (t == "compare_previous_measurements" and self.memory
                                    and self.memory.previous_board(request_id) is None)]
                if missing and outcome == "ANSWERED":
                    outcome, failure = "INCOMPLETE", "; ".join(missing)
                    answer += "\nEvidence incomplete: " + failure
        except Cancelled:
            outcome, failure, answer = "CANCELLED", "user cancelled", "Request cancelled."
        except Exception as exc:  # never leave a request half-reported
            outcome, failure = "ERROR", f"{type(exc).__name__}: {exc}"[:300]
            answer = f"Request stopped by an internal error: {failure}"
        duration = round(time.monotonic() - start, 2)
        self.step("ANSWER", f"(deterministic from live evidence; {duration} s)\n{answer}")
        res = self.resources()
        if self.memory:
            self.memory.finish_request(request_id, intent=intent, intent_source=intent_source,
                                       raw_model_proposal=raw, plan=list(ctx.attempted.items()),
                                       inventory=self.board.inventory, board=self.board.states,
                                       decisions=self.decisions,
                                       outcome=outcome, failure_reason=failure, answer=answer,
                                       duration_s=duration, resources=res)
            self.emit(f"[REMEMBER] experiment #{request_id} stored: {len(ctx.attempted)} actions, outcome {outcome}")
        self.live.update(answer=answer, busy=False)
        self.publish(ctx)
        return {"request_id": request_id, "decisions": self.decisions, "intent": intent, "intent_source": intent_source, "answer": answer,
                "outcome": outcome, "attempted": dict(ctx.attempted), "duration_s": duration}

    # ---------- hardware adaptation ----------
    def report_events(self, events):
        for e in events:
            self.live.append("events", {"utc": utc(), **e})
            if self.memory:
                self.memory.log_event(utc(), self.run_id, e["kind"], json.dumps(e))
        self.step("OBSERVE", "hardware change: " + "; ".join(describe_event(e) for e in events))

    def poll_hardware(self):
        """Passive sysfs poll. On a UWB link change, re-plan only the affected diagnostics."""
        events = self.board.update_inventory(self.readers.inventory())
        if not events:
            return None
        self.report_events(events)
        caps = st.capabilities(self.board)
        kept = [k for k in ("motion_detection", "frame_capture") if caps[k]["available"]]
        uwb = next((e for e in events if e["kind"] == "UWB_LINK_CHANGED"), None)
        self.step("ADAPT", "Capabilities now: " + ", ".join(f"{k}={'yes' if v['available'] else 'no'}"
                  for k, v in caps.items()) + ". Camera and IMU are on separate buses and are not affected"
                  + ("" if kept else " (re-verify before relying on them)"))
        if uwb is None:
            self.publish()
            return None
        goal = (f"[auto] UWB link {uwb['before']} -> {uwb['after']}: re-evaluate UWB and localization")
        return self.handle(goal, intent="adaptation", intent_source="adaptation_policy")

    def performance(self):
        lat = [c["latency_s"] for c in self.llm.calls if c["ok"]]
        p = dict(self.perf)
        p["tool_latency_s"] = {k: {"n": len(v), "mean": round(sum(v) / len(v), 3), "max": max(v)}
                               for k, v in self.perf["tool_latency_s"].items()}
        p["llm_calls"] = len(self.llm.calls)
        p["llm_failed_calls"] = sum(not c["ok"] for c in self.llm.calls)
        p["llm_cooldown_s"] = round(sum(c.get("cooldown_s", 0) for c in self.llm.calls), 1)
        p["llm_latency_s"] = {"mean": round(sum(lat) / len(lat), 2), "max": max(lat), "min": min(lat)} if lat else None
        p["success_rate"] = round(p["tool_success"] / p["tool_calls"], 3) if p["tool_calls"] else None
        return p


# ---------- deterministic presentation ----------

def describe_event(e):
    if e["kind"] == "UWB_LINK_CHANGED":
        return f"UWB link {e['before']} -> {e['after']}"
    if e["kind"] == "MEASUREMENT_INVALIDATED":
        return f"{e['sensor']} measurement invalidated (device gone)"
    return f"{e['kind']} {e.get('device') or e.get('sensor', '')} {e.get('before', '')}{' -> ' + e['after'] if 'after' in e else ''}".strip()


def summarize(name, record):
    out = record["output"]
    if out is None:
        return record["failure_reason"] or ""
    if name == "discover_hardware":
        return f"uwb_link={out['uwb_link']} serial={out['serial_nodes']} camera={out['camera_drivers']}"
    if name.startswith("check_"):
        q = out["quality"]
        extra = {"check_camera": lambda: f"luma {q.get('luma_mean')}/{q.get('luma_std')}",
                 "check_imu": lambda: f"{out['sample_count']} samples ~{out['sample_rate_hz']} Hz |a| std {q.get('acc_norm_std_g')} g",
                 "check_uwb": lambda: f"{q.get('t2_packets')} T2 packets, statuses {q.get('range_statuses')}"}[name]
        return f"{out['status']} ({out['raw_status']}) " + (extra() if record["outcome"] == "SUCCESS" else
                                                            "; ".join(out["failure_reasons"]))
    key = {"analyze_camera_quality": "assessment", "analyze_imu_stability": "assessment",
           "analyze_uwb_availability": "level", "evaluate_localization_capability": "absolute_position_possible",
           "compare_previous_measurements": "changes", "generate_system_report": "capabilities"}[name]
    value = out[key]
    if key == "capabilities":
        value = [k for k, v in value.items() if v["available"]]
    return f"{key}={value}"


def sensor_line(s):
    facts = {"camera": lambda q: f"luma mean {q.get('luma_mean')} std {q.get('luma_std')}",
             "imu": lambda q: f"|a| {q.get('acc_norm_mean_g')} g, gyro scatter {q.get('gyro_scatter_dps')} dps",
             "uwb": lambda q: f"{q.get('t2_packets')} T2 packets, level {q.get('level')}"}[s["sensor"]]
    age = f"age {s['age_s']} s" if s["age_s"] is not None else "not measured"
    detail = facts(s["quality"]) if s["valid"] else "; ".join(s["failure_reasons"])
    rate = f", {s['sample_rate_hz']} Hz" if s["valid"] and s["sample_rate_hz"] else ""
    return f"- {s['identity']['model']}: {s['status']} ({age}{rate}) - {detail}"


def compose(intent, ctx, board):
    r = ctx.results
    snap = board.snapshot()
    if intent == "unsupported":
        return ("I can only run bounded read-only diagnostics: hardware inventory, one camera frame, one second "
                "of IMU samples, four seconds of UWB packets, and analysis of those results. I do not move, "
                "configure, calibrate or command hardware, and I do not answer unrelated questions.")
    lines = []
    if intent in ("sensors", "full_diagnostic", "changes"):
        lines.append("Sensors (live, this request unless an age is shown):")
        lines += [sensor_line(snap[s]) for s in st.SENSORS]
    if intent in ("camera", "full_diagnostic", "alternative") and "analyze_camera_quality" in r:
        c = r["analyze_camera_quality"]
        lines.append(f"Camera: {c['assessment']} - {c['explanation']} (luma mean {c['luma_mean']}, std {c['luma_std']}).")
    elif intent == "camera":
        lines.append("Camera: " + sensor_line(snap["camera"])[2:])
    if intent in ("stationary", "full_diagnostic", "alternative") and "analyze_imu_stability" in r:
        m = r["analyze_imu_stability"]
        lines.append(f"Motion: {m['assessment']} over {m['window_s']} s ({m['samples']} samples): |a| std "
                     f"{m['acc_norm_std_g']} g (limit {m['limits']['acc_norm_std_g']}), gyro scatter "
                     f"{m['gyro_scatter_dps']} dps (limit {m['limits']['gyro_scatter_dps']}). Tilt from vertical "
                     f"{m['tilt_from_vertical_deg']} deg. Note: {m['caveat']}")
    elif intent == "stationary":
        lines.append("Motion: cannot decide. " + sensor_line(snap["imu"])[2:])
    if intent in ("uwb_why", "position", "alternative", "full_diagnostic", "adaptation") and "analyze_uwb_availability" in r:
        u = r["analyze_uwb_availability"]
        lines.append(f"UWB: level {u['level']} ({u['ladder']} on the evidence ladder). {u['explanation']}")
        if u["t2_packets"]:
            lines.append(f"  Evidence: {u['t2_packets']} T2 packets in 4 s (~{u['packet_rate_hz']} Hz); anchor "
                         f"range statuses {u['range_statuses']}; anchors with usable ranges: {u['anchors_with_ranges'] or 'none'}.")
        for k, v in u["range_status_meaning"].items():
            lines.append(f"  {k}: {v}.")
        if u["measurement_status"] in (st.BUSY, st.UNAVAILABLE) and u["level"] == "JLINK_CANDIDATE":
            lines.append("  Stream not verified: " + "; ".join(u["measurement_reasons"]))
        if u["tag_streaming"]:
            lines.append("  The tag itself is working; this is not evidence of a broken UWB tag.")
        lines.append(f"  To restore: {u['restore']}")
    if intent in ("position", "alternative", "full_diagnostic", "adaptation") and "evaluate_localization_capability" in r:
        loc = r["evaluate_localization_capability"]
        if loc["absolute_position_possible"]:
            lines.append("Absolute position: requirements met, but no position is reported until a solver is validated.")
        else:
            lines.append("Absolute position: NOT POSSIBLE now. Missing: " + "; ".join(loc["blocking"]) + ".")
        lines.append("What is still possible:")
        lines += ["  - " + a for a in loc["alternatives"]]
    if intent in ("changes", "full_diagnostic"):
        cmp_ = r.get("compare_previous_measurements")
        if cmp_:
            lines.append(f"Compared with experiment #{cmp_['previous_request']} recorded {cmp_['previous_utc']} "
                         f"(memory) against live data now:")
            lines += ["  - " + c for c in cmp_["changes"]] or ["  - No status changes detected."]
            lines += ["  - not compared, " + c for c in cmp_["not_compared"]]
        else:
            reason = ctx.attempted.get("compare_previous_measurements")
            lines.append("Comparison: no previous experiment with live measurements in memory." if reason is None
                         else "Comparison not made: precondition failed.")
    if intent in ("sensors", "full_diagnostic"):
        caps = st.capabilities(board, ctx.layout_present())
        lines.append("Capabilities available now: " + (", ".join(k for k, v in caps.items() if v["available"]) or "none"))
        lines.append("Not available: " + ", ".join(k for k, v in caps.items() if not v["available"]))
    return "\n".join(lines) or "No evidence could be collected; see the timeline."


# ---------- Pi entry points ----------

class LineReader:
    """Non-blocking line reads from stdin so hardware can be polled while waiting."""

    def __init__(self, fd=0):
        self.fd, self.buf, self.eof = fd, b"", False

    def readline(self, timeout):
        while b"\n" not in self.buf and not self.eof:
            ready, _, _ = select.select([self.fd], [], [], timeout)
            if not ready:
                return None
            chunk = os.read(self.fd, 4096)
            self.eof = not chunk
            self.buf += chunk
        if b"\n" in self.buf:
            line, _, self.buf = self.buf.partition(b"\n")
            return line.decode("utf8", "replace")
        if self.buf:
            line, self.buf = self.buf, b""
            return line.decode("utf8", "replace")
        return False


def interactive(agent, reader=None, poll_s=2.0):
    reader = reader or LineReader()
    print(f"{agent.intro} Hardware is polled every {poll_s:.0f} s while idle.", flush=True)
    print("MSLP_PROMPT", flush=True)
    while True:
        line = reader.readline(poll_s)
        if line is None:
            if agent.poll_hardware() is not None:
                print("MSLP_PROMPT", flush=True)
            continue
        if line is False or line.strip().lower() in ("q", "quit", "exit"):
            return
        if line.strip():
            agent.handle(line)
            print("MSLP_PROMPT", flush=True)


def cool_down(agent):
    """Wait for the CPU to cool before more unattended work. False if it stays hot."""
    temp = agent.readers.metrics().get("temp_C")
    if temp is None or temp < HOT_C:
        return True
    agent.emit(f"[CYCLES] CPU {temp:.1f} C: waiting to cool below {COOL_C:.0f} C")
    start = time.monotonic()
    while time.monotonic() - start < CYCLE_WAIT_S:
        time.sleep(5)
        if agent.readers.metrics()["temp_C"] < COOL_C:
            agent.emit(f"[CYCLES] cooled after {time.monotonic() - start:.0f} s")
            return True
    return False


def cycles(agent, count, pause_s=5.0):
    results = []
    for i in range(count):
        if not cool_down(agent):
            agent.emit(f"[CYCLES] stopped before cycle {i + 1}: CPU did not cool in {CYCLE_WAIT_S} s")
            break
        agent.poll_hardware()
        results.append(agent.handle("Run a complete hardware diagnostic"))
        if i + 1 < count:
            time.sleep(pause_s)
    ok = sum(r["outcome"] == "ANSWERED" for r in results)
    agent.emit(f"[CYCLES] {ok}/{count} cycles answered; durations "
               f"{[r['duration_s'] for r in results]}")
    return results


def main(asks=(), cycle_count=0, use_llm=True, run_model=None, port=8765, base=None, cache=None, identity="",
         make=Agent, job=None, assistant_mode=None):
    from rpi import pi_dashboard
    import pi_setup
    from rpi.pi_memory import Memory
    base = base or pi_setup.ROOT.parent
    import fcntl
    lock = open(base / "agent.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("AGENT | another agent session is already running on this Pi", flush=True)
        return 1
    memory = Memory(base / "agent_memory.sqlite3")
    board, readers, live = st.Board(), tools.default_readers(), LiveView()
    live.assistant = bool(assistant_mode)
    try:
        server = pi_dashboard.serve(live, memory, port)
        print(f"DASHBOARD | http://127.0.0.1:{port} on the Pi (forwarded by pi4.py)", flush=True)
    except OSError as exc:
        server = None
        print(f"DASHBOARD | not started: {exc}", flush=True)
    started, outcomes = {}, []

    def session(server_pid=None):
        started["at"] = time.monotonic()
        llm = make.LLM(enabled=server_pid is not None, temperature=lambda: readers.metrics().get("temp_C"))
        agent = make(board, readers, memory, llm, emit=lambda s: print(s, flush=True),
                      layout_path=base / "anchor_layout.json", live=live)
        if server_pid is not None:
            from rpi.pi_agent import metrics
            agent.perf["model_startup_s"] = round(started["at"] - started["t0"], 2)
            agent.perf["llm_server_pid"] = server_pid
            agent.server_metrics = lambda: metrics(server_pid)
            print("AGENT | preparing the model's instruction cache (about 90 s the first time, then about 1 s)...", flush=True)
            agent.perf["prompt_cache"], agent.perf["prompt_cache_s"] = llm.prepare(cache, identity)
        mode = "LLM-assisted (" + MODEL_LABEL + ")" if llm.enabled else "deterministic rules only (no LLM)"
        mode = assistant_mode or mode
        live.update(mode=mode)
        live.source = lambda: {"board": board.snapshot(), "inventory": board.inventory, "perf": agent.performance(),
                               "capabilities": st.capabilities(board, (base / "anchor_layout.json").is_file()),
                               "llm_rss_MiB": (agent.server_metrics().get("VmRSS_KiB") or 0) // 1024
                               if agent.server_metrics else None}
        print(f"AGENT | mode: {mode}; action budget {agent.max_actions}; memory {memory.path}", flush=True)
        try:
            if job:
                outcomes.extend(job(agent))
            elif asks:
                for q in asks:
                    outcomes.append(agent.handle(q)["outcome"])
                    agent.poll_hardware()
            elif cycle_count:
                done = [r["outcome"] for r in cycles(agent, cycle_count)]
                outcomes.extend(done + ["NOT_RUN"] * (cycle_count - len(done)))
            else:
                interactive(agent)
        finally:
            perf = agent.performance()
            if server_pid is not None:
                m = agent.server_metrics()
                perf["llm_server_VmHWM_MiB"] = (m.get("VmHWM_KiB") or 0) // 1024
                perf["llm_server_VmRSS_MiB"] = (m.get("VmRSS_KiB") or 0) // 1024
            perf["memory_db"] = memory.stats()
            print("PERFORMANCE | " + json.dumps(perf), flush=True)
        return True

    try:
        if use_llm and run_model is not None:
            started["t0"] = time.monotonic()
            try:
                run_model(session)
            except (SystemExit, RuntimeError, TimeoutError) as exc:
                if "at" in started:
                    print(f"AGENT | model runtime ended with: {exc}", flush=True)
                    return 1
                print(f"AGENT | local LLM could not start ({exc}); continuing with deterministic rules", flush=True)
                session(None)
        else:
            session(None)
    finally:
        if server:
            server.shutdown()
        memory.close()
        lock.close()
    return int(any(o != "ANSWERED" for o in outcomes))
