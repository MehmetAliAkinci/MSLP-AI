"""SYNTHETIC check of the verdicts: how often is "improved" claimed when it is false, and how often is a real one found?

Run:  python engineering_calibration.py 60      (datasets per scenario, uses up to 3 processes)
"""
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

from engineering import experiments as ex
from engineering_bench import HORIZON, scenario, true_error


def trial(job):
    kind, incumbent, seed = job
    rows, truth = scenario(kind, seed)
    out = ex.develop(rows, HORIZON, 24, seed, incumbent=incumbent)
    test = ex.confirm(rows, out["winner"], out["incumbent"], HORIZON, out["developed_until"])
    # Judged against the known true value on the same final period.
    better = true_error(out["winner"], rows, truth, out["developed_until"]) < true_error(incumbent, rows, truth, out["developed_until"])
    return kind, incumbent, test["verdict"], better


def main():
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    jobs = [(kind, inc, 1000 + s) for kind, inc in (("constant", "mean(history)"), ("random walk", ex.INCUMBENT), ("constant", ex.INCUMBENT), ("temperature", ex.INCUMBENT))
            for s in range(count)]
    table = {}
    with ProcessPoolExecutor(3) as pool:
        for kind, inc, verdict, better in pool.map(trial, jobs, chunksize=5):
            table.setdefault((kind, inc), Counter())[verdict + (" (truly better)" if better else " (truly not better)")] += 1
    for key, counts in table.items():
        print(key, dict(counts), flush=True)


if __name__ == "__main__":
    main()
