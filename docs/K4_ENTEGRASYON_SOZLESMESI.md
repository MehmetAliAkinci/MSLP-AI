# K4 Entegrasyon Sözleşmesi (K1 · K2 · K3 ↔ K4)

- **K4 Modülü:** `engineering/wheel_store.py` (`WheelMemoryStore`)
- **Sabit Aday Kimlikleri (`CANDIDATES`):** `("fixed_short_arc", "target_arc", "reestimate_step")` (başlangıç puanı `0.50`, öğrenme oranı `0.20`, eşitlikte bu sıra geçerlidir).
- **Veri Kökenleri (`VALID_DATA_ORIGINS`):** `"real"`, `"archived_real"`, `"synthetic"`. Girdi gerçek olsa bile benzetimle hesaplanan `outcome_source` her zaman `"synthetic"` etiketlenir.
- **Yasaklı Bağlam Anahtarları (`FORBIDDEN_CONTEXT_KEYS`):** `phase`, `trial_name`, `experiment_label`, `fault_label`, `true_fault`, `true_fault_side`, `ground_truth`, `answer_key`, `future_distance`, `d_end_m`, `scenario`, `scenario_name`, `a1`, `a2` (iç içe `dict`/`list` dahil otomatik reddedilir).
- **İdempotency Anahtarı:** `(source_record, window_id, method_id, method_version)` — aynı pencere aynı veya yeni `decision_id` ile tekrar gelirse çift güncelleme yapılmaz ve yetim `PENDING` bırakılmaz.

---

## 1. K1 (`engineering/wheel_replay.py`) Kullanım Örneği

```python
from engineering.wheel_store import CANDIDATES, WheelMemoryStore, select_candidate

METHOD_VERSION = "wheel-v2"

with WheelMemoryStore("local_wheel_trial.db") as store:
    # 1) Hafızadan bağlam puanlarını oku (data_origin izolasyonlu)
    recalled = store.recall_for_context(context, CANDIDATES, data_origin="synthetic")
    selected = select_candidate(CANDIDATES, recalled["weights_before"])

    # 2) Sonuç açılmadan önce 1. aşama kararı yaz (PENDING)
    store.record_decision(
        decision_id="DEC-A1-01",
        session_id="S-A1",
        source_record="sim_rec_a1",
        window_id="w01",
        context=context,
        method_version=METHOD_VERSION,
        candidates=CANDIDATES,
        selected_before=selected,
        data_origin="synthetic",
        observation_summary="Düz komutta sola sapma",
        reason="K2 sıralamasından ilk uygun aday",
        weights_before=recalled["weights_before"],
        evidence_ids=recalled["evidence_ids"],
    )

    # 3) Benzetim sonucunu aç ve 2. aşamayı yaz
    # NOT: A2 son değerlendirmesinde MUTLAKA freeze_memory=True geçin!
    out = store.record_outcome(
        decision_id="DEC-A1-01",
        method_id=selected,
        outcome_source="synthetic",
        d0_m=0.40,
        d_end_m=0.20,
        reached=False,
        violation=False,
        attempts=1,
        freeze_memory=False,  # A2'de True!
    )
```

---

## 2. K2 (`engineering/plasticity.py`) Kullanım Örneği

```python
from engineering.wheel_store import CANDIDATES, WheelMemoryStore, compute_reward, update_weight

# K4 -> K2: weights_before, update_count, evidence_ids
recalled = store.recall_for_context(context, CANDIDATES, data_origin="synthetic")
weights_before = recalled["weights_before"]

# K2 kendi ödül ve weights_after hesabını yapıp K4'e iletebilir:
reward, skip_reason = compute_reward(d0_m=0.40, d_end_m=0.02, reached=True, violation=False)
weights_after = dict(weights_before)
if reward is not None:
    weights_after["target_arc"] = update_weight(weights_before["target_arc"], reward)

# K2 -> K4: Tüm ağırlıklar atomik olarak context_weights + weight_history'ye yazılır
res = store.record_outcome(
    decision_id="DEC-A1-02",
    method_id="target_arc",
    outcome_source="synthetic",
    d0_m=0.40,
    d_end_m=0.02,
    reached=True,
    violation=False,
    attempts=2,
    reward=reward,
    weights_after=weights_after,
    skip_reason=skip_reason,
    freeze_memory=False,  # A2'de True!
)
```

---

## 3. K4'ün 15 Saniyelik Demo Anlatım Metni (30–45. sn)

Ekranda `python3 -m engineering.wheel_demo` (16 satırlık kompakt Türkçe pano) açıkken:

> "Burada kararları ve sonuçları ayrı bir SQLite hafızasında iki aşamada tutuyoruz; her kayıtta verinin gerçek mi yoksa sentetik mi olduğu açıkça etiketli. A1 sonunda sabit kısa yay 0,45'e düşerken hedefe göre yay 0,60'a yükseldi. Uygulamayı kapatıp açtığımızda kayıt sayısı ve puanlar birebir korunuyor; aynı oturum aynı ya da yeni kimlikle tekrar yüklendiğinde çift güncelleme engelleniyor. A2'de ise hafıza dondurulmuş halde 3 kollu karşılaştırmada geçmişli yöntem hedefe ilk denemede ulaşıyor."
