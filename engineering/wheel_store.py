"""Durable, idempotent SQLite memory store for MSLP-AI K4 wheel-loss plasticity experiments.

Uses only the Python standard library. No model training and no hardware commands.
Implements ROADMAP.md K4 + Section 3 + Section 4 contracts with:
- WAL mode (for file databases), foreign_keys=ON, timeout=10, sqlite3.Row
- Startup recovery of PENDING decisions -> INTERRUPTED
- Strict data_origin isolation across context_weights and evidence_ids
- Append-only weight_history versioning
- Atomic transaction idempotency with orphan PENDING cleanup on duplicate outcomes
- Distinct EVALUATED_FROZEN state for freeze_memory=True
- Recursive forbidden-key filtering in build_context_key()
- Strict numeric validation (no bool, no NaN/Inf) in compute_reward() and JSON dumps
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sqlite3
from typing import Any

INITIAL_WEIGHT = 0.50
LEARNING_RATE = 0.20
DEFAULT_TOLERANCE_M = 0.05
TRACK_WIDTH_M = 0.40

CANDIDATES = ("fixed_short_arc", "target_arc", "reestimate_step")
TIE_BREAK_ORDER = CANDIDATES
NON_CANDIDATE_ACTIONS = frozenset({"hold_for_operator", "normal_drive"})
VALID_DATA_ORIGINS = frozenset({"synthetic", "archived_real", "real"})

FORBIDDEN_CONTEXT_KEYS = frozenset(
    {
        "phase",
        "trial_name",
        "experiment_label",
        "fault_label",
        "true_fault",
        "true_fault_side",
        "ground_truth",
        "answer_key",
        "future_distance",
        "d_end_m",
        "scenario",
        "scenario_name",
        "a1",
        "a2",
    }
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS decisions(
  decision_id TEXT PRIMARY KEY,
  session_id TEXT,
  trial_group TEXT,
  source_record TEXT NOT NULL,
  window_id TEXT NOT NULL,
  data_origin TEXT NOT NULL,
  context_key TEXT NOT NULL,
  context_json TEXT NOT NULL,
  observation_summary TEXT,
  method_version TEXT NOT NULL,
  candidates_json TEXT NOT NULL,
  selected_before TEXT NOT NULL,
  reason TEXT,
  decision_time TEXT NOT NULL,
  weights_before_json TEXT NOT NULL,
  evidence_ids_json TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'PENDING',
  skip_reason TEXT
);

CREATE TABLE IF NOT EXISTS outcomes(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  decision_id TEXT NOT NULL REFERENCES decisions(decision_id),
  source_record TEXT NOT NULL,
  window_id TEXT NOT NULL,
  method_id TEXT NOT NULL,
  method_version TEXT NOT NULL,
  d0_m REAL,
  d_end_m REAL,
  reached INTEGER,
  violation INTEGER,
  attempts INTEGER,
  outcome_source TEXT NOT NULL,
  reward REAL,
  memory_updated INTEGER NOT NULL,
  weights_after_json TEXT,
  selected_next TEXT,
  skip_reason TEXT,
  recorded_at TEXT NOT NULL,
  UNIQUE(source_record, window_id, method_id, method_version)
);

CREATE TABLE IF NOT EXISTS context_weights(
  context_key TEXT NOT NULL,
  data_origin TEXT NOT NULL,
  method_id TEXT NOT NULL,
  weight REAL NOT NULL,
  previous_weight REAL,
  update_count INTEGER NOT NULL DEFAULT 0,
  last_decision_id TEXT REFERENCES decisions(decision_id),
  updated_at TEXT NOT NULL,
  PRIMARY KEY(context_key, data_origin, method_id)
);

CREATE TABLE IF NOT EXISTS weight_history(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  context_key TEXT NOT NULL,
  data_origin TEXT NOT NULL,
  method_id TEXT NOT NULL,
  old_weight REAL NOT NULL,
  new_weight REAL NOT NULL,
  decision_id TEXT NOT NULL REFERENCES decisions(decision_id),
  reward REAL,
  recorded_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_decisions_context_origin
  ON decisions(context_key, data_origin, status);
CREATE INDEX IF NOT EXISTS idx_outcomes_decision
  ON outcomes(decision_id);
CREATE INDEX IF NOT EXISTS idx_weight_history_lookup
  ON weight_history(context_key, data_origin, method_id, id);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def dump_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _is_finite_number(value: Any) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(float(value))
    )


def _validate_data_origin(value: Any, field_name: str = "data_origin") -> str:
    if not isinstance(value, str) or value not in VALID_DATA_ORIGINS:
        raise ValueError(
            f"Invalid {field_name}: {value!r}. Expected one of {sorted(VALID_DATA_ORIGINS)}."
        )
    return value


def _validate_weights_map(weights: Any, label: str = "weights") -> dict[str, float]:
    if not isinstance(weights, dict):
        raise ValueError(f"{label} must be a dict.")
    cleaned: dict[str, float] = {}
    for key, val in weights.items():
        if not isinstance(key, str) or not key:
            raise ValueError(f"{label} keys must be non-empty strings; got {key!r}.")
        if not _is_finite_number(val):
            raise ValueError(
                f"{label}[{key!r}] must be a finite number (non-bool); got {val!r}."
            )
        cleaned[key] = float(val)
    return cleaned


def _check_forbidden_keys(obj: Any, path: str = "context") -> None:
    """Recursively inspect dict/list/tuple structures for forbidden context keys."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            key_str = str(k)
            if key_str.strip().lower() in FORBIDDEN_CONTEXT_KEYS:
                raise ValueError(f"Forbidden context key detected: {path}.{key_str}")
            _check_forbidden_keys(v, f"{path}.{key_str}")
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            _check_forbidden_keys(item, f"{path}[{idx}]")


def build_context_key(context: dict[str, Any]) -> str:
    """Validate context against forbidden keys and return canonical JSON string."""
    if not isinstance(context, dict):
        raise ValueError("context must be a dict.")
    _check_forbidden_keys(context)
    return dump_json(context)


def update_weight(old_weight: float, reward: float, lr: float = LEARNING_RATE) -> float:
    """ROADMAP Section 3 rule 5: new = old + 0.20 * (reward - old)."""
    if not _is_finite_number(old_weight) or not _is_finite_number(reward):
        raise ValueError("old_weight and reward must be finite non-bool numbers.")
    return round(float(old_weight) + lr * (float(reward) - float(old_weight)), 6)


def select_candidate(candidates: list[str] | tuple[str, ...], weights: dict[str, float]) -> str | None:
    """Pick highest-weighted candidate using deterministic ROADMAP tie-break order."""
    if not candidates:
        return None
    rank = {name: idx for idx, name in enumerate(TIE_BREAK_ORDER)}
    return max(
        candidates,
        key=lambda c: (
            round(float(weights.get(c, INITIAL_WEIGHT)), 6),
            -rank.get(c, len(TIE_BREAK_ORDER)),
            c,
        ),
    )


def is_locked_wheel_reachable(
    target_xy: tuple[float, float],
    track_width_m: float = TRACK_WIDTH_M,
    tol_m: float = DEFAULT_TOLERANCE_M,
    locked_side: str = "left",
) -> tuple[bool, float]:
    """ROADMAP Section 1: locked-wheel circular arc reachability check."""
    r = track_width_m / 2.0
    cy = r if locked_side == "left" else -r
    dist_to_center = math.hypot(target_xy[0] - 0.0, target_xy[1] - cy)
    min_gap = abs(dist_to_center - r)
    return min_gap <= tol_m, round(min_gap, 4)


def compute_reward(
    d0_m: Any,
    d_end_m: Any,
    reached: Any = None,
    violation: Any = None,
    tolerance_m: Any = DEFAULT_TOLERANCE_M,
    evidence_ok: bool = True,
    tested: bool = True,
    strict: bool = False,
) -> tuple[float | None, str | None]:
    """Compute (reward, skip_reason) per ROADMAP Section 3 rule 4.

    If strict=True, raises ValueError on bool/NaN/Inf/negative numeric inputs.
    """
    if not tested:
        return None, "untested_candidate"
    if not evidence_ok:
        return None, "missing_evidence"
    if d0_m is None or d_end_m is None or tolerance_m is None:
        if strict:
            raise ValueError("d0_m, d_end_m, and tolerance_m cannot be None.")
        return None, "invalid_distance"
    if (
        not _is_finite_number(d0_m)
        or not _is_finite_number(d_end_m)
        or not _is_finite_number(tolerance_m)
    ):
        if strict:
            raise ValueError("d0_m, d_end_m, and tolerance_m must be finite non-bool numbers.")
        return None, "invalid_distance"

    d0 = float(d0_m)
    d_end = float(d_end_m)
    tol = float(tolerance_m)

    if d0 <= 0.0 or d_end < 0.0 or tol < 0.0:
        if strict:
            raise ValueError(f"Invalid distance bounds: d0={d0}, d_end={d_end}, tol={tol}")
        return None, "invalid_distance"
    if d0 <= tol:
        return None, "already_at_target"
    if bool(violation):
        return 0.0, None
    if bool(reached) or d_end <= tol:
        return 1.0, None
    return round(0.5 * max(0.0, 1.0 - (d_end / d0)), 6), None


def _is_memory_db(path: str) -> bool:
    return path == ":memory:" or path.startswith("file::memory:")


class WheelMemoryStore:
    """Single-writer durable SQLite store for two-phase wheel-loss decision/outcome logging."""

    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        is_mem = _is_memory_db(self.path)
        if not is_mem and not self.path.startswith("file:"):
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)

        self.db = sqlite3.connect(self.path, timeout=10, uri=self.path.startswith("file:"))
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        if not is_mem:
            self.db.execute("PRAGMA journal_mode = WAL")
        self.db.executescript(SCHEMA)

        # Recover incomplete decisions from a prior crashed/interrupted process.
        with self.db:
            rows = self.db.execute(
                "SELECT decision_id FROM decisions WHERE status='PENDING' ORDER BY rowid ASC"
            ).fetchall()
            self.interrupted = [r["decision_id"] for r in rows]
            if self.interrupted:
                self.db.execute(
                    "UPDATE decisions SET status='INTERRUPTED', skip_reason='process_interrupted' "
                    "WHERE status='PENDING'"
                )

    def close(self) -> None:
        self.db.close()

    def __enter__(self) -> "WheelMemoryStore":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.close()
        return False

    # ---------- Recall (data_origin isolated) ----------
    def recall_for_context(
        self,
        context: dict[str, Any],
        candidates: list[str] | tuple[str, ...],
        data_origin: str = "synthetic",
        allowed_origins: tuple[str, ...] | list[str] | None = None,
        limit_evidence: int = 20,
    ) -> dict[str, Any]:
        context_key = build_context_key(context)
        _validate_data_origin(data_origin, "data_origin")

        if allowed_origins is None:
            origins = (data_origin,)
        else:
            origins = tuple(_validate_data_origin(o, "allowed_origins") for o in allowed_origins)
            if not origins:
                raise ValueError("allowed_origins must not be empty when provided.")

        placeholders = ",".join("?" * len(origins))
        weight_rows = self.db.execute(
            f"""
            SELECT method_id, weight, update_count, updated_at, data_origin
            FROM context_weights
            WHERE context_key=? AND data_origin IN ({placeholders})
            ORDER BY updated_at ASC, rowid ASC
            """,
            (context_key, *origins),
        ).fetchall()

        stored_weights: dict[str, float] = {}
        update_count = 0
        for row in weight_rows:
            stored_weights[row["method_id"]] = float(row["weight"])
            update_count += int(row["update_count"])

        cand_list = list(candidates)
        weights_before = {c: stored_weights.get(c, INITIAL_WEIGHT) for c in cand_list}

        ev_rows = self.db.execute(
            f"""
            SELECT decision_id
            FROM decisions
            WHERE context_key=? AND data_origin IN ({placeholders}) AND status='EVALUATED'
            ORDER BY decision_time ASC, rowid ASC
            LIMIT ?
            """,
            (context_key, *origins, int(limit_evidence)),
        ).fetchall()
        evidence_ids = [r["decision_id"] for r in ev_rows]

        return {
            "context_key": context_key,
            "data_origin": data_origin,
            "allowed_origins": list(origins),
            "weights_before": weights_before,
            "update_count": update_count,
            "evidence_ids": evidence_ids,
            "recommended": select_candidate(cand_list, weights_before),
        }

    # ---------- Phase 1: record decision BEFORE opening outcome ----------
    def record_decision(
        self,
        *,
        decision_id: str,
        source_record: str,
        window_id: str,
        context: dict[str, Any],
        method_version: str,
        candidates: list[str] | tuple[str, ...],
        selected_before: str,
        data_origin: str = "synthetic",
        session_id: str | None = None,
        trial_group: str | None = None,
        observation_summary: str | None = None,
        reason: str | None = None,
        decision_time: str | None = None,
        weights_before: dict[str, float] | None = None,
        evidence_ids: list[str] | None = None,
        skip_reason: str | None = None,
    ) -> dict[str, Any]:
        _validate_data_origin(data_origin, "data_origin")
        if not source_record or not window_id or not method_version:
            raise ValueError("source_record, window_id, and method_version must be non-empty strings.")
        cand_list = list(candidates)
        if not cand_list:
            raise ValueError("candidates must be non-empty.")
        if selected_before not in cand_list and selected_before not in NON_CANDIDATE_ACTIONS:
            raise ValueError(
                f"selected_before {selected_before!r} must be in candidates {cand_list!r} "
                f"or {sorted(NON_CANDIDATE_ACTIONS)!r}."
            )

        context_key = build_context_key(context)
        candidates_json = dump_json(cand_list)

        if weights_before is None or evidence_ids is None:
            recalled = self.recall_for_context(context, cand_list, data_origin=data_origin)
            wb = (
                recalled["weights_before"]
                if weights_before is None
                else _validate_weights_map(weights_before, "weights_before")
            )
            ev = recalled["evidence_ids"] if evidence_ids is None else list(evidence_ids)
        else:
            wb = _validate_weights_map(weights_before, "weights_before")
            ev = list(evidence_ids)

        wb_json = dump_json(wb)
        ev_json = dump_json(ev)
        dt = decision_time or utc_now()

        with self.db:
            cur = self.db.execute(
                """
                INSERT OR IGNORE INTO decisions(
                  decision_id, session_id, trial_group, source_record, window_id,
                  data_origin, context_key, context_json, observation_summary,
                  method_version, candidates_json, selected_before, reason,
                  decision_time, weights_before_json, evidence_ids_json,
                  status, skip_reason
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', ?)
                """,
                (
                    decision_id,
                    session_id,
                    trial_group,
                    source_record,
                    window_id,
                    data_origin,
                    context_key,
                    context_key,
                    observation_summary,
                    method_version,
                    candidates_json,
                    selected_before,
                    reason,
                    dt,
                    wb_json,
                    ev_json,
                    skip_reason,
                ),
            )
            is_duplicate = cur.rowcount == 0

        return {
            "decision_id": decision_id,
            "duplicate": is_duplicate,
            "decision": self.get_decision(decision_id),
        }

    # ---------- Phase 2: record outcome + atomic weight update ----------
    def record_outcome(
        self,
        *,
        decision_id: str,
        method_id: str,
        outcome_source: str = "synthetic",
        d0_m: Any = None,
        d_end_m: Any = None,
        reached: Any = None,
        violation: Any = None,
        attempts: int | None = None,
        tolerance_m: Any = DEFAULT_TOLERANCE_M,
        evidence_ok: bool = True,
        tested: bool = True,
        freeze_memory: bool = False,
        reward: Any = None,
        weights_after: dict[str, float] | None = None,
        selected_next: str | None = None,
        skip_reason: str | None = None,
        recorded_at: str | None = None,
    ) -> dict[str, Any]:
        _validate_data_origin(outcome_source, "outcome_source")
        dec_row = self.db.execute(
            "SELECT * FROM decisions WHERE decision_id=?", (decision_id,)
        ).fetchone()
        if dec_row is None:
            raise KeyError(f"Unknown decision_id: {decision_id!r}")

        source_record = dec_row["source_record"]
        window_id = dec_row["window_id"]
        method_version = dec_row["method_version"]
        context_key = dec_row["context_key"]
        data_origin = dec_row["data_origin"]
        candidates = json.loads(dec_row["candidates_json"])
        weights_before = json.loads(dec_row["weights_before_json"])

        ext_weights = None
        if weights_after is not None:
            ext_weights = _validate_weights_map(weights_after, "weights_after")
            if method_id not in ext_weights:
                raise ValueError(
                    f"method_id {method_id!r} must be present in weights_after."
                )

        if skip_reason is not None and reward is None:
            eff_reward, auto_skip = None, skip_reason
        elif reward is not None:
            if not _is_finite_number(reward):
                raise ValueError(f"reward must be a finite number (non-bool); got {reward!r}.")
            eff_reward = float(reward)
            auto_skip = None
            if not tested:
                eff_reward, auto_skip = None, "untested_candidate"
            elif not evidence_ok:
                eff_reward, auto_skip = None, "missing_evidence"
        else:
            eff_reward, auto_skip = compute_reward(
                d0_m=d0_m,
                d_end_m=d_end_m,
                reached=reached,
                violation=violation,
                tolerance_m=tolerance_m,
                evidence_ok=evidence_ok,
                tested=tested,
            )

        now = recorded_at or utc_now()

        if auto_skip is not None or eff_reward is None:
            final_status = "SKIPPED"
            memory_updated = 0
            final_skip_reason = skip_reason or auto_skip or "skipped"
        elif freeze_memory:
            final_status = "EVALUATED_FROZEN"
            memory_updated = 0
            final_skip_reason = None
        else:
            final_status = "EVALUATED"
            memory_updated = 1
            final_skip_reason = None

        reached_int = None if reached is None else int(bool(reached))
        violation_int = None if violation is None else int(bool(violation))
        attempts_int = None if attempts is None else int(attempts)

        with self.db:
            cw_rows = self.db.execute(
                "SELECT method_id, weight, update_count FROM context_weights "
                "WHERE context_key=? AND data_origin=?",
                (context_key, data_origin),
            ).fetchall()
            current_weights = {r["method_id"]: float(r["weight"]) for r in cw_rows}
            current_counts = {r["method_id"]: int(r["update_count"]) for r in cw_rows}

            if memory_updated == 1:
                if ext_weights is not None:
                    updates = dict(ext_weights)
                else:
                    old_w = current_weights.get(
                        method_id, float(weights_before.get(method_id, INITIAL_WEIGHT))
                    )
                    updates = {method_id: update_weight(old_w, eff_reward)}

                final_weights = {
                    c: current_weights.get(c, float(weights_before.get(c, INITIAL_WEIGHT)))
                    for c in candidates
                }
                final_weights.update(updates)
            else:
                updates = {}
                final_weights = {
                    c: current_weights.get(c, float(weights_before.get(c, INITIAL_WEIGHT)))
                    for c in candidates
                }

            eff_selected_next = (
                selected_next
                if selected_next is not None
                else select_candidate(candidates, final_weights)
            )
            final_weights_json = dump_json(final_weights)

            cur = self.db.execute(
                """
                INSERT OR IGNORE INTO outcomes(
                  decision_id, source_record, window_id, method_id, method_version,
                  d0_m, d_end_m, reached, violation, attempts, outcome_source,
                  reward, memory_updated, weights_after_json, selected_next,
                  skip_reason, recorded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    decision_id,
                    source_record,
                    window_id,
                    method_id,
                    method_version,
                    None if d0_m is None or not _is_finite_number(d0_m) else float(d0_m),
                    None if d_end_m is None or not _is_finite_number(d_end_m) else float(d_end_m),
                    reached_int,
                    violation_int,
                    attempts_int,
                    outcome_source,
                    eff_reward,
                    memory_updated,
                    final_weights_json,
                    eff_selected_next,
                    final_skip_reason,
                    now,
                ),
            )

            if cur.rowcount == 0:
                existing = self.db.execute(
                    """
                    SELECT * FROM outcomes
                    WHERE source_record=? AND window_id=? AND method_id=? AND method_version=?
                    """,
                    (source_record, window_id, method_id, method_version),
                ).fetchone()

                # Close orphan PENDING decision so no dangling PENDING rows remain.
                if existing["decision_id"] != decision_id and dec_row["status"] == "PENDING":
                    self.db.execute(
                        "UPDATE decisions SET status='DUPLICATE', skip_reason='duplicate_outcome' "
                        "WHERE decision_id=? AND status='PENDING'",
                        (decision_id,),
                    )

                new_status = self.db.execute(
                    "SELECT status FROM decisions WHERE decision_id=?", (decision_id,)
                ).fetchone()["status"]

                return {
                    "duplicate": True,
                    "updated": False,
                    "outcome_id": existing["id"],
                    "decision_id": decision_id,
                    "existing_decision_id": existing["decision_id"],
                    "status": new_status,
                    "attempts": existing["attempts"],
                    "reward": existing["reward"],
                    "memory_updated": False,
                    "weights_after": json.loads(existing["weights_after_json"])
                    if existing["weights_after_json"]
                    else None,
                    "selected_next": existing["selected_next"],
                    "skip_reason": "duplicate_outcome",
                }

            outcome_id = cur.lastrowid

            if memory_updated == 1:
                for mid, new_w in updates.items():
                    old_w = current_weights.get(
                        mid, float(weights_before.get(mid, INITIAL_WEIGHT))
                    )
                    new_count = current_counts.get(mid, 0) + 1
                    self.db.execute(
                        """
                        INSERT INTO context_weights(
                          context_key, data_origin, method_id, weight, previous_weight,
                          update_count, last_decision_id, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(context_key, data_origin, method_id) DO UPDATE SET
                          previous_weight = context_weights.weight,
                          weight = excluded.weight,
                          update_count = context_weights.update_count + 1,
                          last_decision_id = excluded.last_decision_id,
                          updated_at = excluded.updated_at
                        """,
                        (
                            context_key,
                            data_origin,
                            mid,
                            float(new_w),
                            float(old_w),
                            new_count,
                            decision_id,
                            now,
                        ),
                    )
                    self.db.execute(
                        """
                        INSERT INTO weight_history(
                          context_key, data_origin, method_id, old_weight, new_weight,
                          decision_id, reward, recorded_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            context_key,
                            data_origin,
                            mid,
                            float(old_w),
                            float(new_w),
                            decision_id,
                            eff_reward,
                            now,
                        ),
                    )

            self.db.execute(
                "UPDATE decisions SET status=?, skip_reason=? WHERE decision_id=?",
                (final_status, final_skip_reason, decision_id),
            )

        return {
            "duplicate": False,
            "updated": bool(memory_updated),
            "outcome_id": outcome_id,
            "decision_id": decision_id,
            "status": final_status,
            "attempts": attempts_int,
            "reward": eff_reward,
            "memory_updated": bool(memory_updated),
            "weights_after": final_weights,
            "selected_next": eff_selected_next,
            "skip_reason": final_skip_reason,
        }

    # ---------- Queries & Inspection ----------
    def get_decision(self, decision_id: str) -> dict[str, Any] | None:
        row = self.db.execute(
            "SELECT * FROM decisions WHERE decision_id=?", (decision_id,)
        ).fetchone()
        if row is None:
            return None
        outcomes = [
            self._decode_outcome(o)
            for o in self.db.execute(
                "SELECT * FROM outcomes WHERE decision_id=? ORDER BY id ASC",
                (decision_id,),
            ).fetchall()
        ]
        return {
            **dict(row),
            "context": json.loads(row["context_json"]),
            "candidates": json.loads(row["candidates_json"]),
            "weights_before": json.loads(row["weights_before_json"]),
            "evidence_ids": json.loads(row["evidence_ids_json"]),
            "outcomes": outcomes,
        }

    @staticmethod
    def _decode_outcome(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "decision_id": row["decision_id"],
            "source_record": row["source_record"],
            "window_id": row["window_id"],
            "method_id": row["method_id"],
            "method_version": row["method_version"],
            "d0_m": row["d0_m"],
            "d_end_m": row["d_end_m"],
            "reached": None if row["reached"] is None else bool(row["reached"]),
            "violation": None if row["violation"] is None else bool(row["violation"]),
            "attempts": row["attempts"],
            "outcome_source": row["outcome_source"],
            "reward": row["reward"],
            "memory_updated": bool(row["memory_updated"]),
            "weights_after": json.loads(row["weights_after_json"])
            if row["weights_after_json"]
            else None,
            "selected_next": row["selected_next"],
            "skip_reason": row["skip_reason"],
            "recorded_at": row["recorded_at"],
        }

    def list_decisions(self) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT decision_id FROM decisions ORDER BY rowid ASC"
        ).fetchall()
        return [self.get_decision(r["decision_id"]) for r in rows]

    def count_pending(self) -> int:
        return int(
            self.db.execute("SELECT COUNT(*) FROM decisions WHERE status='PENDING'").fetchone()[0]
        )

    def get_weight_history(
        self,
        context_key: str | None = None,
        data_origin: str | None = None,
        method_id: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        clauses = []
        args: list[Any] = []
        if context_key is not None:
            clauses.append("context_key=?")
            args.append(context_key)
        if data_origin is not None:
            _validate_data_origin(data_origin, "data_origin")
            clauses.append("data_origin=?")
            args.append(data_origin)
        if method_id is not None:
            clauses.append("method_id=?")
            args.append(method_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.db.execute(
            f"SELECT * FROM weight_history {where} ORDER BY id ASC LIMIT ?",
            (*args, int(limit)),
        ).fetchall()
        return [dict(r) for r in rows]

    def snapshot(self) -> dict[str, Any]:
        """Deterministic snapshot for restart-persistence verification."""
        decision_count = int(self.db.execute("SELECT COUNT(*) FROM decisions").fetchone()[0])
        outcome_count = int(self.db.execute("SELECT COUNT(*) FROM outcomes").fetchone()[0])
        history_count = int(self.db.execute("SELECT COUNT(*) FROM weight_history").fetchone()[0])
        weights: dict[str, dict[str, dict[str, Any]]] = {}
        for r in self.db.execute(
            """
            SELECT context_key, data_origin, method_id, weight, previous_weight,
                   update_count, last_decision_id
            FROM context_weights
            ORDER BY data_origin, context_key, method_id
            """
        ).fetchall():
            bucket = f"{r['data_origin']}|{r['context_key']}"
            weights.setdefault(bucket, {})[r["method_id"]] = {
                "weight": float(r["weight"]),
                "previous_weight": float(r["previous_weight"])
                if r["previous_weight"] is not None
                else None,
                "update_count": int(r["update_count"]),
                "last_decision_id": r["last_decision_id"],
            }
        return {
            "decision_count": decision_count,
            "outcome_count": outcome_count,
            "history_count": history_count,
            "pending_count": self.count_pending(),
            "weights": weights,
        }
