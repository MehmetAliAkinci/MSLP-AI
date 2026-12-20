# K3.1 · Ölçüm protokolü: oturum manifestosu, ısınma eğrisi, kayıt yeterliliği

- Sorumlu Mehmet Ali (K3). Dal `feature/physical`, `main` 29be115 üzerinden açıldı (`develop` yok). Tüketenler K1 (deney sözleşmesi), K2 (başlangıç bağlamı), K4 (oturum kaydı).
- Görev kaynağı · K3.1 ve veri sözleşmesi [araştırma planında](../RESEARCH_PLAN.md) bölüm 3 ve 4'te. `ROADMAP.md` K3 teker görevidir, bu işin kapsamı değildir.
- Kabul · Her kayıt manifestoyla başlar. Eski JSONL okunur. Eksik sıcaklık `None` kalır. Yetersiz kayıt nedeniyle reddedilir. Sentetik veri fiziksel kanıt sayılmaz. Test hedefleri puanlanmaz.

## Kararlar (kullanıcıyla netleşti)

- `start_temp_c` header'da `null`. İlk RECORDED pencereden hemen sonra `{"kind":"start","start_temp_c":...}` satırı gelir. Dosya append-only kalır. Değer o penceredeki örneklerin ortalama IMU sıcaklığıdır (°C).
- `--cycle --phase --mount --imu-id` opsiyoneldir, verilmezse `null` olur. `--phase` yalnızca A1, B veya A2 olabilir. Eski `--hours 8` komutu çalışır.
- `schema_version` 2'dir. Alanı olmayan header schema 1 sayılır. `session_id` `YYYYMMDDTHHMMSSZ-<6 hex>` biçimindedir. `source` okuyucudan türetilir: gerçek `pi_imu.check` için `REAL_SENSOR`, enjekte okuyucu için `SYNTHETIC`. `stationarity: ASSUMED` korunur. `stationarity_checked: false` K3.3'e bırakıldı.
- Isınma satırı `utc, t_s, status, imu_temp_c, cpu_c, gap_s` alanlarını içerir. `t_s` için `mono_s` kullanılır, yoksa UTC farkı alınır. Özet `windows_per_min`, durumlara göre `rejected` sayıları ve ilk/son `imu_temp_c` değerlerini verir.

## Değişiklik

- [pi_record.py](../../rpi/pi_record.py) header, `start` satırı, `manifest(path)`, `mean_temp_c` ve CLI argümanlarını içerir. Okuma akışı, I2C kilidi ve RAPTOR/asistan kontrolleri değişmedi.
- [warmup.py](../../engineering/warmup.py) `curve`, `summary`, `sufficiency`, `report` ve CLI'ı içerir: `python3 -I -B engineering/warmup.py <dosya|klasör> [--csv out.csv] [--horizon-s N]`.
- [experiments.py](../../engineering/experiments.py) `partition()` sınırları `split()` içinden çıkarır. `split()` kontrolleri ve mesajları aynı kaldı. [datasets.py](../../engineering/datasets.py) `from_recordings()` tek dosya da kabul eder.
- Yeterlilik raporu yalnızca sayıları verir. Hiçbir hedef için tahmin veya hata hesaplanmaz. Testte `errors` ve `estimate` çağrılırsa test başarısız olur.

## Doğrulama

- `python -m unittest -q tests.test_pi_record tests.test_warmup` → 12 test OK.
- `python -I -B engineering/warmup.py <sentetik klasör> --csv c.csv` JSON ve CSV üretti. Eksik değerler boş hücre oldu, `physical_evidence: false`.
- `python -m unittest -q` yalnızca K3.1 commitleriyle (5d4b1a1, temiz worktree) çalıştı: 257 test OK. Önceki taban `main` 249 test OK.
- Aynı komut, başka işlerin commit edilmemiş Kalman dosyalarıyla birlikte çalışma ağacında 263 test OK verdi.

## Açık noktalar

- Pi'de gerçek kayıt alınmadı. `REAL_SENSOR` yolu, `start` satırı ve ısınma eğrisi donanımda doğrulanmadı. Canlı çalıştırma Pi kullanan ekip arkadaşıyla koordine edilmeli, RAPTOR boşta olmalı.
- K3.1 metnindeki örnekleme hızı ve filtre header'a ayrıca yazılmadı. Her pencerenin `config` alanında registerlar (0x19 SMPLRT_DIV, 0x1A DLPF) zaten var. Yorumlu alan isteniyorsa K1 ile alan adı kararlaştırılmalı.
- Yeterlilik kontrolü oturum başına yapılır ve `gyro_bias` satırlarını kullanır. `accel_rest` için kullanılabilir pencere sayısı aynıdır.
- Aynı yerel dalda başka işlerin commit edilmemiş dosyaları var: Kalman ve hareket kestirimi (`feat-kalman-selection`, `feat-motion-replay`). Bu commitlere dahil edilmedi.
- Push, PR ve deploy yapılmadı.
