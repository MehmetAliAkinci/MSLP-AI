# Tek teker tahrik kaybında plastisite

- Sorumlu · Mehmet Ali (K1), planlama. Hedef dal `docs/wheel-plasticity`.
- Kapsam · ROADMAP.md içinde dört kişiye ayrılmış, kamerayla desteklenen teşhis ve kalan hareket kabiliyetini sınayan deney. Kabul için geçmişli ve geçmişsiz seçim, başarısızlık, geri dönüş ve veri kaynağı ayrılmalı.
- Bağımlılıklar · SISTEM.md yerel donanım notları, README ve docs/RESEARCH_PLAN.md. Ortak kod değişmiyor.
- Engel · Yerel main 6c41bcf. GitHub DNS çözümlemesi başarısız, git switch -c docs/wheel-plasticity referans dizini oluşturamadı. Değişiklikler yerel ve commitsiz. Önceden değişmiş SISTEM.md korunacak.
- Tamamlandı · ROADMAP.md dört rol, tek teker geometrisi, kamera katkısı, A1–B–A2 karşılaştırması ve IMU yedeğini içeriyor. Fiziksel kontrol kapsam dışında.
- Kontroller · git diff --check -- ROADMAP.md geçti. Python pathlib ve re ile 12 bağlantı ve hedef başlıkları, 4 rol, 16 görev ve tablo sütunları doğrulandı. Get-FileHash SISTEM.md öncesi ve sonrası aynı. Kod ve Pi testi yapılmadı, değişiklik yalnızca belgedir.
- Sonraki adım · Git yazma ve ağ erişimi geldiğinde güncel main ile karşılaştırıp hedef dalda ekip incelemesine hazırlayın. SISTEM.md yerel eklerinin bağlantı hedefleri ana dalda ayrıca doğrulanmalı.
