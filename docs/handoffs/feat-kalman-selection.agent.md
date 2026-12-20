# K3 · Kalman adayları

- Sorumlu Mehmet Ali (K3). Hedef dal `feat/kalman-selection`. GitHub DNS ve Git referans yazma engeli nedeniyle yerel feature/physical üzerinde yalnızca ayrı dosyalarda çalışılıyor. K3.1 değişiklikleri kapsam dışı.
- Amaç · Durağan IMU kestiriminde iki filtreyi ve parametrelerini mevcut bütçede karşılaştırmak. K1 deney motoru ve K2 seçim kuralları korunacak.
- Kabul · Yalnız geçmişten tahmin, değişken gürültüye tepki, geçersiz model yanıtından geri dönüş, ayrılmış veriden bağımsız seçim, mevcut testler. Pi ve motor erişimi yok.
- Uygulama · engineering/filters.py, solutions.py, tools.py ve providers.py. Ajan iki yöntem için beşer Q(20 s)/R₀ oranını dener. Pi önerisi yalnızca ek bir adaydır. Model girdileri geliştirme pencerelerinden hesaplanır. Ayrıntılar SISTEM.md ve docs/EXPERIMENT_ENGINE.md içinde.
- python -m unittest -q tests.test_kalman ile altı sentetik test geçti. 120 pencereli örnekte 30 son pencere saklandı, ağırlıklı ortalama seçildi. Gerçek sensör, Pi performansı veya fiziksel iyileşme doğrulanmadı.
- python -m unittest -q 258 test OK. git diff --check kapsam dosyalarında temiz. Ayrı yama ile K3.1 dosyaları hariç tutularak ekip incelemesi yapılabilir. Push ve deploy yapılmadı.
