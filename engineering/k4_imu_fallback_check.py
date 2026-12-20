"""K4 IMU yedek plan (fallback) kalıcılık doğrulayıcısı (engineering.store.Store).

ROADMAP.md:131 gereği teker benzetimi yetişmezse mevcut `engineering/store.py` şemasına
HİÇ DOKUNMADAN kapatıp açma kalıcılığını ve `remember`/`recall` çift bulgu korumasını doğrular.

Kullanım:
    python3 -m engineering.k4_imu_fallback_check
    python3 -m engineering.k4_imu_fallback_check --json
    python3 -m engineering.k4_imu_fallback_check --db /yol/engineering.sqlite3
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Any

from engineering.store import Store

REQUIRED_TABLES = ("goals", "events", "experiments", "findings", "model_calls", "final_tests")


def _ro_connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def _table_stats(db_path: Path) -> dict[str, Any]:
    conn = _ro_connect(db_path)
    try:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        missing = [t for t in REQUIRED_TABLES if t not in tables]
        counts = {
            t: (conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] if t in tables else None)
            for t in REQUIRED_TABLES
        }
        dup_findings = 0
        running_experiments = 0
        if "findings" in tables:
            dup_findings = conn.execute(
                """
                SELECT COUNT(*) FROM (
                    SELECT kind, quantity, profile, statement, COUNT(*) AS c
                    FROM findings
                    GROUP BY kind, quantity, profile, statement
                    HAVING c > 1
                )
                """
            ).fetchone()[0]
        if "experiments" in tables:
            running_experiments = conn.execute(
                "SELECT COUNT(*) FROM experiments WHERE status='RUNNING'"
            ).fetchone()[0]
        return {
            "missing_tables": missing,
            "counts": counts,
            "duplicate_finding_groups": dup_findings,
            "running_experiments": running_experiments,
        }
    finally:
        conn.close()


def _run_synthetic_cycle(db_path: Path) -> dict[str, Any]:
    profile = {"device": "rpi4", "imu": "mpu6500", "synthetic_check": True}
    statement = "K4 fallback check: 600s gyro bias median vs EMA"
    evidence = {"source": "synthetic_fallback_check", "window_s": 600, "rms_ratio": 0.9071}
    conditions = {"rest_assumed": True, "horizon_s": 600}

    s1 = Store(db_path)
    try:
        goal = s1.add_goal({"state": "OPEN", "due": 0.0, "objective": "Evaluate gyro bias held for 10 minutes"})
        exp_id = s1.begin(goal["id"], "imu_fallback_check", "gyro_bias", {"horizon_s": 600})
        s1.finish(exp_id, "DONE", dataset="synthetic", duration_s=0.0, result={"note": "fallback smoke"})
        f1 = s1.remember("solution", "gyro_bias", profile, statement, True, conditions, evidence, experiment_id=exp_id)
        f2 = s1.remember("solution", "gyro_bias", profile, statement, True, conditions, evidence, experiment_id=exp_id)
        before_stats = _table_stats(db_path)
    finally:
        s1.close()

    s2 = Store(db_path)
    try:
        goals_after = s2.goals(limit=10)
        recalled = s2.recall(quantity="gyro_bias", profile=profile, kind="solution", limit=10)
        after_stats = _table_stats(db_path)
    finally:
        s2.close()

    matching = [item for item in recalled if item["statement"] == statement]
    checks = {
        "schema_intact": not after_stats["missing_tables"],
        "goal_persisted_after_reopen": any(g["id"] == goal["id"] for g in goals_after),
        "finding_persisted_after_reopen": len(matching) == 1,
        "remember_idempotent_no_duplicate": len(matching) == 1 and after_stats["duplicate_finding_groups"] == 0,
        "counts_unchanged_across_reopen": before_stats["counts"] == after_stats["counts"],
    }
    return {
        "mode": "synthetic_temp_db",
        "passed": all(checks.values()),
        "checks": checks,
        "goal_id": goal["id"],
        "experiment_id": exp_id,
        "finding_ids_written": [f1, f2],
        "matching_recalled_count": len(matching),
        "counts_before_reopen": before_stats["counts"],
        "counts_after_reopen": after_stats["counts"],
        "duplicate_finding_groups": after_stats["duplicate_finding_groups"],
    }


def run_check(db_arg: str | None = None) -> dict[str, Any]:
    if db_arg is None:
        with tempfile.TemporaryDirectory(prefix="k4_imu_fallback_") as tmp:
            return _run_synthetic_cycle(Path(tmp) / "store.db")

    src = Path(db_arg).expanduser().resolve()
    if not src.exists():
        raise FileNotFoundError(f"DB dosyası bulunamadı: {src}")

    ro_stats = _table_stats(src)
    with tempfile.TemporaryDirectory(prefix="k4_imu_fallback_copy_") as tmp:
        copy_path = Path(tmp) / src.name
        shutil.copy2(src, copy_path)
        cycle = _run_synthetic_cycle(copy_path)
        cycle["mode"] = "existing_db_readonly_plus_temp_copy"
        cycle["source_db"] = str(src)
        cycle["source_readonly_stats"] = ro_stats
        cycle["checks"]["source_schema_valid"] = not ro_stats["missing_tables"]
        cycle["checks"]["source_no_duplicate_findings"] = ro_stats["duplicate_finding_groups"] == 0
        cycle["passed"] = all(cycle["checks"].values())
        return cycle


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="K4 IMU fallback: Store kalıcılık ve çift bulgu kontrolü")
    parser.add_argument("--db", default=None, help="Opsiyonel mevcut SQLite DB yolu (salt-okunur denetlenir)")
    parser.add_argument("--json", action="store_true", help="JSON formatında yazdır")
    args = parser.parse_args()

    try:
        report = run_check(args.db)
    except Exception as exc:
        if args.json:
            print(json.dumps({"passed": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print(f"[KALDI] Hata: {exc}")
        return 1

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"[{'GEÇTİ' if report['passed'] else 'KALDI'}] Mod: {report['mode']}")
        for name, ok in report["checks"].items():
            print(f"  - {name}: {'GEÇTİ' if ok else 'KALDI'}")
        print(f"  - remember x2 sonrası bulgu: {report['matching_recalled_count']} (çift grup: {report['duplicate_finding_groups']})")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
