"""Random-walk estimators of stationary window means. No hardware dependencies."""
import math


def _variance(row, axes):
    # s² is the sum of the axis variances. Assume isotropic, independent samples.
    return max(1e-18, row.s * row.s / (axes * row.n))


def _estimate(ratio, rows, adaptive):
    first = rows[0]
    axes = len(first.v)
    if not axes:
        return ()
    invalid = (math.nan,) * axes
    state = list(first.v)
    previous = None
    for row in rows:
        if (len(row.v) != axes or row.n <= 0 or row.s < 0
                or not math.isfinite(row.t) or not math.isfinite(row.s * row.s)):
            return invalid
        if previous is None:
            reference = covariance = _variance(first, axes)
        else:
            elapsed = row.t - previous
            if elapsed <= 0 or not math.isfinite(elapsed):
                return invalid
            predicted = covariance + reference * ratio * (elapsed / 20.0)
            measurement = _variance(row, axes) if adaptive else reference
            gain = predicted / (predicted + measurement)
            for i, observed in enumerate(row.v):
                state[i] += gain * (observed - state[i])
            covariance = measurement * gain
        previous = row.t
    # A random walk's mean stays fixed over the unobserved prediction gap.
    return tuple(state)


def kalman(ratio, rows, now):
    return _estimate(ratio, rows, False)


def adaptive_kalman(ratio, rows, now):
    return _estimate(ratio, rows, True)


def candidates():
    """Tune relative process noise, since scaling P, Q and R together leaves K unchanged."""
    return [{"solution": f"{method}({ratio}, history)", "origin": "grid",
             "why": f"Q over 20 s / initial R = {ratio}"}
            for ratio in (0.01, 0.1, 0.001, 1, 10)
            for method in ("kalman", "adaptive_kalman")]
