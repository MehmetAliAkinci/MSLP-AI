# K3 · Hareket deneyimi

- Sorumlu Mehmet Ali. Hedef dal feat/motion-learning. feature/physical 38bf51f üzerinde önceki yerel Kalman ve hareket koduna dayanır. DNS ve Git referans yazma engeli devam ediyor. Claude'un K3.2 dosyaları kapsam dışı.
- Kabul · Gerçek yörüngeyle tutarlı sentetik gözlemler, çevrimiçi kalite puanları, ilk tercih dondurma, yeni hedefle hafıza karşılaştırması. Fiziksel komut ve gerçek başarı iddiası yok.

- engineering/motion.py tek mesafe, kalite ve yay dinamiğini destekler. engineering/motion_learning.py ayrı SQLite kaydında A1/B öğrenir, A2'yi sabit geçmişle sınar. core.py, providers.py ve rpi/pi_activity.py üzerinden motion learning çalışır. console.html ve demo_show.py sunum katmanıdır.
- python -m unittest -q 277 test OK. python demo_show.py --qwen yerel qwen3:4b ile short_arc önerdi. Hafızasız ve model öncelikli iki, hafızalı bir deneme. Yakın hedefte fark yok. Node ile betik, kayıt kartları, sekmeler ve tekrar oynatma işleyicisi kontrol edildi. Chrome ekran görüntüsü üretmedi. Pi canlı denemesi ve fiziksel doğrulama yapılmadı.
- Kalman ve hareket değişiklikleri birlikte MSLP-demo.patch içinde. K3.1 commitleri ve K3.2 çalışması hariç. Commit, push, deploy yok.
