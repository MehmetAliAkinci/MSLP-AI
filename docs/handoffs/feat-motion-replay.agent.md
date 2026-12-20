# K3 · Sensör sağlığı, hareket kestirimi ve deneyim

- Sorumlu Mehmet Ali, hedef dal `feat/motion-replay`. Yerel feature/physical, adfd66d. GitHub DNS ve .git referans yazma engeli var. K3.1 dosyaları korunacak. Önceki Kalman değişikliklerine bağlı.
- Kabul · Eşzamanlı kayıtta eksik kanal ve aykırı ölçümü ayır, güvenilir alternatif yokken tahmin uydurma. Sentetik ve fiziksel deneylerin tercihlerini ayrı tut. Pi veya motor erişimi yok.
- Arayüz · K1/K2 için kayıt üzerinden EKF, K4 için mevcut veritabanında ayrı deneyim tablosu. Donanımda doğrulanmamış eşikler yalnızca pilot içindir.
- Uygulama · engineering/motion.py çevrimdışı hareket kaydını işler. engineering/core.py üzerinden motion demo çalışır. engineering/store.py ve engineering/tools.py yalnızca önceki, uyumlu ve çakışmayan IMU sonuçlarından aday sıralar. Ayrıntılar docs/MOTION_REPLAY.md dosyasında.
- Kontroller · python -m unittest -q tests.test_motion tests.test_kalman 14/14, python -m unittest -q 271/271 OK. python -m engineering.motion --demo 3,5 s anında sol taraf şüphesi verdi. Kılavuz örneği --input ve --trace ile 0,20 m son x üretti. git diff --check temiz.
- Sınırlar · Saat eşleme, kamera dönüş hızı çıkarımı ve fiziksel test yapılmadı. Pilot eşikleri ölçümle doğrulanacak. Hafıza IMU kestiricilerini sıralar, motor stratejisi öğrenmez. Önceki Kalman ve bu görev aynı yamada. K3.1 değişiklikleri yamada yok. Push veya dağıtım yok.
