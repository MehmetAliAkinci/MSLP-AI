"""Synthetic K2 replay fixtures. Outcomes are opened after the first choice."""

from .plasticity import Outcome, STRATEGIES
from .wheel_perception import Window


CASES = {
    "a1": "A1 · First unexpected turn",
    "b": "B · Different turn context",
    "a2": "A2 · Return to the first context",
    "normal": "Commanded turn",
    "drift": "Gradually accumulating yaw error",
    "dark": "Unexpected turn with a dark camera",
    "conflict": "Camera and IMU disagree",
    "missing": "Turning with no reference command",
}
SOURCE = "synthetic-wheel-v1"


def observation(case):
    rates, expected, flow, quality = {
        "a1": ([0, .19, .22, .23, .24, .23], 0, 1, "good"),
        "b": ([0, -.18, -.21, -.23, -.26, -.23], 0, -1, "good"),
        "a2": ([.02, .18, .21, .20, .24, .22], 0, 1, "good"),
        "normal": ([.18, .20, .20, .22, .20, .19], .20, 1, "good"),
        "drift": ([.02, .031, .039, .047, .054, .057, .062], 0, 0, "good"),
        "dark": ([0, .19, .22, .23, .24, .23], 0, None, "dark"),
        "conflict": ([0, .19, .22, .23, .24, .23], 0, -1, "good"),
        "missing": ([0, .19, .22, .23, .24, .23], None, 1, "good"),
    }[case]
    return [Window(t, value, expected, flow, quality) for t, value in enumerate(rates)]


def context_and_candidates(evidence):
    """The simulated harness supplies feasible IDs after observation checks."""
    if not evidence["corroborated"]:
        return None, ()
    flow = evidence["windows"][-1]["flow_direction"]
    context = f"{SOURCE}:yaw-{'positive' if flow == 1 else 'negative'}"
    return context, STRATEGIES


def outcomes(case):
    if case == "a1":
        return {"short_arc": Outcome(1.0, .5, False), "target_arc": Outcome(1.0, .03, True)}
    if case == "b":
        return {"short_arc": Outcome(1.0, .04, True), "target_arc": Outcome(1.0, .6, False)}
    if case == "a2":
        return {"short_arc": Outcome(1.2, .65, False), "target_arc": Outcome(1.2, .04, True)}
    return {}
