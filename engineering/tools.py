"""The engineering tools available today, described for the registry."""
import json
import statistics
import time

from . import datasets, experiments as ex, filters, solutions as sol
from .registry import COMPUTE, READ_DEVICE, Registry, Tool, Wait

QUANTITY = {"quantity": tuple(datasets.QUANTITIES)}
WINDOW_PERIOD_S = 20


def _age(stamp):
    return max(0, time.time() - stamp)


# ---------- hardware ----------

def discover(ctx, quantity):
    inventory = ctx.readers.inventory()
    ctx.board.update_inventory(inventory)
    return {"imu": ctx.board.link_status("imu"), "uwb": ctx.board.uwb_link(), "camera": ctx.board.link_status("camera"),
            "board": inventory.get("board")}


def check_uwb(ctx, quantity):
    from rpi import pi_state as st
    raw = ctx.readers.uwb()
    ctx.check()
    state = st.from_uwb(raw, {"tool": "engineering_core", "run_id": ctx.run_id}, ctx.board.clock())
    ctx.board.record(state)
    return {"level": state["quality"].get("level") or raw["status"], "max_anchors_per_packet": raw.get("max_anchors_per_packet") or 0,
            "packets": raw.get("t2_packets") or 0, "statuses": raw.get("range_statuses") or {}}


def _uwb_ready(ctx, quantity):
    link = ctx.evidence("hardware")["uwb"]
    return None if link == "JLINK_CANDIDATE" else f"UWB tag not available ({link})"


# ---------- data ----------

def recall(ctx, quantity):
    """Earlier results first, so finished work is not repeated and known failures are not proposed again."""
    data = ctx.dataset(quantity)
    found = ctx.store.recall(quantity, data.profile)
    horizon = ctx.goal["constraints"]["horizon_s"]
    scores = ctx.store.preferences(quantity, data.profile, data.source, horizon,
                                   data.rows[0].t) if data.rows and data.profile else {}
    ranked = sorted(scores, key=lambda name: (-scores[name]["score"], name))
    usable = [name for name in ranked if scores[name]["verdict"] == "IMPROVED" and scores[name]["score"] > .5]
    other_hardware = sum(not f["applies"] for f in found)
    # Old findings without a test period remain visible but cannot seed a decision.
    for f in found:
        f["applies"] = (f["applies"] and f["conditions"].get("source") == data.source
                        and f["conditions"].get("horizon_s") == horizon)
    return {"findings": [{k: f[k] for k in ("id", "kind", "statement", "validated", "applies")} for f in found[:8]],
            "known_good": usable[:3], "preferences": scores,
            "other_hardware": other_hardware}


def inspect(ctx, quantity):
    """Is there enough data, from one configuration, with untouched rows left for a final test?"""
    data = ctx.dataset(quantity)
    out = data.summary()
    out["reference"] = datasets.QUANTITIES[quantity]["reference"]
    out["unit"] = datasets.QUANTITIES[quantity]["unit"]
    used = ctx.store.final_used_until(quantity, data.label)
    try:
        parts = ex.split(data.rows, ctx.goal["constraints"]["horizon_s"], used)
    except ex.Insufficient as exc:
        fresh = bool(data.rows) and _age(data.rows[-1].t) < 600
        if not fresh and data.label != "recorder files":
            ctx.request_samples()
        missing = max(ex.MIN_TOTAL - len(data.rows), ex.MIN_FINAL)
        raise Wait(f"{exc}. {data.label}: {len(data.rows)} windows" + (", still growing" if fresh else ", not growing"),
                   "WAITING_FOR_DATA", min(1800, max(60, missing * WINDOW_PERIOD_S / 2))) from None
    out["targets"] = {k: len(v) for k, v in parts.items()}
    return out


def noise(ctx, quantity):
    out = datasets.characterize(ctx.dataset(quantity))
    rows = ctx.dataset(quantity).rows
    ratio, temp = out.get("spread_over_noise") or 0, out.get("temperature")
    h = []
    if ratio < 1.3:
        h.append({"id": "constant", "text": "The quantity is constant within noise, so averaging more windows should help"})
    else:
        h.append({"id": "drift", "text": "The quantity changes during the recording, so recent windows should count more"})
    if temp and temp["span_c"] >= 1:
        h.append({"id": "temperature", "text": f"Temperature ({temp['span_c']} C span) explains part of the change"})
    if len(rows) > 10:
        mid = statistics.median(r.s for r in rows)
        if max(r.s for r in rows) > 2 * mid:
            h.append({"id": "outliers", "text": "Some windows are noisier, so robust or weighted estimates should help"})
    out["hypotheses"] = h
    return out


# ---------- solutions ----------

PROPOSALS = {"type": "object", "required": ["solutions"], "additionalProperties": False, "properties": {"solutions": {
    "type": "array", "minItems": 1, "maxItems": 8, "items": {"type": "object", "required": ["solution", "why"], "additionalProperties": False,
        "properties": {"solution": {"type": "string", "maxLength": 200}, "why": {"type": "string", "maxLength": 120}}}}}}


def proposal_messages(quantity, facts, board, horizon_s):
    spec = datasets.QUANTITIES[quantity]
    return [{"role": "system", "content":
             "You design estimators for sensor calibration. A solution is one expression in this language:\n" + sol.describe() +
             "\nnumber is written first, for example last(20, history). The outermost operation must return a value. At most "
             f"{sol.MAX_NODES} operations.\nValid: median(last(20, inlier(3, history)))\nValid: blend(0.5, mean(history), ema(900, history))"},
            {"role": "user", "content": json.dumps({
                "estimate": spec["title"], "unit": spec["unit"], "used_after_s_without_new_rest_data": horizon_s,
                "window_every_s": WINDOW_PERIOD_S, "data": {k: facts.get(k) for k in ("windows", "window_noise_if_white", "spread_over_noise", "temperature")},
                "tested_so_far_lower_rms_is_better": board[:8]}) +
             "\nPropose 6 different untested solutions that could have a lower error. Give a short reason for each."}]


def _filter_hint(ctx, facts):
    # Small models select a bounded additional candidate, never a verdict.
    options = {"stable": "kalman(0.003, history)", "drift": "kalman(0.3, history)",
               "variable_noise": "adaptive_kalman(0.03, history)"}
    schema = {"type": "object", "required": ["hint"], "additionalProperties": False,
              "properties": {"hint": {"type": "string", "enum": list(options)}}}
    messages = [{"role": "system", "content": "Choose stable for little drift, drift for sustained change, "
                 "or variable_noise for uneven window scatter. Return only the JSON hint."},
                {"role": "user", "content": json.dumps(facts)}]
    reply, name, location, why = ctx.router.ask("filter_hint", messages, schema, 32, ctx.goal["id"])
    hint = reply.get("hint") if reply else None
    if not isinstance(hint, str) or hint not in options:
        return None, name, location, why
    return {"solutions": [{"solution": options[hint], "why": hint}]}, name, location, why


def develop(ctx, quantity):
    data, horizon = ctx.dataset(quantity), ctx.goal["constraints"]["horizon_s"]
    facts, source = ctx.evidence("noise:" + quantity), {}

    def propose(board):
        # Full-session noise evidence can contain withheld statistics. Recompute
        # the model input from development rows only, including for the Pi hint.
        end = ex.split(data.rows, horizon, used)["development"][-1] + 1
        rows = data.rows[:end]
        summary = datasets.characterize(datasets.Dataset(quantity, data.source, data.label, data.profile, rows))
        summary["scatter_range"] = [min(r.s for r in rows), max(r.s for r in rows)]
        if ctx.router.choose("propose")[0] is None:
            reply, name, location, why = _filter_hint(ctx, summary)
        else:
            reply, name, location, why = ctx.router.ask("propose", proposal_messages(quantity, summary, board, horizon), PROPOSALS, 700, ctx.goal["id"])
        items = reply.get("solutions") if reply else None
        items = [i for i in items if isinstance(i, dict)][:8] if isinstance(items, list) else []
        source.update(name=name, location=location, reason=why, proposals=len(items))
        return filters.candidates() + [{"solution": i.get("solution"), "why": i.get("why", ""), "origin": "model"} for i in items]
    used = ctx.store.final_used_until(quantity, data.label)
    try:
        out = ex.develop(data.rows, horizon, ctx.goal["budget"]["solutions"], 1 + ctx.goal["budget"]["used"], propose, ctx.evaluator(),
                         used, extra=ctx.evidence("history:" + quantity)["known_good"], progress=ctx.progress)
    except ex.Insufficient as exc:
        raise Wait(str(exc)) from None
    out["model"] = source
    out["profile"], out["source"], out["label"] = data.profile, data.source, data.label
    table = out["table"]
    best = lambda test: min((r["development_rms"] for r in table if r["development_rms"] is not None and test(r["solution"])), default=None)
    tests = {"temperature": lambda s: "temp_adjust" in s, "drift": lambda s: any(k in s for k in ("ema", "last", "recent", "kalman")),
             "outliers": lambda s: any(k in s for k in ("median", "huber", "trimmed", "inlier", "quiet", "weighted")),
             "constant": lambda s: not any(k in s for k in ("ema", "last", "recent", "temp_adjust", "kalman"))}
    out["hypotheses"] = []
    for h in facts.get("hypotheses", []):
        with_, without = best(tests[h["id"]]), best(lambda s, t=tests[h["id"]]: not t(s) and s != "zero")
        ratio = with_ / without if with_ and without else None
        verdict = "not tested" if ratio is None else "supported" if ratio < .95 else "contradicted" if ratio > 1.05 else "no clear effect"
        out["hypotheses"].append({**h, "result": verdict, "rms_ratio": ratio and round(ratio, 3)})
    return out


def validate(ctx, quantity):
    """One test of the frozen solution on withheld, later rows. The period is then marked as used."""
    solution = ctx.evidence("solution:" + quantity)
    data = ctx.dataset(quantity)
    if data.profile != solution["profile"] or data.label != solution["label"] or data.source != solution["source"]:
        raise ValueError("The sensor configuration or data source changed after development")
    after = max(solution["developed_until"], ctx.store.final_used_until(quantity, data.label) or 0)  # a later recheck needs later data
    try:
        out = ex.confirm(data.rows, solution["winner"], solution["incumbent"], solution["horizon_s"], after,
                         ctx.evaluator(), data.long_rows)
    except ex.Insufficient as exc:
        raise Wait(str(exc)) from None
    ctx.store.use_final(quantity, data.label, out["period"], ctx.experiment_id)
    temps = [r.temp for r in data.rows if r.temp is not None and r.t <= out["period"][1]]
    out["temperature_c"] = [round(min(temps), 2), round(max(temps), 2)] if temps else None
    out["unit"], out["source"], out["profile"] = datasets.QUANTITIES[quantity]["unit"], data.source, data.profile
    now = sol.Now(data.rows[-1].t, data.rows[-1].temp)
    value = sol.estimate(sol.parse(out["recommended"]), data.rows[-sol.MAX_HISTORY:], now)
    out["current_estimate"] = [round(x, 6) for x in value]
    return out


def localization(ctx, quantity):
    """What stands between the verified parts and a measured position."""
    uwb, gyro = ctx.evidence("uwb"), ctx.evidence("validation:gyro_bias")
    missing = []
    if uwb is None or uwb["max_anchors_per_packet"] < 3:
        missing.append("Usable ranges from at least 3 UWB anchors (now " + ("no tag" if uwb is None else uwb["level"]) + ")")
    if not (ctx.layout_path and ctx.layout_path.is_file()):
        missing.append("Surveyed anchor positions")
    missing.append("A reference trajectory to measure position error")
    drift = (gyro or {}).get("integrated_60s", {}).get(gyro["recommended"]) if gyro else None
    return {"missing": missing, "heading_error_at_rest": drift,
            "imu_only": "Heading only. Position from integrated acceleration is not supported without aiding"}


def default_registry():
    heavy = {"ram_mib": 60, "cpu": "heavy"}
    return Registry([
        Tool("discover_hardware", "Read the passive hardware inventory", "hardware", discover, ("imu", "uwb", "camera"),
             resources={"ram_mib": 5, "cpu": "light"}, timeout_s=15, failures=("inventory unreadable",), permission=READ_DEVICE, valid_s=900),
        Tool("recall_findings", "Find earlier results for this quantity and configuration", "history:*", recall, ("findings", "known_good"),
             inputs=QUANTITY, resources={"ram_mib": 30, "cpu": "light"}, duration_s=5),
        Tool("inspect_dataset", "Check source, configuration, size and untouched windows", "dataset:*", inspect, ("id", "windows", "targets"),
             needs=("history:*",), inputs=QUANTITY, resources={"ram_mib": 30, "cpu": "light"}, duration_s=5, timeout_s=120,
             failures=("too little data", "mixed configuration")),
        Tool("characterize_noise", "Measure noise, drift, temperature effect and Allan deviation", "noise:*", noise, ("windows", "hypotheses"),
             needs=("dataset:*",), inputs=QUANTITY, resources=heavy, duration_s=20, timeout_s=300,
             validate=lambda o: None if o.get("enough") else "fewer than 10 windows"),
        Tool("develop_solution", "Create, tune and select estimators on earlier data", "solution:*", develop, ("winner", "table", "developed_until"),
             needs=("dataset:*", "noise:*"), inputs=QUANTITY, resources=heavy, duration_s=120, timeout_s=1800, experiment=True,
             failures=("too little data", "no valid solution"), side_effects="experiment record"),
        Tool("validate_solution", "Test the frozen solution once on withheld later data", "validation:*", validate, ("verdict", "recommended", "metrics"),
             needs=("solution:*",), inputs=QUANTITY, resources=heavy, duration_s=20, timeout_s=600, experiment=True,
             failures=("too little untouched data", "configuration changed"), side_effects="marks the test period as used",
             validate=lambda o: None if o["targets"] >= ex.MIN_FINAL else "too few test windows"),
        Tool("check_uwb", "Read the UWB tag for four seconds", "uwb", check_uwb, ("level", "max_anchors_per_packet"), needs=("hardware",),
             hardware=("uwb",), preconditions=_uwb_ready, duration_s=4, timeout_s=15, failures=("tag missing", "busy port"),
             permission=READ_DEVICE, valid_s=900),
        Tool("assess_localization", "List what is missing for a measured position", "localization", localization, ("missing",),
             needs=("hardware", "uwb", "validation:gyro_bias"), partial=True, permission=COMPUTE),
    ])
