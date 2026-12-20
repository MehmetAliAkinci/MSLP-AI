"""K4 v2 birim ve negatif regresyon test paketi (13 senaryo)."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from engineering.k4_imu_fallback_check import run_check as run_imu_fallback_check
from engineering.wheel_demo import (
    CTX_A,
    CTX_B,
    CTX_NORMAL,
    render_compact_report,
    render_verbose_report,
    run_k4_demo,
)
from engineering.wheel_store import (
    CANDIDATES,
    INITIAL_WEIGHT,
    WheelMemoryStore,
    build_context_key,
    compute_reward,
    select_candidate,
    update_weight,
)


class WheelMemoryK4V2Tests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="mslp_k4_v2_test_")
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = self.tmp_dir / "wheel_trial.db"
        self.empty_db_path = self.tmp_dir / "wheel_empty.db"
        self.store = WheelMemoryStore(self.db_path)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def _pair(
        self,
        store: WheelMemoryStore,
        *,
        decision_id: str,
        context: dict,
        selected_before: str = "fixed_short_arc",
        method_id: str = "fixed_short_arc",
        source_record: str = "rec_01",
        window_id: str = "w01",
        method_version: str = "wheel-v2",
        data_origin: str = "synthetic",
        outcome_source: str = "synthetic",
        d0_m: float = 0.40,
        d_end_m: float = 0.20,
        reached: bool = False,
        violation: bool = False,
        attempts: int = 1,
        freeze_memory: bool = False,
        weights_after: dict | None = None,
        evidence_ok: bool = True,
        tested: bool = True,
        skip_reason: str | None = None,
    ) -> tuple[dict, dict]:
        d = store.record_decision(
            decision_id=decision_id,
            source_record=source_record,
            window_id=window_id,
            context=context,
            method_version=method_version,
            candidates=CANDIDATES,
            selected_before=selected_before,
            data_origin=data_origin,
            reason="unit_test",
        )
        o = store.record_outcome(
            decision_id=decision_id,
            method_id=method_id,
            outcome_source=outcome_source,
            d0_m=d0_m,
            d_end_m=d_end_m,
            reached=reached,
            violation=violation,
            attempts=attempts,
            freeze_memory=freeze_memory,
            weights_after=weights_after,
            evidence_ok=evidence_ok,
            tested=tested,
            skip_reason=skip_reason,
        )
        return d, o

    # 1. ROADMAP §3 sayısal örneği + B izolasyonu + yeniden açılış + A2 3 kol
    def test_roadmap_numeric_example(self) -> None:
        _, o1 = self._pair(
            self.store,
            decision_id="DEC-A1-01",
            context=CTX_A,
            selected_before="fixed_short_arc",
            method_id="fixed_short_arc",
            source_record="sess_a1",
            window_id="w1",
            d0_m=0.40,
            d_end_m=0.20,
            reached=False,
        )
        self.assertAlmostEqual(o1["reward"], 0.25, places=6)
        self.assertAlmostEqual(o1["weights_after"]["fixed_short_arc"], 0.45, places=6)

        _, o2 = self._pair(
            self.store,
            decision_id="DEC-A1-02",
            context=CTX_A,
            selected_before="target_arc",
            method_id="target_arc",
            source_record="sess_a1",
            window_id="w2",
            d0_m=0.40,
            d_end_m=0.02,
            reached=True,
        )
        self.assertAlmostEqual(o2["reward"], 1.00, places=6)
        self.assertAlmostEqual(o2["weights_after"]["target_arc"], 0.60, places=6)
        self.assertAlmostEqual(o2["weights_after"]["reestimate_step"], 0.50, places=6)

        _, ob = self._pair(
            self.store,
            decision_id="DEC-B1-01",
            context=CTX_B,
            selected_before="fixed_short_arc",
            method_id="fixed_short_arc",
            source_record="sess_b1",
            window_id="w1",
            d0_m=0.40,
            d_end_m=0.40,
            violation=True,
        )
        self.assertAlmostEqual(ob["weights_after"]["fixed_short_arc"], 0.40, places=6)

        # Yeniden açılış
        snap1 = self.store.snapshot()
        self.store.close()
        self.store = WheelMemoryStore(self.db_path)
        self.assertEqual(self.store.snapshot(), snap1)

        # A2: 3 kol (Sabit vs Boş DB vs Hafızalı)
        mem = self.store.recall_for_context(CTX_A, CANDIDATES, data_origin="synthetic")
        with WheelMemoryStore(self.empty_db_path) as empty_store:
            empty = empty_store.recall_for_context(CTX_A, CANDIDATES, data_origin="synthetic")
        self.assertEqual("fixed_short_arc", "fixed_short_arc")
        self.assertEqual(select_candidate(CANDIDATES, empty["weights_before"]), "fixed_short_arc")
        self.assertEqual(select_candidate(CANDIDATES, mem["weights_before"]), "target_arc")
        self.assertIn("DEC-A1-02", mem["evidence_ids"])

    # 2. A2 hafıza dondurma: 0.60 sabit kalır (0.68 olmaz!), status=EVALUATED_FROZEN
    def test_a2_memory_freeze_no_leakage(self) -> None:
        self._pair(
            self.store,
            decision_id="DEC-A1-02",
            context=CTX_A,
            selected_before="target_arc",
            method_id="target_arc",
            source_record="sess_a1",
            window_id="w2",
            d0_m=0.40,
            d_end_m=0.02,
            reached=True,
        )
        before = self.store.recall_for_context(CTX_A, CANDIDATES, data_origin="synthetic")
        _, frozen = self._pair(
            self.store,
            decision_id="DEC-A2-MEM",
            context=CTX_A,
            selected_before="target_arc",
            method_id="target_arc",
            source_record="sess_a2",
            window_id="w1",
            d0_m=0.35,
            d_end_m=0.02,
            reached=True,
            freeze_memory=True,
        )
        self.assertEqual(frozen["status"], "EVALUATED_FROZEN")
        self.assertFalse(frozen["memory_updated"])
        self.assertIsNone(frozen["skip_reason"])
        after = self.store.recall_for_context(CTX_A, CANDIDATES, data_origin="synthetic")
        self.assertAlmostEqual(after["weights_before"]["target_arc"], 0.60, places=6)
        self.assertEqual(after["update_count"], before["update_count"])

    # 3. Aynı decision_id ile replay: crash yok, çift güncelleme yok
    def test_replay_same_decision_id_is_idempotent(self) -> None:
        self._pair(self.store, decision_id="D-1", context=CTX_A, source_record="r1", window_id="w1")
        snap1 = self.store.snapshot()
        d2, o2 = self._pair(self.store, decision_id="D-1", context=CTX_A, source_record="r1", window_id="w1")
        self.assertTrue(d2["duplicate"])
        self.assertTrue(o2["duplicate"])
        self.assertFalse(o2["updated"])
        self.assertEqual(self.store.snapshot(), snap1)

    # 4. Yeni decision_id ile aynı pencere tekrarı: çift güncelleme yok, yetim PENDING yok
    def test_replay_new_decision_id_no_orphan_pending(self) -> None:
        self._pair(self.store, decision_id="D-ORIG", context=CTX_A, source_record="r_dup", window_id="w_dup")
        before = self.store.recall_for_context(CTX_A, CANDIDATES, data_origin="synthetic")
        _, o2 = self._pair(self.store, decision_id="D-NEW", context=CTX_A, source_record="r_dup", window_id="w_dup")
        self.assertTrue(o2["duplicate"])
        self.assertFalse(o2["updated"])
        self.assertEqual(self.store.get_decision("D-NEW")["status"], "DUPLICATE")
        self.assertEqual(self.store.count_pending(), 0)
        after = self.store.recall_for_context(CTX_A, CANDIDATES, data_origin="synthetic")
        self.assertEqual(after["update_count"], before["update_count"])

    # 5. Veri kökeni izolasyonu: synthetic -> real / archived_real'a sızmaz
    def test_data_origin_isolation(self) -> None:
        self._pair(
            self.store,
            decision_id="D-SYN",
            context=CTX_A,
            selected_before="target_arc",
            method_id="target_arc",
            data_origin="synthetic",
            outcome_source="synthetic",
            d0_m=0.40,
            d_end_m=0.01,
            reached=True,
        )
        syn = self.store.recall_for_context(CTX_A, CANDIDATES, data_origin="synthetic")
        real = self.store.recall_for_context(CTX_A, CANDIDATES, data_origin="real")
        arch = self.store.recall_for_context(CTX_A, CANDIDATES, data_origin="archived_real")
        self.assertAlmostEqual(syn["weights_before"]["target_arc"], 0.60, places=6)
        for state in (real, arch):
            self.assertAlmostEqual(state["weights_before"]["target_arc"], INITIAL_WEIGHT, places=6)
            self.assertEqual(state["update_count"], 0)
            self.assertEqual(state["evidence_ids"], [])

    # 6. Çoklu adaylı weights_after atomik yazım + eksik method_id rollback
    def test_multi_candidate_weights_after_atomic_and_rollback(self) -> None:
        multi = {"fixed_short_arc": 0.45, "target_arc": 0.60, "reestimate_step": 0.52}
        self._pair(
            self.store,
            decision_id="D-M1",
            context=CTX_A,
            selected_before="target_arc",
            method_id="target_arc",
            source_record="rm",
            window_id="w1",
            reached=True,
            weights_after=multi,
        )
        state = self.store.recall_for_context(CTX_A, CANDIDATES, data_origin="synthetic")
        self.assertEqual(state["weights_before"], multi)
        hist_before = len(self.store.get_weight_history(data_origin="synthetic"))
        self.assertEqual(hist_before, 3)

        self.store.record_decision(
            decision_id="D-M2",
            source_record="rm",
            window_id="w2",
            context=CTX_A,
            method_version="wheel-v2",
            candidates=CANDIDATES,
            selected_before="target_arc",
        )
        with self.assertRaises(ValueError):
            self.store.record_outcome(
                decision_id="D-M2",
                method_id="target_arc",
                outcome_source="synthetic",
                d0_m=0.40,
                d_end_m=0.02,
                reached=True,
                weights_after={"fixed_short_arc": 0.99},  # target_arc eksik
            )
        state_after = self.store.recall_for_context(CTX_A, CANDIDATES, data_origin="synthetic")
        self.assertEqual(state_after["weights_before"], multi)
        self.assertEqual(len(self.store.get_weight_history(data_origin="synthetic")), hist_before)

    # 7. weight_history 3 ardışık güncellemede tüm ara sürümleri sırayla korur
    def test_weight_history_preserves_all_versions(self) -> None:
        w = INITIAL_WEIGHT
        expected = []
        for i, (d_end, reached) in enumerate([(0.20, False), (0.02, True), (0.30, False)], start=1):
            r, _ = compute_reward(0.40, d_end, reached=reached, violation=False)
            w = update_weight(w, r)
            expected.append(w)
            self._pair(
                self.store,
                decision_id=f"D-H{i}",
                context=CTX_A,
                source_record="rh",
                window_id=f"w{i}",
                d0_m=0.40,
                d_end_m=d_end,
                reached=reached,
            )
        hist = self.store.get_weight_history(
            context_key=build_context_key(CTX_A),
            data_origin="synthetic",
            method_id="fixed_short_arc",
        )
        self.assertEqual(len(hist), 3)
        self.assertEqual([round(h["new_weight"], 6) for h in hist], expected)
        self.assertAlmostEqual(hist[0]["old_weight"], INITIAL_WEIGHT, places=6)
        self.assertAlmostEqual(hist[1]["old_weight"], hist[0]["new_weight"], places=6)
        self.assertAlmostEqual(hist[2]["old_weight"], hist[1]["new_weight"], places=6)

    # 8. Çökme kurtarma: PENDING -> INTERRUPTED
    def test_crash_recovery_marks_pending_interrupted(self) -> None:
        self.store.record_decision(
            decision_id="D-CRASH",
            source_record="rc",
            window_id="w1",
            context=CTX_A,
            method_version="wheel-v2",
            candidates=CANDIDATES,
            selected_before="fixed_short_arc",
        )
        self.assertEqual(self.store.get_decision("D-CRASH")["status"], "PENDING")
        self.store.close()
        self.store = WheelMemoryStore(self.db_path)
        self.assertIn("D-CRASH", self.store.interrupted)
        self.assertEqual(self.store.get_decision("D-CRASH")["status"], "INTERRUPTED")

    # 9. Sayısal ve NaN/Inf/bool kalkanları + ödül/skip kuralları
    def test_numeric_and_nan_inf_guards(self) -> None:
        for bad in (float("nan"), float("inf"), float("-inf"), True, False, -0.01):
            with self.assertRaises(ValueError):
                compute_reward(0.40, bad, reached=False, violation=False, strict=True)
        with self.assertRaises(ValueError):
            compute_reward(0.0, 0.10, strict=True)
        self.assertEqual(compute_reward(0.40, 0.02, reached=True, violation=True), (0.0, None))
        self.assertEqual(compute_reward(0.05, 0.02, tolerance_m=0.05), (None, "already_at_target"))
        self.assertEqual(compute_reward(0.40, 0.20, evidence_ok=False), (None, "missing_evidence"))
        self.assertEqual(compute_reward(0.40, 0.20, tested=False), (None, "untested_candidate"))

    # 10. İç içe yasaklı bağlam anahtarları ve selected_before doğrulaması
    def test_nested_forbidden_context_keys_and_selected_before(self) -> None:
        for bad_ctx in (
            {**CTX_A, "meta": {"fault_label": "left_locked"}},
            {**CTX_A, "nested": [{"d_end_m": 0.12}]},
            {**CTX_A, "tag": {"scenario_name": "A1"}},
        ):
            with self.assertRaises(ValueError):
                build_context_key(bad_ctx)

        with self.assertRaises(ValueError):
            self.store.record_decision(
                decision_id="D-BAD-SEL",
                source_record="rs",
                window_id="w1",
                context=CTX_A,
                method_version="wheel-v2",
                candidates=CANDIDATES,
                selected_before="not_a_candidate",
            )
        for special in ("hold_for_operator", "normal_drive"):
            res = self.store.record_decision(
                decision_id=f"D-SPEC-{special}",
                source_record="rs",
                window_id=special,
                context=CTX_A,
                method_version="wheel-v2",
                candidates=CANDIDATES,
                selected_before=special,
            )
            self.assertFalse(res["duplicate"])

    # 11. N ve N2 DB'ye yazılır ve N2 sonrası A geçmişi korunur
    def test_n_and_n2_persisted_and_preserve_a_history(self) -> None:
        result = run_k4_demo(self.db_path, self.empty_db_path)
        self.assertTrue(result["all_passed"])
        with WheelMemoryStore(self.db_path) as check_store:
            self.assertIsNotNone(check_store.get_decision("DEC-N-01"))
            self.assertIsNotNone(check_store.get_decision("DEC-N2-01"))
            a_state = check_store.recall_for_context(CTX_A, CANDIDATES, data_origin="synthetic")
            self.assertEqual(
                a_state["weights_before"],
                {"fixed_short_arc": 0.45, "target_arc": 0.60, "reestimate_step": 0.50},
            )

    # 12. Kompakt (<=20 satır) ve ayrıntılı demo çıktısı
    def test_compact_and_verbose_demo_output(self) -> None:
        result = run_k4_demo(self.db_path, self.empty_db_path)
        self.assertTrue(result["all_passed"])
        compact = render_compact_report(result)
        self.assertLessEqual(len(compact.splitlines()), 20)
        for token in ("1. GÖZLEM", "2. SEÇİM", "3. YAKLAŞMA", "4. SONRAKİ", "Sabit yöntem", "Boş DB", "Hafızalı"):
            self.assertIn(token, compact)
        verbose = render_verbose_report(result)
        for token in ("DEC-N-01", "DEC-A1-01", "DEC-A1-02", "DEC-B1-01", "DEC-A2-MEM-01", "DEC-N2-01"):
            self.assertIn(token, verbose)

    # 13. IMU yedek plan doğrulayıcısı (engineering/store.py dokunulmadan geçer)
    def test_imu_fallback_check_passes(self) -> None:
        report = run_imu_fallback_check(None)
        self.assertTrue(report["passed"])
        self.assertEqual(report["duplicate_finding_groups"], 0)


if __name__ == "__main__":
    unittest.main()
