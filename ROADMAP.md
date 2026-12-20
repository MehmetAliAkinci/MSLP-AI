# MSLP · Üç saatlik geliştirme ve teslim planı

**20 Aralık 2026 · 14.30–17.30 · Türkiye saati**
**16.30** kodu sabitle · **16.50** demoyu bitir · **17.15** gönder · **17.30** son süre

**Bugünün hedefi** aynı görev ikinci kez verildiğinde MSLP'nin önceki ölçümlerden yararlanarak yöntem seçmesini ve uygulama yeniden açıldığında bu tercihin korunmasını göstermek. Sunum hazırlığı demo kaydından sonra başlar.

Bu bir geliştirme planıdır. Kutular ancak ilgili test çalıştırıldığında işaretlenir. Öncelik mevcut IMU kayıtlarını bilgisayarda yeniden oynatmaktır. Raspberry Pi bağlantısı, Qwen veya yeni bir ölçüm entegrasyonu bekletmez.

## 1. Kim, ne zaman, ne teslim edecek?

| Saat | Mehmet Ali · K1 | K2 · Öğrenme | K3 · Deney | K4 · Hafıza ve ekran |
| --- | --- | --- | --- | --- |
| 14.30–14.45 | Ortak veri biçimini ve tek çalıştırma yolunu belirler. | Ödül hesabını ve eşitlik kuralını örnekle doğrular. | Kullanılabilir kayıtları kontrol eder, A1 örneğini paylaşır. | Örnek karar kaydını SQLite'a yazar ve okur. |
| 14.45–15.30 | Geçmişi okuyan, yöntem seçen ve sonucu kaydeden akışı kurar. | Ağırlık güncelleme ve sıralama modülünü test eder. | A1, B, A2 girdilerini ve yöntem başına hata değerlerini hazırlar. | Tekrarlı yazmayı engeller. Karar tablosunu örnek veriyle açar. |
| 15.30–16.00 | Dört modülü tek akışta birleştirir. | Hesaplanan ilk güncellemeyi elle kontrol eder. | Aynı veriyi tüm yöntemlere sağlar. | Karar tablosunu gerçek işlem çıktısına bağlar. |
| 16.00–16.30 | Yeniden başlatma ve geçmiş kapalı karşılaştırmasını yürütür. | Eksik veri, eşitlik ve bağlam değişimini sınar. | Yeni oturum ile tekrar yüklenen kaydı ayırır. | Kalıcı kayıtları ve ekrandaki değerleri karşılaştırır. |
| 16.30–16.50 | Çalışan sürümü sabitler, demoyu yönetir. | Sayıları ve iddiaları denetler. | Tek çekim demo kaydını alır. | Kaydı ikinci cihazda açar, yedek ekran görüntüsünü saklar. |
| 16.50–17.15 | Sunumu tamamlar ve başvuruyu gönderir. | Sonuç cümlesini doğrular. | Görsel veya videoyu teslim eder. | Dosyaları, bağlantıları ve gönderim onayını kontrol eder. |
| 17.15–17.30 | Yalnızca gönderim ve erişim sorunlarını çözer. | Gerekirse destek verir. | Yedek kaydı hazır tutar. | Onay kaydını saklar. |

**15.30 buluşması için kural:** Her kişi çalışan bir örnek ve beklenen çıktıyla gelir. Bir modül gecikirse diğerleri aşağıdaki ortak örnekle ilerler. Ortak dosyaları K1 birleştirir.

## 2. Kişisel görevler ve bitiş testleri

### K1 · Mehmet Ali — Adaptif karar mekanizması

**Teslim:** Tek komutla veya mevcut arayüzden çalıştırılabilen bir kayıt oynatma akışı. Başlangıç noktaları [core.py](engineering/core.py) ve [experiments.py](engineering/experiments.py).

- [ ] **14.45** K2–K4 ile örnek girdiyi sabitleyin. Deney akışını mevcut canlı kalibrasyondan ayrı tutun. İlk sürümde Qwen yalnızca mevcut görev yorumlama işini sürdürebilir.
- [ ] **15.30** K4'ten ilgili bağlamın geçmişini alın. K2'nin sıralamasından ilk yöntemi seçin. Seçimi ve gerekçeyi o oturumun sonuçlarını okumadan önce kaydedin.
- [ ] **16.00** K3'ün sonuçlarını K2'ye gönderin. Güncellenen ağırlıkları K4 üzerinden tek işlemde saklayın. Ekrana ilk seçim, sonuç ve bir sonraki tercih ayrı ayrı gitsin.
- [ ] **16.30** Uygulamayı kapatıp açın. A2 kararını önce geçmiş açık, ardından ayrı ve boş bir hafızayla çalıştırın. İki kararı sonuçları açmadan kaydedin.

**Kabul testi:** Kontrollü örnekte ilk seçim medyandır. A1 sonucu EMA'yı öne geçirir. B oturumu A'nın puanını değiştirmez. Yeniden başlatma sonrası A2'de EMA, boş hafızada medyan seçilir. Gerçek ölçümlerde çıkan sonuç aynen raporlanır.

### K2 — Öğrenme algoritması

**Teslim:** Önerilen `engineering/plasticity.py` modülü ve sayısal birim testleri. Yöntemler [solutions.py](engineering/solutions.py) içindeki mevcut işlemlerden seçilir.

- [ ] Üç yöntemle başlayın. Son beş pencerenin medyanı, ortalaması ve üstel hareketli ortalama (EMA). İfadeleri ve EMA parametresini testten önce sabitleyin.
- [ ] `get_weights(context)`, `update_weight(method, reward, context)` ve `rank_methods(context)` işlemlerini sağlayın. `reset_weights()` yalnızca geçici test hafızasında kullanılsın.
- [ ] Her yöntemi 0,50 ağırlıkla başlatın. Eşitlikte medyanı tercih edin. Aynı cihaz ve bağlam için yalnızca geçerli, yeni ölçümleri işleyin.
- [ ] Tekrarlı başarıda puanın yükseldiğini, kayıpta düştüğünü, eksik ölçümde değişmediğini doğrulayın.

**İlk sürüm için önerilen hesap**

```text
ödül = RMS_medyan / (RMS_medyan + RMS_yöntem)
yeni_ağırlık = eski_ağırlık + 0,20 × (ödül − eski_ağırlık)
```

İki hata da sıfırsa güncellemeyi atlayın. Negatif, eksik veya sonlu olmayan hataları reddedin. Yalnızca aynı hedef pencerelerde değerlendirilen yöntemleri karşılaştırın. Ağırlık bir tercih puanıdır. Başarı olasılığı olarak sunulmaz.

### K3 — Fiziksel veri ve deney

**Teslim:** [datasets.py](engineering/datasets.py) ile uyumlu üç ayrı girdi, kaynak bilgileri ve yöntem başına RMS tablosu.

- [ ] **A1** için geçerli bir durağan IMU bölümü seçin. Cihaz, ayarlar, sıcaklık, jiroskop saçılımı ve zaman aralığını kaydedin.
- [ ] **B** için ölçülebilir biçimde farklı bir koşul bulun. Yoksa kontrollü gürültü eklenen örneği açıkça sentetik olarak işaretleyin.
- [ ] **A2** için A1 ile benzer koşulda, örtüşmeyen yeni bir bölüm seçin. Aynı kaydın iki kesitini bağımsız fiziksel tekrar olarak saymayın.
- [ ] Adayları aynı hedeflerde değerlendirin. Mevcut 600 saniyelik deney için veri yeterliliğini `split(rows, 600)` ile kontrol edin. Veri yetersizse eşikleri düşürmeyin.
- [ ] Gerçek veride koşullar ayırt edilemiyorsa tüm A1–B–A2 akışını ayrı bir sentetik testte gösterin. Gerçek ve sentetik hafızaları ayırın.

**Kabul testi:** K1 ilk seçimi yaparken yalnızca başlangıç gözlemlerini görür. Sonuçlar ayrı gelir. Her RMS değeri için yöntem, birim, kaynak ve ölçüm aralığı bulunabilir.

### K4 — Kalıcı hafıza ve görselleştirme

**Teslim:** [store.py](engineering/store.py) üzerinden kalıcı deney kaydı ve [console.html](console.html) içinde okunabilir bir karar görünümü.

- [ ] Ayrı bir deneme veritabanı kullanın. Cihaz, ayarlar, veri kaynağı ve koşula göre geçmişi ayırın. Aynı ölçüm aralığı ve yöntem sürümü ikinci kez puan kazandırmasın.
- [ ] Önce tabloyu tamamlayın. Her satırda koşul, önceki tercih, eski puan, RMS, yeni puan, sonraki tercih ve gerekçe görünsün.
- [ ] Zaman kalırsa **Neuroplasticity** sekmesine ağırlık grafiği ve geçerli güncelleme sayısı ekleyin. Grafik yetişmezse tablo yeterlidir.
- [ ] Veritabanını kapatıp açın. Aynı deneyin yeniden yüklenmesiyle ağırlıkların ve güncelleme sayısının değişmediğini gösterin.

**Kabul testi:** K1'in A2 için kullandığı geçmiş kaydı ekrandan bulunur. Yeniden başlatma öncesi ve sonrası puanlar eşleşir. Arayüz gecikirse aynı alanlar terminal tablosunda sunulur.

## 3. İlk 15 dakikada paylaşılacak örnek

**Aşağıdaki sayılar sentetik birim testi içindir.** K1, K2 ve K4 bu örnekle K3'ün fiziksel kayıtlarını beklemeden başlayabilir.

| Aşama | Karardan önce görülen bilgi | Karardan sonra açılan sonuç | Beklenen davranış |
| --- | --- | --- | --- |
| A1 | Cihaz P1, koşul A, geçmiş boş | Medyan 0,030, ortalama 0,040, EMA 0,020 °/s | İlk seçim medyan. EMA puanı 0,50 → 0,52 olur. |
| B | Aynı cihaz, koşul B, B geçmişi boş | Medyan 0,030, ortalama 0,020, EMA 0,040 °/s | Ortalama B için öne çıkar. A'daki EMA puanı 0,52 kalır. |
| Yeniden açılış | Uygulama kapanır, aynı SQLite dosyası açılır. | Yeni ölçüm yok | Puanlar ve kayıt sayısı değişmez. |
| A2 | Aynı cihaz, koşul A, yeni oturum | Seçim kaydedilene kadar saklı | Geçmiş açıkken EMA, boş hafızada medyan seçilir. |

**Ortak veri alanları**

| Üreten | Tüketen | Alanlar |
| --- | --- | --- |
| K3 | K1, K4 | `session_id`, `source`, `profile_id`, `context`, `temperature_c`, `gyro_scatter_dps`, `window_range` |
| K4 | K1, K2 | `weights_before`, `evidence_ids`, `update_count` |
| K1 | K4 | `selected_before`, `reason`, `decision_time` |
| K3 | K1, K2 | `method_id`, `method_version`, `rms_dps`, `target_ids` |
| K2 | K1, K4 | `reward`, `weights_after`, `selected_next` |

A1 ve A2 farklı oturum kimlikleri taşır, ikisinin bağlamı A'dır. Gerçek veride bağlamı başlangıç ölçümlerinden çıkarın. Oturum adını veya gelecekteki sonucu seçim girdisi olarak kullanmayın.

## 4. Entegrasyon sırasında neyi bırakacağız?

| Kontrol saati | Engel | Karar |
| --- | --- | --- |
| 15.00 | Pi erişilemiyor veya yeni kayıt yetişmiyor. | Mevcut kayıtlarla bilgisayarda devam edin. |
| 15.30 | Fiziksel A–B–A verisi hazır değil. | Yukarıdaki sentetik örnekle yazılım akışını sınayın. |
| 16.00 | Arayüz bağlanmadı. | Terminal tablosuna geçin. Kalıcı hafıza testini koruyun. |
| 16.30 | Yeniden açılış veya adaptif seçim testi başarısız. | Son çalışan sürümü kullanın. Başarısız özelliği açıkça belirtin. Yedek olarak [Recorded trial](console.html) ekranını gösterin. |
| 16.50 | Video hazır değil. | İsteğe bağlıysa ekran görüntüsü kullanın. Zorunluysa çalışan akışı tek çekimde kaydedin. |

## 5. Son gösterim ve gönderim

- [ ] **0–15 saniye:** K1 ilk görevi ve boş hafızadaki medyan seçimini gösterir.
- [ ] **15–30 saniye:** K2 A1 ölçümüyle değişen puanı açıklar. K3 verinin gerçek veya sentetik olduğunu belirtir.
- [ ] **30–45 saniye:** K4 B bağlamını ve uygulama yeniden açıldıktan sonra korunan A puanını gösterir.
- [ ] **45–60 saniye:** K1 A2'de geçmiş açık ve kapalı kararları yan yana gösterir. İyileşme ölçülmediyse yalnızca karar değişimini anlatır.
- [ ] **16.50–17.15:** Üç kısa bölüm hazırlayın. Problem, çalışan demo, doğrulanan sonuç ve sınırları. Mehmet Ali gönderir. K4 teslim onayını saklar.

**İddia sınırı:** Önceki [kayıtlı deneydeki](docs/PROJECT_SUMMARY.md) %9,29 RMS azalması, 60 adayın değerlendirildiği durağan IMU çalışmasına aittir. Bugünkü adaptif seçimin kazancı olarak kullanılamaz. Kontrollü örnekte puan değişmesi ve kalıcı kayıt, gerçek dünyada performans artışını tek başına göstermez.

İleri doğrulama, bağımsız sıcaklık döngüleri ve UWB çalışmaları [dört haftalık araştırma planında](docs/RESEARCH_PLAN.md) yer alır.
