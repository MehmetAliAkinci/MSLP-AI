"""Score feasible strategies using completed cases from the same context."""

from dataclasses import dataclass
import math


STRATEGIES = ("short_arc", "target_arc", "observe_again")
INITIAL = 0.50
LEARNING_RATE = 0.20


@dataclass(frozen=True)
class Outcome:
    initial_m: float
    final_m: float
    reached: bool
    violation: bool = False


def reward(outcome):
    """Return None when the example cannot provide a useful comparison."""
    distances = outcome.initial_m, outcome.final_m
    if any(not math.isfinite(value) or value < 0 for value in distances) or not outcome.initial_m:
        return None
    if outcome.violation:
        return 0.0
    if outcome.reached:
        return 1.0
    return 0.5 * max(0.0, 1 - outcome.final_m / outcome.initial_m)


def update_weight(previous, score):
    return round(previous + LEARNING_RATE * (score - previous), 8)


def rank_methods(feasible, weights):
    """Ignore infeasible strategies and break equal scores in roadmap order."""
    return sorted((method for method in STRATEGIES if method in feasible),
                  key=lambda method: -weights.get(method, INITIAL))
