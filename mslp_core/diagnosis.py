"""Deterministic conclusions from recorded observations only."""
from .replay import finite


def diagnose(observations, replay):
    uwb = observations.get("uwb_health", {})
    estimates = observations.get("estimate_health", {})
    total = uwb.get("packets", 0)
    sufficient = uwb.get("packets_with_3_or_more_ok_ranges", 0)
    findings = []
    if not total:
        coverage = "NO_DATA"
        findings.append("No UWB packet evidence available.")
    elif not sufficient:
        coverage = "NONE"
        findings.append("No packet had three usable anchors. Check anchor connectivity and synchronization.")
    elif sufficient < total:
        coverage = "PARTIAL"
        findings.append("Only some packets had three usable anchors. Compare per-anchor dropouts.")
    else:
        coverage = "ALL"

    last = estimates.get("last_record") or {}
    prior = estimates.get("last_recorded_metric_estimate")
    gap = None
    if prior and finite(last.get("t_ns")) and finite(prior.get("t_ns")):
        delta = last["t_ns"] - prior["t_ns"]
        if delta >= 0:
            gap = round(delta / 1e9, 3)
    if last.get("status") == "NO_FIX":
        findings.append("Replay ended without a fix. Any previous coordinate is historical.")

    return {
        "status": "REPLAY_ANALYSIS" if replay else "NO_LIVE_METRIC_FIX",
        "live_position": None,
        "recorded_last_estimate": prior,
        "last_uwb_status": last.get("status"),
        "last_uwb_reason": last.get("reason"),
        "seconds_since_valid_at_last_uwb_record": gap,
        "three_anchor_coverage": coverage,
        "sufficient_packets": sufficient,
        "total_packets": total,
        "findings": findings,
        "ground_truth_available": False,
        "rmse_m": None,
    }
