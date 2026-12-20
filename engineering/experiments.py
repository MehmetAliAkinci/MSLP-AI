"""Reproducible, time-ordered comparison of solutions without data leakage.

Rows are split by time into development, selection and final. Every prediction uses only rows at least
`horizon_s` older than the target. Candidates are created and tuned on development, one winner is
chosen on selection, and only that winner meets the final rows, once.
"""
import hashlib
import json
import math
import random
import statistics
import time

from . import solutions as sol

MIN_FINAL, MIN_TOTAL, MAX_TARGETS, MIN_HISTORY = 20, 80, 160, 5
MIN_EFFECT = .05          # a smaller improvement is not worth a change
INCUMBENT = "median(last(5, history))"   # what the assistant already does
SEEDS = ("mean(history)", "median(history)", "mean(last(20, history))", "trimmed(0.1, history)", "huber(1.5, history)",
         "weighted(history)", "mean(inlier(3, history))", "ema(600, history)", "ema(3600, history)",
         "mean(temp_adjust(1, history))", "ema(1800, temp_adjust(1, history))")


class Insufficient(ValueError):
    pass


def dataset_id(rows):
    h = hashlib.sha256()
    for r in rows:
        h.update(json.dumps([round(r.t, 3), *r.v, r.s, r.n, r.temp]).encode())
    return h.hexdigest()[:16]


def history(rows, i, horizon_s, limit=sol.MAX_HISTORY):
    """Newest rows that are at least horizon_s older than target i."""
    end = i
    while end and rows[end - 1].t > rows[i].t - horizon_s:
        end -= 1
    return rows[max(0, end - limit):end]


def partition(rows, horizon_s, used_until=None):
    """Start of the final part and the targets in each part, without the sufficiency checks of split().
    A target has at least MIN_HISTORY rows horizon_s older than itself."""
    n = len(rows)
    cut = int(n * .75)
    if used_until is not None:
        cut = max(cut, next((i for i, r in enumerate(rows) if r.t > used_until), n))
    ready = [i for i in range(n) if len(history(rows, i, horizon_s, MIN_HISTORY)) >= MIN_HISTORY]
    dev_end = int(cut * 2 / 3)
    return cut, {"development": [i for i in ready if i < dev_end], "selection": [i for i in ready if dev_end <= i < cut],
                 "final": [i for i in ready if i >= cut]}


def split(rows, horizon_s, used_until=None):
    """Targets to predict in each part. The final part never covers a period already used for a final test."""
    n = len(rows)
    if any(b.t <= a.t for a, b in zip(rows, rows[1:])):
        raise Insufficient("Row times are not increasing")
    if n < MIN_TOTAL:
        raise Insufficient(f"{n} usable windows, at least {MIN_TOTAL} needed")
    cut, parts = partition(rows, horizon_s, used_until)
    if n - cut < MIN_FINAL:
        raise Insufficient(f"{n - cut} untouched windows for a final test, at least {MIN_FINAL} needed")
    counts = {k: len(v) for k, v in parts.items()}
    if counts["development"] < MIN_FINAL or counts["selection"] < MIN_FINAL // 2 or counts["final"] < MIN_FINAL:
        raise Insufficient(f"With a {horizon_s:.0f} s prediction gap only {counts} targets remain")
    return parts


def thin(index, limit=MAX_TARGETS):
    return index if len(index) <= limit else [index[int(k * len(index) / limit)] for k in range(limit)]


def errors(tree, rows, targets, horizon_s):
    """Distance between prediction and measurement for each target, None where it could not predict."""
    out = []
    for i in targets:
        value = sol.estimate(tree, history(rows, i, horizon_s), sol.Now(rows[i].t, rows[i].temp))
        out.append(None if value is None else math.dist(value, rows[i].v))
    return out


def rms(values):
    return math.sqrt(math.fsum(v * v for v in values) / len(values))


def block_length(values):
    """Neighbouring errors are correlated. Resample blocks at least as long as that correlation."""
    n, mean = len(values), statistics.fmean(values)
    power = math.fsum((v - mean) ** 2 for v in values)
    longest = max(3, n // 5)
    for lag in range(1, longest if power else 1):
        if math.fsum((values[i] - mean) * (values[i + lag] - mean) for i in range(n - lag)) / power < .1:
            return max(3, lag)
    return longest if power else 3


def compare(candidate, reference, rounds=1000, seed=7):
    """RMS ratio with a 95 % interval from a paired circular block bootstrap. Below 1 the candidate is better."""
    a, b = [x * x for x in candidate], [x * x for x in reference]
    n = len(a)
    if math.fsum(b) == 0:
        return {"ratio": None, "low": None, "high": None, "block": None, "n": n}
    size = block_length([x - y for x, y in zip(a, b)])
    rng, ratios, pa, pb = random.Random(seed), [], [0.0], [0.0]
    for x, y in zip(a + a, b + b):  # prefix sums make each circular block one subtraction
        pa.append(pa[-1] + x)
        pb.append(pb[-1] + y)
    for _ in range(rounds):
        sa = sb = 0.0
        for _ in range(math.ceil(n / size)):
            i = rng.randrange(n)
            sa += pa[i + size] - pa[i]
            sb += pb[i + size] - pb[i]
        ratios.append(math.sqrt(sa / sb) if sb > 0 else math.inf)
    ratios.sort()
    return {"ratio": round(math.sqrt(math.fsum(a) / math.fsum(b)), 4), "low": round(ratios[int(.025 * rounds)], 4),
            "high": round(ratios[int(.975 * rounds) - 1], 4), "block": size, "n": n}


class Local:
    """Evaluate on this machine. A remote evaluator offers the same call."""

    def __init__(self, check=lambda: None, name="this device"):
        self.check, self.name = check, name

    def evaluate(self, rows, targets, horizon_s, texts):
        out = {}
        for text in texts:
            self.check()
            start = time.perf_counter()
            found = errors(sol.parse(text), rows, targets, horizon_s)
            out[text] = {"errors": found, "cpu_ms": round(1000 * (time.perf_counter() - start) / max(1, len(targets)), 4)}
        return out


def score(result):
    e = result["errors"]
    return None if not e or any(x is None for x in e) else rms(e)


def develop(rows, horizon_s=600, budget=60, seed=1, propose=None, compute=None, used_until=None, incumbent=INCUMBENT,
            extra=(), progress=lambda text: None):
    """Create, tune and select solutions. The final rows are not even passed to the evaluator here."""
    compute = compute or Local()
    parts = split(rows, horizon_s, used_until)
    cut, incumbent = parts["final"][0], sol.canonical(incumbent)
    # Everything from the first final row on is withheld, including rows skipped as targets.
    cut = min(cut, next(i for i, r in enumerate(rows) if r.t > rows[parts["selection"][-1]].t))
    dev, sel, visible = thin(parts["development"]), thin(parts["selection"]), rows[:cut]
    rng, table, rejected, behaviour = random.Random(seed), {}, [], {}
    repeats = set()

    def add(batch):
        fresh = {}
        for text, origin, why in batch:
            try:
                key = sol.canonical(text)
            except sol.Invalid as exc:
                rejected.append({"solution": str(text)[:200], "origin": origin, "reason": str(exc)})
                continue
            if key not in table and key not in fresh and key not in repeats and len(table) + len(fresh) < budget:
                fresh[key] = (origin, why)
        for key, result in (compute.evaluate(visible, dev, horizon_s, list(fresh)) if fresh else {}).items():
            value, same = score(result), tuple(result["errors"])
            if same in behaviour:  # for example compensation without recorded temperatures
                rejected.append({"solution": key, "origin": fresh[key][0], "reason": "same results as " + behaviour[same]})
                repeats.add(key)
                continue
            behaviour[same] = key
            table[key] = {"solution": key, "origin": fresh[key][0], "why": fresh[key][1], "size": sol.size(sol.parse(key)),
                          "development_rms": None if value is None else round(value, 6), "cpu_ms": result["cpu_ms"]}
            if value is None:
                rejected.append({"solution": key, "origin": fresh[key][0], "reason": "could not predict every target"})

    def ranking():
        return sorted((r for r in table.values() if r["development_rms"] is not None),
                      key=lambda r: (r["development_rms"], r["size"], r["solution"]))

    add([("zero", "baseline", "no correction"), (incumbent, "baseline", "current method")])
    add([(t, "memory", "best in an earlier experiment") for t in extra])
    add([(t, "textbook", "standard estimator") for t in SEEDS])
    if propose:
        progress("Asking a model for solutions")
        add([(p.get("solution"), p.get("origin", "model"), str(p.get("why", ""))[:200]) for p in
             propose([{"solution": r["solution"], "rms": r["development_rms"]} for r in ranking()])])
    for _ in range(40):
        if len(table) >= budget:
            break
        progress(f"Testing solutions, {len(table)} of {budget}")
        best, batch = [sol.parse(r["solution"]) for r in ranking()[:6]], []
        for _ in range(12):
            parent = rng.choice(best)
            child = sol.mutate(parent, rng, rng.choice(best))
            if child:
                batch.append((sol.render(child), "generated", "variation of " + sol.render(parent)))
        add(batch)
    ranked = ranking()
    finalists = [r["solution"] for r in ranked[:6]]
    # Near-equal simple solutions must reach the selection step, or the preference for simplicity has nothing to choose from.
    close = [r for r in ranked if r["development_rms"] <= ranked[0]["development_rms"] * 1.02]
    finalists += [r["solution"] for r in sorted(close, key=lambda r: (r["size"], r["development_rms"]))[:3] if r["solution"] not in finalists]
    finalists += [t for t in (incumbent, "zero") if t not in finalists]
    progress("Selecting on later data")
    chosen = {k: v for k, v in compute.evaluate(visible, sel, horizon_s, finalists).items() if score(v) is not None}
    if not chosen:
        raise Insufficient("No solution could predict every selection window")
    # The current method is the default, so it is not a candidate here. The final test decides whether a
    # challenger replaces it. Otherwise a small selection set would end in a test of it against itself.
    rivals = [k for k in chosen if k not in (incumbent, "zero")] or list(chosen)
    best, order = min(rivals, key=lambda k: score(chosen[k])), []
    for key, result in chosen.items():
        versus = compare(result["errors"], chosen[best]["errors"])
        tie = key == best or (versus["low"] is not None and versus["low"] <= 1)
        table[key].update(selection_rms=round(score(result), 6), tied_with_best=tie)
        if key in rivals:
            order.append((not tie, table[key]["size"], score(result), key))
    # Where the data cannot separate solutions from the best one, take the simplest.
    return {"winner": min(order)[3], "incumbent": incumbent, "lowest_selection_rms": best, "horizon_s": horizon_s,
            "seed": seed, "budget": budget, "dataset": dataset_id(rows),
            "counts": {"development": len(dev), "selection": len(sel), "final_withheld": len(parts["final"])},
            "periods": {k: [rows[v[0]].t, rows[v[-1]].t] for k, v in parts.items()}, "developed_until": visible[-1].t,
            "table": ranking() + [r for r in table.values() if r["development_rms"] is None],
            "rejected": rejected, "executed_on": compute.name}


def confirm(rows, winner, incumbent, horizon_s, after, compute=None, long_rows=()):
    """One test of a frozen solution on rows later than everything used to create or select it."""
    compute = compute or Local()
    targets = [i for i, r in enumerate(rows) if r.t > after and len(history(rows, i, horizon_s, MIN_HISTORY)) >= MIN_HISTORY]
    if len(targets) < MIN_FINAL:
        raise Insufficient(f"{len(targets)} untouched windows, at least {MIN_FINAL} needed")
    names = list(dict.fromkeys((winner, incumbent, "zero")))
    results = compute.evaluate(rows, targets, horizon_s, names)
    if any(score(r) is None for r in results.values()):
        raise Insufficient("A solution could not predict every final window")
    floor = math.sqrt(statistics.fmean(rows[i].s ** 2 / rows[i].n for i in targets))
    versus = compare(results[winner]["errors"], results[incumbent]["errors"])
    if winner == incumbent:
        verdict = "KEEP_CURRENT"
    elif versus["low"] is not None and versus["low"] > 1:
        verdict = "REGRESSION"
    elif versus["high"] is not None and versus["high"] < 1 and versus["ratio"] <= 1 - MIN_EFFECT:
        verdict = "IMPROVED"
    else:
        verdict = "NO_MEASURABLE_IMPROVEMENT"
    metrics, drift = {}, {}
    for name, result in results.items():
        value = score(result)
        metrics[name] = {"rms": round(value, 6), "median_error": round(statistics.median(result["errors"]), 6),
                         "max_error": round(max(result["errors"]), 6), "cpu_ms": result["cpu_ms"],
                         # Removes the measurement noise of the target window itself, assuming it is white.
                         "rms_without_window_noise": round(math.sqrt(max(0, value ** 2 - floor ** 2)), 6)}
        tree, values = sol.parse(name), []
        for long in (w for w in long_rows if w.t > after):
            past = [r for r in rows if r.t <= long.t - horizon_s][-sol.MAX_HISTORY:]
            value = sol.estimate(tree, past, sol.Now(long.t, long.temp))
            if value is not None:
                values.append(math.dist(value, long.v) * 60)  # integral of a constant error over the 60 s record
        if values:
            drift[name] = {"mean_per_60s": round(statistics.fmean(values), 4), "max_per_60s": round(max(values), 4), "segments": len(values)}
    return {"verdict": verdict, "recommended": winner if verdict in ("IMPROVED", "KEEP_CURRENT") else incumbent,
            "winner": winner, "incumbent": incumbent, "versus_incumbent": versus,
            "versus_raw": compare(results[winner]["errors"], results["zero"]["errors"]),
            "metrics": metrics, "window_noise_floor": round(floor, 6), "integrated_60s": drift, "targets": len(targets),
            "period": [rows[targets[0]].t, rows[targets[-1]].t], "horizon_s": horizon_s, "dataset": dataset_id(rows)}
