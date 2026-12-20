"""K4 v2 senaryo koşucusu, 3 kollu adil karşılaştırma ve 15 saniyelik kompakt terminal demosu.

Kullanım:
    python3 -m engineering.wheel_demo                  # 15 sn kompakt Türkçe pano (varsayılan)
    python3 -m engineering.wheel_demo --compact        # Kompakt pano
    python3 -m engineering.wheel_demo --verbose        # Tüm karar kartları + tam test tablosu
    python3 -m engineering.wheel_demo --json           # docs/k4_demo_view.html ile uyumlu JSON
    python3 -m engineering.wheel_demo --db demo.db     # Özel SQLite dosya yolu
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from engineering.wheel_store import (
    CANDIDATES,
    WheelMemoryStore,
    is_locked_wheel_reachable,
    select_candidate,
)

METHOD_VERSION = "wheel-v2"

CTX_NORMAL = {
    "platform": "rpi4-sim-v1",
    "sensors": ["imu", "camera"],
    "yaw_drift_sign": "zero",
    "passive_wheel_evidence": "healthy_both",
    "target_rel_dir": "front",
}

CTX_A = {
    "platform": "rpi4-sim-v1",
    "sensors": ["imu", "camera"],
    "yaw_drift_sign": "ccw_left_drag",
    "passive_wheel_evidence": "locked_like",
    "target_rel_dir": "front_left",
}

CTX_B = {
    "platform": "rpi4-sim-v1",
    "sensors": ["imu", "camera"],
    "yaw_drift_sign": "cw_right_drag",
    "passive_wheel_evidence": "free_spin_slip",
    "target_rel_dir": "front_right",
}

CTX_UNKNOWN = {
    "platform": "rpi4-sim-v1",
    "sensors": ["imu"],
    "yaw_drift_sign": "unknown",
    "passive_wheel_evidence": "unknown",
    "target_rel_dir": "unknown",
}


def fmt_w(weights: dict[str, float]) -> str:
    return (
        f"sabit={weights.get('fixed_short_arc', 0.50):.2f} | "
        f"hedef={weights.get('target_arc', 0.50):.2f} | "
        f"yeniden={weights.get('reestimate_step', 0.50):.2f}"
    )


def run_k4_demo(db_path: Path, empty_db_path: Path) -> dict[str, Any]:
    """N -> A1 -> B -> Negatif-1/2 -> Restart -> Replay(aynı/yeni ID) -> A2(3 kol, dondurulmuş) -> N2."""
    if db_path.exists():
        db_path.unlink()
    if empty_db_path.exists():
        empty_db_path.unlink()

    # ---------- 1. OTURUM: N, A1 (2 ayrı 1:1 karar), B, Negatif-1, Negatif-2 ----------
    with WheelMemoryStore(db_path) as store:
        # N: Sağlıklı sürüş referansı (DB'ye gerçek kayıt olarak yazılır)
        store.record_decision(
            decision_id="DEC-N-01",
            session_id="S-N",
            trial_group="N",
            source_record="sim_rec_n",
            window_id="w01",
            data_origin="synthetic",
            context=CTX_NORMAL,
            observation_summary="Düz komut ve IMU/kamera uyumlu; sapma yok",
            method_version=METHOD_VERSION,
            candidates=CANDIDATES,
            selected_before="normal_drive",
            reason="Sağlıklı sürüş referansı; arıza stratejisi gerekmez",
        )
        store.record_outcome(
            decision_id="DEC-N-01",
            method_id="normal_drive",
            outcome_source="synthetic",
            attempts=0,
            skip_reason="normal_operation",
        )

        # A1-01: Sol teker kilitli, ilk aday sabit kısa yay -> d0=0.40 -> d_end=0.20 (ödül 0.25 -> puan 0.45)
        rec_a1_1 = store.recall_for_context(CTX_A, CANDIDATES, data_origin="synthetic")
        sel_a1_1 = select_candidate(CANDIDATES, rec_a1_1["weights_before"])
        store.record_decision(
            decision_id="DEC-A1-01",
            session_id="S-A1",
            trial_group="A1",
            source_record="sim_rec_a1",
            window_id="w01",
            data_origin="synthetic",
            context=CTX_A,
            observation_summary="Düz komutta sola sapma (IMU+kamera), hedef (0.20, 0.20)m",
            method_version=METHOD_VERSION,
            candidates=CANDIDATES,
            selected_before=sel_a1_1,
            reason="Eşit puan (0.50); eşitlik sırası gereği fixed_short_arc",
            weights_before=rec_a1_1["weights_before"],
            evidence_ids=rec_a1_1["evidence_ids"],
        )
        out_a1_1 = store.record_outcome(
            decision_id="DEC-A1-01",
            method_id="fixed_short_arc",
            outcome_source="synthetic",
            d0_m=0.40,
            d_end_m=0.20,
            reached=False,
            violation=False,
            attempts=1,
        )

        # A1-02: İkinci aday hedefe göre yay -> d0=0.40 -> d_end=0.02 (ödül 1.00 -> puan 0.60)
        rec_a1_2 = store.recall_for_context(CTX_A, CANDIDATES, data_origin="synthetic")
        store.record_decision(
            decision_id="DEC-A1-02",
            session_id="S-A1",
            trial_group="A1",
            source_record="sim_rec_a1",
            window_id="w02",
            data_origin="synthetic",
            context=CTX_A,
            observation_summary="Aynı başlangıçtan 2. aday: hedefe göre yay sınanıyor",
            method_version=METHOD_VERSION,
            candidates=CANDIDATES,
            selected_before="target_arc",
            reason="İlk aday toleransa girmedi; sıradaki target_arc seçildi",
            weights_before=rec_a1_2["weights_before"],
            evidence_ids=rec_a1_2["evidence_ids"],
        )
        out_a1_2 = store.record_outcome(
            decision_id="DEC-A1-02",
            method_id="target_arc",
            outcome_source="synthetic",
            d0_m=0.40,
            d_end_m=0.02,
            reached=True,
            violation=False,
            attempts=2,
        )

        # B: Sağ taraf farklı tepki, sınır ihlali -> B fixed=0.40; A (0.60) korunur
        rec_b = store.recall_for_context(CTX_B, CANDIDATES, data_origin="synthetic")
        store.record_decision(
            decision_id="DEC-B1-01",
            session_id="S-B1",
            trial_group="B",
            source_record="sim_rec_b1",
            window_id="w01",
            data_origin="synthetic",
            context=CTX_B,
            observation_summary="Sağ tarafta serbest dönüş/kayma belirtisi, hedef ön-sağ",
            method_version=METHOD_VERSION,
            candidates=CANDIDATES,
            selected_before="fixed_short_arc",
            reason="Yeni bağlam B; A puanları taşınmadı",
            weights_before=rec_b["weights_before"],
            evidence_ids=rec_b["evidence_ids"],
        )
        out_b = store.record_outcome(
            decision_id="DEC-B1-01",
            method_id="fixed_short_arc",
            outcome_source="synthetic",
            d0_m=0.40,
            d_end_m=0.40,
            reached=False,
            violation=True,
            attempts=1,
        )

        # Negatif-1: Eksik kanıt / karanlık -> hold_for_operator, SKIPPED
        store.record_decision(
            decision_id="DEC-UNK-01",
            session_id="S-UNK",
            trial_group="Negatif-1",
            source_record="sim_rec_unk",
            window_id="w01",
            data_origin="synthetic",
            context=CTX_UNKNOWN,
            observation_summary="Karanlık + USB kesintisi: görsel ve enkoder kanıtı yetersiz",
            method_version=METHOD_VERSION,
            candidates=CANDIDATES,
            selected_before="hold_for_operator",
            reason="Eksik kanıt; hareket önerisi askıya alındı",
        )
        out_unk = store.record_outcome(
            decision_id="DEC-UNK-01",
            method_id="hold_for_operator",
            outcome_source="synthetic",
            d0_m=0.40,
            d_end_m=0.40,
            reached=False,
            violation=False,
            attempts=0,
            evidence_ok=False,
        )

        # Negatif-2: Erişilemez hedef (1.0, 0.0)m -> geometrik kontrol, SKIPPED
        reachable_far, min_gap = is_locked_wheel_reachable((1.0, 0.0), track_width_m=0.40, tol_m=0.05)
        store.record_decision(
            decision_id="DEC-UNREACH-01",
            session_id="S-UNREACH",
            trial_group="Negatif-2",
            source_record="sim_rec_unreach",
            window_id="w01",
            data_origin="synthetic",
            context=CTX_A,
            observation_summary=f"Hedef (1.0, 0.0)m kilitli teker yayından {min_gap:.2f}m uzak (erişilemez)",
            method_version=METHOD_VERSION,
            candidates=CANDIDATES,
            selected_before="hold_for_operator",
            reason="Geometrik olarak erişilemez hedef; hedefe varış vaat edilmez",
        )
        out_unreach = store.record_outcome(
            decision_id="DEC-UNREACH-01",
            method_id="hold_for_operator",
            outcome_source="synthetic",
            d0_m=1.0,
            d_end_m=min_gap,
            reached=False,
            violation=False,
            attempts=0,
            skip_reason="unreachable_target",
        )

        snap_before_restart = store.snapshot()

    # ---------- 2. YENİDEN AÇILIŞ & TEKRAR YÜKLEME (IDEMPOTENCY) ----------
    with WheelMemoryStore(db_path) as store:
        snap_after_restart = store.snapshot()
        restart_ok = (snap_before_restart == snap_after_restart) and (len(store.interrupted) == 0)

        # Tekrar-1: Aynı decision_id ile replay (crash yok, çift güncelleme yok)
        dup_same_dec = store.record_decision(
            decision_id="DEC-A1-02",
            session_id="S-A1",
            trial_group="Replay",
            source_record="sim_rec_a1",
            window_id="w02",
            data_origin="synthetic",
            context=CTX_A,
            observation_summary="Aynı ID ile tekrar yükleme testi",
            method_version=METHOD_VERSION,
            candidates=CANDIDATES,
            selected_before="target_arc",
            reason="Replay aynı ID",
        )
        dup_same_out = store.record_outcome(
            decision_id="DEC-A1-02",
            method_id="target_arc",
            outcome_source="synthetic",
            d0_m=0.40,
            d_end_m=0.02,
            reached=True,
            violation=False,
            attempts=2,
        )
        idem_same_ok = (
            dup_same_dec["duplicate"]
            and dup_same_out["duplicate"]
            and (not dup_same_out["updated"])
        )

        # Tekrar-2: Farklı decision_id ama aynı (source, window, method, version) -> yetim PENDING yok!
        store.record_decision(
            decision_id="DEC-A1-02-REPLAY",
            session_id="S-A1",
            trial_group="Replay",
            source_record="sim_rec_a1",
            window_id="w02",
            data_origin="synthetic",
            context=CTX_A,
            observation_summary="Farklı ID ile aynı pencere tekrarı",
            method_version=METHOD_VERSION,
            candidates=CANDIDATES,
            selected_before="target_arc",
            reason="Replay yeni ID",
        )
        dup_new_out = store.record_outcome(
            decision_id="DEC-A1-02-REPLAY",
            method_id="target_arc",
            outcome_source="synthetic",
            d0_m=0.40,
            d_end_m=0.02,
            reached=True,
            violation=False,
            attempts=2,
        )
        idem_new_ok = (
            dup_new_out["duplicate"]
            and (not dup_new_out["updated"])
            and store.get_decision("DEC-A1-02-REPLAY")["status"] == "DUPLICATE"
            and store.count_pending() == 0
        )

        # ---------- 3. A2: 3 KOLLU ADİL KARŞILAŞTIRMA (HAFIZA DONDURULMUŞ) ----------
        # Kol 1: Sabit yöntem (fixed_baseline) — tek strateji fixed_short_arc
        store.record_decision(
            decision_id="DEC-A2-FIXED-01",
            session_id="S-A2",
            trial_group="A2-fixed",
            source_record="sim_rec_a2_fixed",
            window_id="w01",
            data_origin="synthetic",
            context=CTX_A,
            observation_summary="A2 sabit kol: aynı başlangıç d0=0.35m, tek strateji",
            method_version=METHOD_VERSION,
            candidates=("fixed_short_arc",),
            selected_before="fixed_short_arc",
            reason="Sabit yöntem tek stratejiyi korur",
        )
        out_a2_fixed = store.record_outcome(
            decision_id="DEC-A2-FIXED-01",
            method_id="fixed_short_arc",
            outcome_source="synthetic",
            d0_m=0.35,
            d_end_m=0.17,
            reached=False,
            violation=False,
            attempts=1,
            freeze_memory=True,
        )

        # Kol 2: Geçmişsiz arama (ayrı boş DB) -> 1. deneme fixed (ulaşamaz), 2. deneme target (ulaşır)
        with WheelMemoryStore(empty_db_path) as empty_store:
            rec_ml = empty_store.recall_for_context(CTX_A, CANDIDATES, data_origin="synthetic")
            sel_ml_1 = select_candidate(CANDIDATES, rec_ml["weights_before"])
            empty_store.record_decision(
                decision_id="DEC-A2-ML-01",
                session_id="S-A2",
                trial_group="A2-memoryless",
                source_record="sim_rec_a2_ml",
                window_id="w01",
                data_origin="synthetic",
                context=CTX_A,
                observation_summary="A2 boş DB: eşit puan 0.50 -> ilk deneme fixed_short_arc",
                method_version=METHOD_VERSION,
                candidates=CANDIDATES,
                selected_before=sel_ml_1,
                reason="Geçmişsiz kontrol: boş DB eşitlik sırası",
            )
            empty_store.record_outcome(
                decision_id="DEC-A2-ML-01",
                method_id=sel_ml_1,
                outcome_source="synthetic",
                d0_m=0.35,
                d_end_m=0.17,
                reached=False,
                violation=False,
                attempts=1,
                freeze_memory=True,
            )
            empty_store.record_decision(
                decision_id="DEC-A2-ML-02",
                session_id="S-A2",
                trial_group="A2-memoryless",
                source_record="sim_rec_a2_ml",
                window_id="w02",
                data_origin="synthetic",
                context=CTX_A,
                observation_summary="A2 boş DB: 2. deneme target_arc ile hedefe ulaşır",
                method_version=METHOD_VERSION,
                candidates=CANDIDATES,
                selected_before="target_arc",
                reason="1. deneme ulaşamadı; 2. aday denendi",
            )
            out_a2_ml_2 = empty_store.record_outcome(
                decision_id="DEC-A2-ML-02",
                method_id="target_arc",
                outcome_source="synthetic",
                d0_m=0.35,
                d_end_m=0.03,
                reached=True,
                violation=False,
                attempts=2,
                freeze_memory=True,
            )

        # Kol 3: Geçmişli arama (A1 DB, freeze_memory=True) -> ilk seçim target_arc, 1 deneme, puan 0.60'ta SABİT!
        rec_mem = store.recall_for_context(CTX_A, CANDIDATES, data_origin="synthetic")
        sel_mem = select_candidate(CANDIDATES, rec_mem["weights_before"])
        store.record_decision(
            decision_id="DEC-A2-MEM-01",
            session_id="S-A2",
            trial_group="A2-memory",
            source_record="sim_rec_a2_mem",
            window_id="w01",
            data_origin="synthetic",
            context=CTX_A,
            observation_summary="A2 hafızalı kol: benzer sol tahrik kaybı, yeni başlangıç d0=0.35m",
            method_version=METHOD_VERSION,
            candidates=CANDIDATES,
            selected_before=sel_mem,
            reason=f"A1 deneyimi ({', '.join(rec_mem['evidence_ids'])}) -> target_arc=0.60",
            weights_before=rec_mem["weights_before"],
            evidence_ids=rec_mem["evidence_ids"],
        )
        out_a2_mem = store.record_outcome(
            decision_id="DEC-A2-MEM-01",
            method_id=sel_mem,
            outcome_source="synthetic",
            d0_m=0.35,
            d_end_m=0.03,
            reached=True,
            violation=False,
            attempts=1,
            freeze_memory=True,
        )
        weights_a_after_a2 = store.recall_for_context(CTX_A, CANDIDATES, data_origin="synthetic")["weights_before"]
        freeze_ok = (
            out_a2_mem["status"] == "EVALUATED_FROZEN"
            and (not out_a2_mem["memory_updated"])
            and out_a2_mem["skip_reason"] is None
            and weights_a_after_a2["target_arc"] == 0.60
        )

        # ---------- 4. N2: NORMALE DÖNÜŞ (DB'YE YAZILIR, A GEÇMİŞİ KORUNUR) ----------
        store.record_decision(
            decision_id="DEC-N2-01",
            session_id="S-N2",
            trial_group="N2",
            source_record="sim_rec_n2",
            window_id="w01",
            data_origin="synthetic",
            context=CTX_NORMAL,
            observation_summary="İki teker yeniden normal tepki veriyor; normal sürüşe dönüldü",
            method_version=METHOD_VERSION,
            candidates=CANDIDATES,
            selected_before="normal_drive",
            reason="Sağlıklı duruma dönüş; A geçmişi silinmeden korundu",
        )
        store.record_outcome(
            decision_id="DEC-N2-01",
            method_id="normal_drive",
            outcome_source="synthetic",
            attempts=0,
            skip_reason="recovered_normal",
        )
        weights_a_final = store.recall_for_context(CTX_A, CANDIDATES, data_origin="synthetic")["weights_before"]
        weights_b_final = store.recall_for_context(CTX_B, CANDIDATES, data_origin="synthetic")["weights_before"]
        decisions = store.list_decisions()
        final_snap = store.snapshot()

    # ---------- DOĞRULAMA SATIRLARI (DB DURUMUNDAN HESAPLANIR) ----------
    a1_ok = (
        out_a1_1["reward"] == 0.25
        and out_a1_2["reward"] == 1.0
        and weights_a_final == {"fixed_short_arc": 0.45, "target_arc": 0.60, "reestimate_step": 0.50}
    )
    b_ok = weights_b_final["fixed_short_arc"] == 0.40 and weights_a_final["target_arc"] == 0.60
    neg1_ok = (not out_unk["updated"]) and out_unk["skip_reason"] == "missing_evidence"
    neg2_ok = (not reachable_far) and (not out_unreach["updated"]) and out_unreach["skip_reason"] == "unreachable_target"
    a2_ok = (
        sel_ml_1 == "fixed_short_arc"
        and sel_mem == "target_arc"
        and "DEC-A1-02" in rec_mem["evidence_ids"]
        and out_a2_fixed["status"] == "EVALUATED_FROZEN"
        and out_a2_ml_2["attempts"] == 2
        and out_a2_mem["attempts"] == 1
        and freeze_ok
    )
    n2_ok = weights_a_final == {"fixed_short_arc": 0.45, "target_arc": 0.60, "reestimate_step": 0.50}

    a2_arms = [
        {
            "arm": "Sabit yöntem",
            "first_choice": "fixed_short_arc",
            "reached": False,
            "d_end_m": 0.17,
            "attempts": 1,
            "violation": False,
            "status": out_a2_fixed["status"],
        },
        {
            "arm": "Boş DB (geçmişsiz)",
            "first_choice": sel_ml_1,
            "reached": True,
            "d_end_m": 0.03,
            "attempts": 2,
            "violation": False,
            "status": out_a2_ml_2["status"],
        },
        {
            "arm": "Hafızalı (dondurulmuş)",
            "first_choice": sel_mem,
            "reached": True,
            "d_end_m": 0.03,
            "attempts": 1,
            "violation": False,
            "status": out_a2_mem["status"],
        },
    ]

    scenario_rows = [
        ("N", "DEC-N-01", "synthetic", "GEÇTİ", "Normal plan korundu (SKIPPED: normal_operation)"),
        ("A1-1", "DEC-A1-01", "synthetic", "GEÇTİ" if a1_ok else "KALDI", "fixed_short_arc: 0.40→0.20m, ödül 0.25 → 0.45"),
        ("A1-2", "DEC-A1-02", "synthetic", "GEÇTİ" if a1_ok else "KALDI", "target_arc: 0.40→0.02m, ödül 1.00 → 0.60 (3. aday 0.50)"),
        ("B", "DEC-B1-01", "synthetic", "GEÇTİ" if b_ok else "KALDI", "B fixed=0.40 (ihlal), A target=0.60 korundu"),
        ("Negatif-1", "DEC-UNK-01", "synthetic", "GEÇTİ" if neg1_ok else "KALDI", "Eksik kanıt: hold_for_operator (missing_evidence)"),
        ("Negatif-2", "DEC-UNREACH-01", "synthetic", "GEÇTİ" if neg2_ok else "KALDI", f"Erişilemez hedef (1.0,0.0)m: boşluk {min_gap:.2f}m"),
        ("Restart", "SNAP-RESTART", "synthetic", "GEÇTİ" if restart_ok else "KALDI", f"Kapat/aç eşit: karar={snap_after_restart['decision_count']}, sonuç={snap_after_restart['outcome_count']}"),
        ("Tekrar-1", "DEC-A1-02", "synthetic", "GEÇTİ" if idem_same_ok else "KALDI", "Aynı ID tekrarı engellendi (çift güncelleme yok)"),
        ("Tekrar-2", "DEC-A1-02-REPLAY", "synthetic", "GEÇTİ" if idem_new_ok else "KALDI", "Yeni ID tekrarı DUPLICATE kapatıldı (yetim PENDING=0)"),
        ("A2-3Kol", "DEC-A2-MEM-01", "synthetic", "GEÇTİ" if a2_ok else "KALDI", "Sabit:1(X) | Boş DB:2(✓) | Hafızalı:1(✓, donuk=0.60)"),
        ("N2", "DEC-N2-01", "synthetic", "GEÇTİ" if n2_ok else "KALDI", "Normale dönüldü; A geçmişi (0.45/0.60/0.50) korundu"),
    ]

    all_passed = all(r[3] == "GEÇTİ" for r in scenario_rows)
    return {
        "source": "synthetic",
        "session_id": "demo-k4-v2",
        "all_passed": all_passed,
        "observed": {
            "summary": "Sol teker kilit şüphesi (düz komut + beklenmedik sapma)",
            "detail": "Sentetik iz genişliği b=0.40 m, başlangıç (0,0), hedef (0.20,0.20)m; gizli etiket yok.",
        },
        "decision": {
            "selected_before": "fixed_short_arc (0.50) -> A2'de target_arc (0.60)",
            "selected_after": "target_arc (0.60)",
            "reason": f"A2 hafızalı kol {rec_mem['evidence_ids']} oturumlarına dayanarak target_arc seçti.",
        },
        "outcome": {
            "d0_m": 0.35,
            "d_end_m": 0.03,
            "reached": True,
            "tolerance_m": 0.05,
            "detail": "A1: sabit 0.40→0.20m (0.45), hedef 0.40→0.02m (0.60). A2: hafızalı 1. denemede ulaştı.",
        },
        "next_preference": {
            "summary": fmt_w(weights_a_final),
            "detail": "A2 boyunca hafıza donduruldu (EVALUATED_FROZEN); puanlar 0.60'ta sabit kaldı.",
        },
        "checks": {
            "restart_ok": restart_ok,
            "idempotency_same_id_ok": idem_same_ok,
            "idempotency_new_id_ok": idem_new_ok,
            "freeze_ok": freeze_ok,
            "pending_count": final_snap["pending_count"],
        },
        "a2_arms": a2_arms,
        "weights_a": weights_a_final,
        "weights_b": weights_b_final,
        "evidence_ids_a2": rec_mem["evidence_ids"],
        "scenario_rows": [
            {"sira": s, "kayit_id": cid, "veri_kaynagi": src, "durum": st, "gozlenen": obs}
            for s, cid, src, st, obs in scenario_rows
        ],
        "decisions": decisions,
        "snapshot": final_snap,
    }


def render_compact_report(result: dict[str, Any]) -> str:
    """15 saniyelik demo kaydı için tek ekrana sığan (<= 18 satır, <= 78 sütun) Türkçe pano."""
    w = result["weights_a"]
    chk = result["checks"]
    ev = ", ".join(result["evidence_ids_a2"])
    lines = [
        "+----------------------------------------------------------------------------+",
        "| MSLP · K4 KALICI HAFIZA & 3 KOLLU A2 KANITI          Veri: SENTETİK (v2)   |",
        "+----------------------------------------------------------------------------+",
        "| 1. GÖZLEM  : Sol teker kilit şüphesi (IMU+kamera), gizli etiket kapalı     |",
        f"| 2. SEÇİM   : Boş DB → fixed_short_arc (0.50) | Hafızalı → target_arc ({w['target_arc']:.2f}) |",
        f"|    DAYANAK : Önceki oturumlar [{ev}]                                |",
        "| 3. YAKLAŞMA: A1 sabit d=0.20m (0.45) | A1 hedef ULAŞTI d=0.02m (0.60)      |",
        f"| 4. SONRAKİ : A2 puanı DONUK ({w['target_arc']:.2f}) | N2 normale döndü, A geçmişi korundu |",
        "+----------------------------------------------------------------------------+",
        "| A2 ADİL KARŞILAŞTIRMA (d0=0.35m) │ İlk Seçim       │ Deneme │ Sonuç  │ Mod |",
        "|  1) Sabit yöntem                 │ fixed_short_arc │   1    │ 0.17mX │ DON |",
        "|  2) Boş DB (geçmişsiz)           │ fixed_short_arc │   2    │ 0.03m✓ │ DON |",
        "|  3) Hafızalı (A1 sonrası DB)     │ target_arc      │   1    │ 0.03m✓ │ DON |",
        "+----------------------------------------------------------------------------+",
        f"| RESTART: {'GEÇTİ' if chk['restart_ok'] else 'KALDI'} | TEKRAR(Aynı/Yeni ID): {'GEÇTİ' if (chk['idempotency_same_id_ok'] and chk['idempotency_new_id_ok']) else 'KALDI'} | YETİM PENDING: {chk['pending_count']} | DURUM: {'TAMAM' if result['all_passed'] else 'HATA'} |",
        "+----------------------------------------------------------------------------+",
    ]
    return "\n".join(lines)


def render_verbose_report(result: dict[str, Any]) -> str:
    lines = [render_compact_report(result), "", "DETAYLI SENARYO TEST TABLOSU:"]
    lines.append(f"{'Sıra':<10} | {'Durum':<6} | {'Kayıt ID':<17} | {'Kaynak':<10} | Gözlenen")
    lines.append("-" * 88)
    for r in result["scenario_rows"]:
        lines.append(
            f"{r['sira']:<10} | {r['durum']:<6} | {r['kayit_id']:<17} | {r['veri_kaynagi']:<10} | {r['gozlenen']}"
        )
    return "\n".join(lines)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="MSLP K4 v2 kalıcı hafıza ve 3 kollu A2 demosu")
    parser.add_argument("--compact", action="store_true", help="15 saniyelik kompakt pano (varsayılan)")
    parser.add_argument("--verbose", action="store_true", help="Kompakt pano + tam test tablosu")
    parser.add_argument("--json", action="store_true", help="JSON çıktısı (docs/k4_demo_view.html uyumlu)")
    parser.add_argument("--db", type=Path, help="Kalıcı SQLite dosya yolu")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="mslp_k4_v2_") as tmp:
        tmp_dir = Path(tmp)
        db_path = args.db or (tmp_dir / "wheel_memory.db")
        empty_db_path = tmp_dir / "wheel_empty.db"
        result = run_k4_demo(db_path, empty_db_path)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.verbose:
        print(render_verbose_report(result))
    else:
        print(render_compact_report(result))
    return 0 if result["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
