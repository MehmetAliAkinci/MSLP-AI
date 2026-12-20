"""SYNTHETIC ablation: do model proposals improve the solutions found with the same evaluation budget?

The true bias is known, so solutions are scored against the truth on the final period, not against noise.
Run on Windows:  python engineering_bench.py
"""
import json
import math
import random
import statistics

import pc_compute
from engineering import datasets, experiments as ex, providers, solutions as sol, tools

HORIZON, BUDGET, SEEDS = 600, 24, (1, 2, 3)


def scenario(kind, seed, n=300, noise=.0235):
    """Rows every 20 s and the true value behind each."""
    rng, rows, truth, walk = random.Random(f"{kind}{seed}"), [], [], 0.0
    for i in range(n):
        temp = 26 + 2.5 * math.sin(i / 45 + seed) + i / 150
        walk += rng.gauss(0, .006)
        bias = {"constant": 1.0, "temperature": 1 + .05 * (temp - 26), "random walk": 1 + walk, "outliers": 1.0}[kind]
        extra = rng.choice((-.4, .4)) if kind == "outliers" and rng.random() < .12 else 0
        truth.append((bias, .05, -1.1))
        rows.append(sol.Row(1.8e9 + 20 * i, (bias + extra + rng.gauss(0, noise / 1.732), .05 + rng.gauss(0, noise / 1.732), -1.1 + rng.gauss(0, noise / 1.732)),
                            noise * 11 * (1.3 if extra else 1), 122, temp))
    return rows, truth


def true_error(text, rows, truth, after):
    tree, out = sol.parse(text), []
    for i, r in enumerate(rows):
        if r.t > after:
            out.append(math.dist(sol.estimate(tree, ex.history(rows, i, HORIZON), sol.Now(r.t, r.temp)), truth[i]))
    return ex.rms(out)


def main():
    helper = pc_compute.Helper()
    server, link = pc_compute.serve(helper)
    pc, results = providers.PairedPC(lambda: link), []
    try:
        for kind in ("constant", "temperature", "random walk", "outliers"):
            for seed in SEEDS:
                rows, truth = scenario(kind, seed)
                facts = datasets.characterize(datasets.Dataset("gyro_bias", "SYNTHETIC", "bench", {}, rows[:200]))
                count = {}

                def propose(board):
                    items = pc.ask(tools.proposal_messages("gyro_bias", facts, board, HORIZON), tools.PROPOSALS, 700)["solutions"]
                    count["proposed"] = len(items)
                    return [{**i, "origin": "model"} for i in items]
                row = {"scenario": kind, "seed": seed}
                for label, fn in (("search", None), ("search+model", propose)):
                    out = ex.develop(rows, HORIZON, BUDGET, seed, fn)
                    row[label] = round(true_error(out["winner"], rows, truth, out["developed_until"]), 5)
                    row[label + " winner"] = out["winner"]
                    if fn:
                        row["valid"] = sum(r["origin"] == "model" for r in out["table"])
                        row["winner origin"] = next(r["origin"] for r in out["table"] if r["solution"] == out["winner"])
                row["current"] = round(true_error(ex.INCUMBENT, rows, truth, out["developed_until"]), 5)
                results.append({**row, **count})
                print(json.dumps(results[-1]), flush=True)
        for kind in dict.fromkeys(r["scenario"] for r in results):
            part = [r for r in results if r["scenario"] == kind]
            print(kind, {k: round(statistics.fmean(r[k] for r in part), 5) for k in ("current", "search", "search+model")})
        ratio = [r["search+model"] / r["search"] for r in results]
        print("model/search error ratio: median", round(statistics.median(ratio), 3), "| better", sum(x < .98 for x in ratio), "| same", sum(.98 <= x <= 1.02 for x in ratio),
              "| worse", sum(x > 1.02 for x in ratio), "of", len(ratio))
    finally:
        pc_compute.close(server)


if __name__ == "__main__":
    main()
