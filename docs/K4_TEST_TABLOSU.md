# K4 · Senaryo Test Tablosu (v2 · 20 Aralık 2026)

Tüm satırlar `engineering/wheel_demo.py` üzerinden gerçek SQLite veritabanına yazılıp doğrulanmıştır.
Veri kökeni her satırda açıkça etiketlidir (`synthetic` / `archived_real` / `real`).

| Sıra | Senaryo | Beklenen Sonuç | Gözlenen Sonuç | Durum | Kayıt Kimliği | Veri Kaynağı |
| --- | --- | --- | --- | --- | --- | --- |
| N | Sağlıklı düz hareket ve komutlu dönüş | Normal plan korunur; puan güncellemesi olmaz | `SKIPPED (normal_operation)`, puan değişmedi | GEÇTİ | `DEC-N-01` | sentetik |
| A1-1 | Sol kilit (`b=0.40m`), 1. aday `fixed_short_arc` | Mesafe yarıya iner (`0.40→0.20m`), ödül `0.25`, puan `0.45` | `d_end=0.20m`, `reward=0.25`, `fixed_short_arc=0.45` | GEÇTİ | `DEC-A1-01` | sentetik |
| A1-2 | Sol kilit, 2. aday `target_arc` | Toleransa girer (`0.40→0.02m`), ödül `1.00`, puan `0.60`; 3. aday `0.50` | `d_end=0.02m`, `reward=1.00`, `target_arc=0.60`, `reestimate_step=0.50` | GEÇTİ | `DEC-A1-02` | sentetik |
| B | Sağ taraf farklı tepki + sınır ihlali | `B` için `fixed_short_arc=0.40`; `A` (`0.60`) bozulmaz | `B fixed=0.40`, `A target=0.60` korundu | GEÇTİ | `DEC-B1-01` | sentetik |
| Negatif-1 | Eksik kanıt / karanlık | `hold_for_operator`, puan değişmez, `missing_evidence` korunur | `SKIPPED (missing_evidence)`, puan değişmedi | GEÇTİ | `DEC-UNK-01` | sentetik |
| Negatif-2 | Erişilemez hedef `(1.0, 0.0)m` | Geometrik imkânsızlık ayrı raporlanır, puan değişmez | `SKIPPED (unreachable_target)`, en yakın yay boşluğu `0.82m` | GEÇTİ | `DEC-UNREACH-01` | sentetik |
| Restart | Uygulamayı kapatıp açma | Kayıt sayıları ve puanlar birebir aynı kalır, `interrupted=[]` | `snapshot()` birebir eşit | GEÇTİ | `SNAP-RESTART` | sentetik |
| Tekrar-1 | Aynı `decision_id` (`DEC-A1-02`) ile replay | Crash yok, çift güncelleme yok | `duplicate=True, updated=False` | GEÇTİ | `DEC-A1-02` | sentetik |
| Tekrar-2 | Yeni `decision_id` (`DEC-A1-02-REPLAY`) ile aynı pencere | Çift güncelleme yok, yetim `PENDING=0` | `status=DUPLICATE, pending_count=0` | GEÇTİ | `DEC-A1-02-REPLAY` | sentetik |
| A2-Sabit | A2 3 kollu karşılaştırma — **Sabit yöntem** | Tek strateji `fixed_short_arc`, hafıza donuk (`EVALUATED_FROZEN`) | 1 deneme, `d_end=0.17m`, ulaşamadı, `EVALUATED_FROZEN` | GEÇTİ | `DEC-A2-FIXED-01` | sentetik |
| A2-BoşDB | A2 3 kollu karşılaştırma — **Boş DB (geçmişsiz)** | İlk seçim `fixed_short_arc` (0.50), 2. denemede `target_arc` | 2 deneme, `d_end=0.03m`, ulaştı, `EVALUATED_FROZEN` | GEÇTİ | `DEC-A2-ML-02` | sentetik |
| A2-Hafızalı | A2 3 kollu karşılaştırma — **Hafızalı (dondurulmuş)** | İlk seçim `target_arc` (dayanak `DEC-A1-02`), 1 deneme, puan `0.60` sabit | 1 deneme, `d_end=0.03m`, ulaştı, puan `0.60` sabit | GEÇTİ | `DEC-A2-MEM-01` | sentetik |
| N2 | Normale dönüş | Arıza stratejisi bırakılır, `A` geçmişi silinmez | `SKIPPED (recovered_normal)`, `A: 0.45 / 0.60 / 0.50` korundu | GEÇTİ | `DEC-N2-01` | sentetik |

## Yedek Plan (IMU Fallback · `ROADMAP.md:131`)

```bash
python3 -m engineering.k4_imu_fallback_check
python3 -m unittest tests.test_wheel_k4 -v
python3 -m engineering.wheel_demo
```
