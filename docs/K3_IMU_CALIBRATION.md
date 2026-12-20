# K3 · IMU montaj dönüşümü ve jiroskop kalibrasyonu

Bu belge [mount_transform.py](../engineering/mount_transform.py) ve [imu_calibration.py](../engineering/imu_calibration.py) modüllerini, K2'ye verdikleri çıktıyı ve henüz doğrulanmamış adımları anlatır. Kod yalnızca örnek okur. Sensöre, Pi'ye veya seri porta erişmez. Testlerdeki bütün veriler `SYNTHETIC` etiketlidir.

**Durum.** Gerçek montaj yönü ölçülmedi. Hiçbir profil gerçek kartla üretilmedi. Varsayılan bir montaj yoktur. Montaj verilmeden veya dönüş kontrolleri geçmeden K2'ye jiroskop değeri gitmez.

## K2'nin beklediği biçim

Kaynak: `feat/k2-wheel-advisor` dalındaki `85680e6` commit'i, salt okunur inceleme.

- `engineering/wheel_perception.py` → `Window(t_s, gyro_z_rad_s, expected_yaw_rad_s, flow_direction=None, vision_quality="unavailable")`.
- `t_s` sonlu bir sayıdır. Ardışık iki pencere arasındaki fark 0 ile 1,5 s arasında değilse (`MAX_GAP_S`) birikim sıfırlanır.
- `gyro_z_rad_s` gövde ekseninde yaw hızıdır, birimi rad/s. `None` değeri "No trusted body-frame gyro sample" olarak okunur. NaN veya sonsuz değer `ValueError` verir.
- Eşikler: `TURN_RATE = 0.12` rad/s, `DRIFT_RATE = 0.025` rad/s.
- `wheel_cases.py` içinde pozitif `gyro_z_rad_s` değeri `flow_direction = 1` ile eşleşir ve bağlam etiketi `yaw-positive` olur. K2 sola veya sağa ayrıca bir ad vermez.
- `pi_wheel_demo.py` canlı görüntüde yalnızca `pi_live.read_imu()` özetini (`gyro_mean_dps`, sensör ekseni, deg/s) kullanır. Bu görüntü "Body-frame mounting and time-aligned command are unverified" olarak işaretlenir.
- [Araştırma planındaki](RESEARCH_PLAN.md) K3 → K2 sözleşmesi `t_ms`, `pi_rx_ns` ve `gyro_z_rad_s` alanlarını adlandırır. 85680e6 commit'i bunlardan yalnızca `t_s` ve `gyro_z_rad_s` alanlarını okur.

## Eksen kuralı

Gövde ekseni: x ileri, y sol, z yukarı. Pozitif z hızı sola dönüştür, yani yukarıdan bakınca saat yönünün tersidir. Bu kural ROADMAP'teki K1 geometrisiyle (sol teker kilitli, dönüş merkezi +y) ve eski RAPTOR `final_fusion` kodundaki yaw kuralıyla (CCW pozitif) uyumludur.

Montaj, her gövde ekseni için işaretli bir sensör ekseniyle yazılır: `"<gövde x>,<gövde y>,<gövde z>"`. Örneğin `+y,-x,+z` şu anlama gelir: gövde x = sensör +y, gövde y = sensör −x, gövde z = sensör +z. Matris olarak `body = R · sensor`.

Montaj oluşturulurken şu kontroller yapılır:
- Biçim doğru olmalı.
- Aynı sensör ekseni birden fazla gövde eksenine verilemez.
- Satırlar ortonormal olmalı.
- `det R = +1` olmalı. Ayna görüntüsü (det −1) "left-handed" nedeniyle reddedilir.

Bu kurallarla 48 işaretli eşlemeden tam 24 uygun rotasyon kabul edilir. Hatalı montajda `MountError` her nedeni ayrı ayrı `problems` içinde verir.

## API ve çıktı sözleşmesi

Örnek biçimi `rpi.pi_record.decode` ile aynıdır: `(t_s, (ax, ay, az) g, temp_c | None, (gx, gy, gz) deg/s)`, sensör ekseninde. `t_s` tek bir saatten gelmeli ve artmalıdır.

**`calibrate(samples, hardware, source, mount=None, utc=None)` → profil**

| Alan | Anlamı |
| --- | --- |
| `schema_version` | 1 |
| `profile_id` | `imu-cal-<12 hex>`. Kaynak, donanım, UTC, bias, kalite ve montajın SHA-256 özetidir. Aynı girdi aynı kimliği verir. |
| `source` | `REAL_SENSOR` veya `SYNTHETIC`. Başka değer `ValueError` verir. |
| `physical_evidence` | Yalnızca `REAL_SENSOR` ve `VALID` olduğunda true. |
| `hardware` | `imu_id`, `sensor`, `gyro_range_dps`, `accel_range_g` zorunlu. `registers` isteğe bağlı. |
| `status`, `problems` | `VALID` veya `REJECTED`. Reddin bütün nedenleri listelenir. |
| `gyro_bias_dps`, `gyro_bias_rad_s` | Sensör ekseninde eksen başına medyan. `REJECTED` ise `None`. |
| `quality` | `samples`, `duration_s`, `max_gap_s`, `rest_evidence: "imu_only"`, `accel_norm_mean_g`, `accel_norm_std_g`, `gyro_mean_dps`, `gyro_noise_dps`, `gyro_scatter_dps`, `temp_c`. Ölçülmeyen değer `None` kalır. |
| `mount`, `body_frame`, `tilt_deg` | Bildirilen montaj ve gövde z ekseninin ölçülen yukarı yönden sapması. |
| `axes` | `z_up`: `unchecked`, `consistent` (≤ 10°) veya `contradicted`. `yaw_sign`: `unchecked`, `verified` veya `failed`. `x_forward`: her zaman `unverified`. |
| `turn_checks`, `mount_problems`, `yaw_verified` | `verify_turns` doldurur. |

Durağanlık eşikleri `engineering.datasets` ile aynıdır:
- En az 40 örnek.
- İvme normu 0,9–1,1 g aralığında ve standart sapması ≤ 0,02 g.
- Jiroskop saçılımı ≤ 2,0 °/s.
- Ortalama hız ≤ 3,0 °/s.
- Kırpılma, donmuş çıktı, sonlu olmayan değer, geri giden zaman ve 0,1 s üstü boşluk ret nedenidir.

Durağanlık yalnızca IMU ile değerlendirilir. Yavaş ve sabit bir dönüş bias gibi görünebilir.

**`verify_turns(profile, left, right)` → profilin kopyası**

Operatörün etiketlediği bir sol ve bir sağ dönüş kaydı alır. Bias çıkarılır, montaj uygulanır ve gövde z işareti kontrol edilir. Her dönüş için sonuç şunlardan biridir:
- `OK`
- `SIGN_INVERTED`
- `WRONG_AXIS`: dönüşün %80'den azı gövde z üzerinde.
- `NO_TURN`: 0,12 rad/s üstünde 10'dan az örnek.
- `INVALID_DATA`

Her sonuçta `mean_z_rad_s`, `integrated_z_deg`, `yaw_share` ve `dominant_body_axis` da raporlanır. `yaw_verified` için şunların hepsi gerekir: profil `VALID`, `z_up` `consistent`, sol dönüş `OK` ve sağ dönüş `OK`. Giriş profili değiştirilmez.

**`body_rates(profile, samples, hardware)` → K2 satırları**

```json
{"profile_id": "imu-cal-…", "source": "SYNTHETIC", "body_frame": "x forward, y left, z up; …", "unit": "rad/s",
 "hardware_mismatch": [], "invalid": {"CLIPPED": 1},
 "rows": [{"t_s": 12.34, "gyro_z_rad_s": 0.0523, "valid": true, "reason": null}]}
```

Her satır `Window(row["t_s"], row["gyro_z_rad_s"], expected)` olarak K2'ye verilebilir. Geçersiz satırda `gyro_z_rad_s` `None` olur ve `reason` alanı şu nedenlerden birini taşır:
- Profilin tamamı için: `PROFILE_REJECTED`, `MOUNT_UNVERIFIED`, `PROFILE_HARDWARE_MISMATCH`.
- Tek örnek için: `TIME_INVALID`, `TIME_NOT_INCREASING`, `VALUE_INVALID`, `CLIPPED`.

Sıfır hiçbir zaman eksik veri yerine yazılmaz. Satırlar ham örnek hızındadır. K2'nin pencere ortalaması veya zaman hizalaması bu modülün dışındadır.

**Birim dönüşümü** · `dps_to_rad_s` ve `rad_s_to_dps` sayı veya vektör alır.

## Testlerin kapsadığı hatalı montaj senaryoları

- Ters bildirilen kart (`+x,-y,-z`): `z_up: contradicted`, eğim 170°'nin üstünde, iki dönüş de `SIGN_INVERTED`.
- Yan yatmış kart: `z_up: contradicted`, dönüşler `WRONG_AXIS`, baskın eksen gövde x.
- Yer değiştirmiş sol/sağ etiketleri: iki dönüş de `SIGN_INVERTED`, "opposite sign" nedeni yazılır.
- Ayna eşleme, tekrar eden eksen ve hatalı yazım `MountError` ile reddedilir.
- x ve y yer değiştirmiş, z doğru: yaw kontrolleri geçer ve `x_forward` `unverified` kalır. **Bu hata yalnızca yaw testleriyle yakalanamaz.** İleri yön, düz sürüşte ivme ölçümü veya kamera gibi ayrı bir ölçümle doğrulanmalıdır.

## Gerçek kalibrasyon için planlanan adımlar

Bunlar henüz çalıştırılmadı. Pi'yi şu an K2 kullanıyor. Önce K2 ile zaman ayarlayın, RAPTOR boşta olsun.

1. Kartın ve gövdenin fotoğrafını çekin. Sensör eksenlerinin baskısını ve gövdenin ileri okunu kaydedin. Montajı bu kayıttan yazın, tahmin etmeyin.
2. Sabit zeminde en az 30 s durağan kayıt alın, örneğin `rpi/pi_record.py` ile. `decode()` çıktısını `calibrate(..., "REAL_SENSOR", mount)` fonksiyonuna verin.
3. Robotu yerinde yaklaşık 90° sola ve ardından 90° sağa elle döndürün. Hız 250 °/s'yi aşmasın. Kayıtları `verify_turns` fonksiyonuna verin. Etiketler operatörün gözlemidir. Sonuç beklenenden farklıysa etiketi değiştirmeyin, raporlayın.
4. İleri yönü ayrıca doğrulayın. Bu adım bu modülün kapsamı dışındadır.

## Kontroller

- `python -m unittest -v tests.test_mount_transform` → 16 test. Bu dalda K2 modülü olmadığı için 1 test atlanır.
- 85680e6 ağacı geçici bir klasöre `git archive` ile çıkarılıp yeni dosyalar eklendi. `tests.test_mount_transform.BodyRates` ve `tests.test_wheel_advisor` → 11 test OK. K2 uyum testi atlanmadan çalıştı: `body_rates` satırları `Window`'a verildiğinde `analyze()` `unexpected_turn` döndü.

## Açık noktalar

- Gerçek montaj, gerçek bias ve sıcaklığa bağlı bias değişimi ölçülmedi. Profil tek bir bias değeri taşır, sıcaklık modeli yoktur.
- `MAX_SAMPLE_GAP_S = 0.1` geçicidir. Gerçek kaydın zamanlamasına göre gözden geçirilmeli.
- `pi_record` örneklerinde `t_s` pencere içi ofsettir. Pencereler arasında `mono_s` eklenmelidir. Bu birleştirme ve `pi_rx_ns` ile `t_ms` hizalaması yapılmadı.
- Kart sabitlenmeden önce ölçülen bias, montaj sonrasında da geçerli sayılmaz. Profil `imu_id` ve ölçüm aralığı ayarları eşleşince kullanılır. Kart yerinden oynarsa yeni profil gerekir.
