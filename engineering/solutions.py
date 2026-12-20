"""A small, typed language for estimators of a slowly changing quantity.

A solution is text such as  median(last(20, inlier(3, history)))  and is parsed here, never executed as
code. Only the operations below exist, parameters are bounded and the size is limited, so a proposal
from a model is either a valid estimator or rejected with a reason.

history is every row measured before the prediction, oldest first. Series operations filter or adjust
rows. Estimators turn a series into one value per axis. They can be nested and blended freely.
"""
import math
import re
import statistics
from dataclasses import dataclass

from . import filters

MAX_NODES, MAX_TEXT, MAX_HISTORY = 12, 300, 720
S, V = "series", "value"


class Invalid(ValueError):
    pass


@dataclass(frozen=True)
class Row:
    t: float              # seconds, epoch
    v: tuple              # one value per axis
    s: float = 1.0        # sample scatter in this window (all axes combined)
    n: int = 1            # samples averaged
    temp: float = None    # sensor temperature in C, if recorded


@dataclass(frozen=True)
class Now:
    """What is known at prediction time without using the value being predicted."""
    t: float
    temp: float = None


def _median(rows):
    return tuple(statistics.median(a) for a in zip(*(r.v for r in rows)))


def _mean(rows, weights=None):
    if weights is None:
        return tuple(math.fsum(a) / len(rows) for a in zip(*(r.v for r in rows)))
    total = math.fsum(weights)
    return tuple(math.fsum(w * x for w, x in zip(weights, a)) / total for a in zip(*(r.v for r in rows)))


def _last(n, rows, now):
    return rows[-int(n):]


def _recent(seconds, rows, now):
    return [r for r in rows if r.t >= rows[-1].t - seconds]


def _inlier(k, rows, now):
    """Drop rows more than k robust standard deviations from the median on any axis."""
    centre = _median(rows)
    scale = [1.4826 * statistics.median(abs(r.v[i] - c) for r in rows) for i, c in enumerate(centre)]
    kept = [r for r in rows if all(d == 0 or abs(x - c) <= k * d for x, c, d in zip(r.v, centre, scale))]
    return kept if len(kept) >= 3 else rows


def _quiet(fraction, rows, now):
    """Keep the given fraction of rows with the least scatter, in time order."""
    limit = sorted(r.s for r in rows)[max(0, math.ceil(fraction * len(rows)) - 1)]
    return [r for r in rows if r.s <= limit]


def _temp_adjust(min_span, rows, now):
    """Fit a line against temperature and move rows to the current one. No change without enough span."""
    if now.temp is None or len(rows) < 5 or any(r.temp is None for r in rows):
        return rows
    temps = [r.temp for r in rows]
    if max(temps) - min(temps) < min_span:
        return rows
    centre, mid = _mean(rows), statistics.fmean(temps)
    power = math.fsum((x - mid) ** 2 for x in temps)
    slope = [math.fsum((r.temp - mid) * (r.v[i] - c) for r in rows) / power for i, c in enumerate(centre)]
    return [Row(r.t, tuple(x + b * (now.temp - r.temp) for x, b in zip(r.v, slope)), r.s, r.n, now.temp) for r in rows]


def _trimmed(p, rows, now):
    cut = int(p * len(rows))
    return tuple(statistics.fmean(sorted(a)[cut:len(rows) - cut]) for a in zip(*(r.v for r in rows)))


def _huber(k, rows, now):
    out = []
    for axis in zip(*(r.v for r in rows)):
        x = statistics.median(axis)
        scale = 1.4826 * statistics.median(abs(a - x) for a in axis)
        for _ in range(20 if scale else 0):
            w = [min(1.0, k * scale / abs(a - x)) if a != x else 1.0 for a in axis]
            new = math.fsum(i * a for i, a in zip(w, axis)) / math.fsum(w)
            if abs(new - x) < 1e-9:
                break
            x = new
        out.append(x)
    return tuple(out)


def _weighted(rows, now):
    return _mean(rows, [r.n / max(r.s, 1e-9) ** 2 for r in rows])


def _ema(tau, rows, now):
    return _mean(rows, [math.exp(-(rows[-1].t - r.t) / tau) for r in rows])


def _blend(w, a, b, now):
    return tuple(w * x + (1 - w) * y for x, y in zip(a, b))


# name: (result, parameter (low, high, whole number) or None, argument types, function, meaning)
OPS = {
    "history": (S, None, (), None, "all earlier windows"),
    "last": (S, (1, 512, True), (S,), _last, "newest n windows"),
    "recent": (S, (30, 86400, False), (S,), _recent, "windows from the newest s seconds"),
    "inlier": (S, (1.5, 8, False), (S,), _inlier, "drop outliers beyond k robust deviations"),
    "quiet": (S, (.2, 1, False), (S,), _quiet, "keep this fraction with least noise"),
    "temp_adjust": (S, (.2, 20, False), (S,), _temp_adjust, "linear temperature compensation if the span is at least this many C"),
    "zero": (V, None, (), None, "no correction"),
    "mean": (V, None, (S,), lambda rows, now: _mean(rows), "arithmetic mean"),
    "median": (V, None, (S,), lambda rows, now: _median(rows), "median per axis"),
    "trimmed": (V, (.05, .4, False), (S,), _trimmed, "mean without this fraction at each end"),
    "huber": (V, (.5, 4, False), (S,), _huber, "Huber estimate with tuning k"),
    "weighted": (V, None, (S,), _weighted, "inverse variance weighted mean"),
    "ema": (V, (30, 86400, False), (S,), _ema, "exponential average with time constant in s"),
    "kalman": (V, (.0001, 100, False), (S,), filters.kalman, "random walk, Q per 20 s / initial R, fixed measurement noise"),
    "adaptive_kalman": (V, (.0001, 100, False), (S,), filters.adaptive_kalman, "random walk, same ratio, R from each window's scatter and count"),
    "blend": (V, (.05, .95, False), (V, V), _blend, "w * first + (1 - w) * second"),
}
TOKEN = re.compile(r"\s*([a-z_]+|[0-9]+(?:\.[0-9]+)?|[(),])")


def parse(text):
    """Text to a nested tuple. Raises Invalid for anything outside the language."""
    if not isinstance(text, str) or len(text) > MAX_TEXT:
        raise Invalid(f"expected text of at most {MAX_TEXT} characters")
    tokens, at, text = [], 0, text.strip()
    while at < len(text):
        m = TOKEN.match(text, at)
        if not m:
            raise Invalid(f"unexpected character at {at}")
        tokens.append(m[1])
        at = m.end()
    tokens.reverse()
    used = [0]

    def take(want=None):
        if not tokens or (want and tokens[-1] != want):
            raise Invalid(f"expected {want or 'more text'}, got {tokens[-1] if tokens else 'the end'}")
        return tokens.pop()

    def node():
        name = take()
        if name not in OPS:
            raise Invalid(f"unknown operation {name}")
        used[0] += 1
        if used[0] > MAX_NODES:
            raise Invalid(f"more than {MAX_NODES} operations")
        _, limits, wanted, _, _ = OPS[name]
        if not limits and not wanted:
            return (name, None)
        take("(")
        value = None
        if limits:
            try:
                value = float(take())
            except ValueError:
                raise Invalid(f"{name} needs a number first") from None
            low, high, whole = limits
            if not low <= value <= high or (whole and value != int(value)):
                raise Invalid(f"{name} parameter {value:g} is outside {low:g} to {high:g}" + (" (whole number)" if whole else ""))
            value = int(value) if whole else float(f"{value:.6g}")
        args = []
        for i, kind in enumerate(wanted):
            if limits or i:
                take(",")
            arg = node()
            if OPS[arg[0]][0] != kind:
                raise Invalid(f"{name} needs a {kind}, got {arg[0]}")
            args.append(arg)
        take(")")
        return (name, value, *args)

    tree = node()
    if tokens:
        raise Invalid("text after the end of the solution")
    if OPS[tree[0]][0] != V:
        raise Invalid("a solution must end in an estimator such as mean or median")
    return tree


def render(tree):
    name, value, *args = tree
    inside = ([f"{value:g}"] if value is not None else []) + [render(a) for a in args]
    return name + (f"({', '.join(inside)})" if inside else "")


def canonical(text):
    return render(parse(text))


def size(tree):
    return 1 + sum(size(a) for a in tree[2:])


def describe():
    """The language as text, generated from the same table that validates it."""
    out = []
    for name, (kind, limits, args, _, meaning) in OPS.items():
        inside = ([f"number {limits[0]:g}-{limits[1]:g}"] if limits else []) + list(args)
        out.append(f"{name}{'(' + ', '.join(inside) + ')' if inside else ''} -> {kind}: {meaning}")
    return "\n".join(out)


def estimate(tree, history, now):
    """One value per axis, or None when there is no history to use."""
    if not history:
        return None

    def run(node):
        name, value, *args = node
        if name == "history":
            return history
        if name == "zero":
            return (0.0,) * len(history[0].v)
        parts = [run(a) for a in args]
        return OPS[name][3](*([value] if value is not None else []), *parts, now)

    out = run(tree)
    return out if all(math.isfinite(x) for x in out) else None


# ---------- generating new solutions from old ones ----------

def _replace(tree, path, new):
    if not path:
        return new
    i = path[0]
    return tree[:i] + (_replace(tree[i], path[1:], new),) + tree[i + 1:]


def _walk(tree, path=()):
    yield path, tree
    for i, arg in enumerate(tree[2:], 2):
        yield from _walk(arg, path + (i,))


def _parameter(name, rng):
    if not OPS[name][1]:
        return None
    low, high, whole = OPS[name][1]
    value = math.exp(rng.uniform(math.log(low), math.log(high)))
    return int(round(value)) if whole else float(f"{value:.3g}")


def mutate(tree, rng, other=None):
    """A valid neighbour: changed parameter, inserted, removed or swapped operation, or a blend."""
    for _ in range(30):
        path, node = rng.choice(list(_walk(tree)))
        name, value, *args = node
        kind = OPS[name][0]
        move = rng.choice(("parameter", "parameter", "insert", "remove", "swap", "blend"))
        if move == "parameter" and value is not None:
            low, high, whole = OPS[name][1]
            changed = min(high, max(low, value * rng.choice((.5, .7, .85, 1.2, 1.5, 2))))
            new = (name, int(round(changed)) if whole else float(f"{changed:.3g}"), *args)
        elif move == "insert" and kind == S:
            op = rng.choice([k for k, o in OPS.items() if o[0] == S and o[2]])
            new = (op, _parameter(op, rng), node)
        elif move == "remove" and kind == S and args:
            new = args[0]
        elif move == "swap" and kind == V and len(args) == 1:
            op = rng.choice([k for k, o in OPS.items() if o[0] == V and o[2] == (S,) and k != name])
            new = (op, _parameter(op, rng), *args)
        elif move == "blend" and other is not None and not path and other != tree:
            new = ("blend", .5, tree, other)
        else:
            continue
        text = render(_replace(tree, path, new))
        try:
            if text != render(tree):
                return parse(text)
        except Invalid:
            continue
    return None
