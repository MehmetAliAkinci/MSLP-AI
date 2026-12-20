"""K2 wheel observations in body-frame radians per second."""

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class Window:
    t_s: float
    gyro_z_rad_s: float | None
    expected_yaw_rad_s: float | None
    flow_direction: int | None = None
    vision_quality: str = "unavailable"


TURN_RATE = 0.12
DRIFT_RATE = 0.025
RUN_LENGTH = 3
MAX_GAP_S = 1.5


def analyze(windows):
    """Flag sustained mismatches and integrate only the latest continuous residual."""
    turns, drift, conflicts = 0, 0, 0
    previous = None
    residual_rad = 0.0
    rows = []
    for window in windows:
        t, gyro, expected = window.t_s, window.gyro_z_rad_s, window.expected_yaw_rad_s
        if not math.isfinite(t) or any(value is not None and not math.isfinite(value) for value in (gyro, expected)):
            raise ValueError("Window contains a non-finite timestamp or yaw rate")
        residual = gyro - expected if gyro is not None and expected is not None else None
        flow = window.flow_direction if window.vision_quality == "good" else None
        vision_conflict = (
            flow is not None and gyro is not None and abs(gyro) >= TURN_RATE
            and flow != (1 if gyro > 0 else -1)
        )
        elapsed = t - previous["t_s"] if previous else 0.0
        continuous = previous is not None and 0 < elapsed <= MAX_GAP_S
        if not continuous or residual is None or previous["residual_rad_s"] is None:
            turns, drift, conflicts = 0, 0, 0
            residual_rad = 0.0
        else:
            residual_rad += elapsed * (residual + previous["residual_rad_s"]) / 2
            if residual * previous["residual_rad_s"] <= 0:
                turns, drift = 0, 0
        moving_unexpectedly = residual is not None and abs(residual) >= TURN_RATE
        possible_drift = residual is not None and expected == 0 and DRIFT_RATE <= abs(residual) < TURN_RATE
        turns = turns + 1 if moving_unexpectedly and not vision_conflict else 0
        drift = drift + 1 if possible_drift else 0
        conflicts = conflicts + 1 if vision_conflict else 0
        previous = {"t_s": t, "gyro_z_rad_s": gyro, "expected_yaw_rad_s": expected,
                    "flow_direction": flow, "vision_quality": window.vision_quality,
                    "residual_rad_s": residual, "accumulated_yaw_deg": round(math.degrees(residual_rad), 3)}
        rows.append(previous)

    last = previous or {}
    warnings = []
    corroborated = (turns >= RUN_LENGTH and
                    all(row["flow_direction"] == (1 if row["gyro_z_rad_s"] > 0 else -1)
                        for row in rows[-RUN_LENGTH:]))
    if last.get("gyro_z_rad_s") is None:
        status, why = "insufficient_evidence", "No trusted body-frame gyro sample."
    elif last["expected_yaw_rad_s"] is None:
        status, why = "observed_only", "No time-aligned reference command. Cannot assess unexpected turning."
    elif conflicts >= RUN_LENGTH:
        status, why = "sensor_disagreement", "Camera direction and IMU yaw disagree across three windows."
    elif turns >= RUN_LENGTH:
        status = "unexpected_turn"
        why = ("Camera and IMU corroborate sustained yaw outside the command." if corroborated
               else "IMU yaw differs from the command across three windows. Camera corroboration is missing.")
    elif drift >= RUN_LENGTH:
        status, why = "drift_warning", "A small yaw residual persisted while zero yaw was expected."
    elif last["residual_rad_s"] is not None and abs(last["residual_rad_s"]) >= DRIFT_RATE:
        status, why = "insufficient_evidence", "The latest residual needs more consistent measurements."
    else:
        status, why = "consistent", "Recent yaw is consistent with the reference command."
    if abs(residual_rad) >= math.radians(3):
        warnings.append("Accumulated yaw residual exceeds 3° in the current continuous observation.")
    if status in {"unexpected_turn", "drift_warning", "sensor_disagreement"}:
        warnings.append(why)
    return {"status": status, "reason": why, "warnings": warnings, "windows": rows,
            "accumulated_yaw_deg": last.get("accumulated_yaw_deg"), "corroborated": corroborated,
            "suspected_side": None}
