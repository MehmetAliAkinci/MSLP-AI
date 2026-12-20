# MSLP · Teslim sonrası araştırma planı

**İlk sürüm hedefi — Raspberry Pi 4 yeniden başlatıldığında MSLP, benzer fiziksel koşullarda işe yaramış bir jiroskop sapması tahmin yöntemini hatırlayabilsin. Ekip, bu ilk tercihin yeni bir kayıtta ne kadar işe yaradığını ölçebilsin.**

Bu belge [proje vizyonunu](../README.md) dört haftalık bir pilot çalışmaya dönüştürür. Bu dört haftalık takvim 20 Aralık tesliminden sonra başlar. [Bugünkü teslim planı](../ROADMAP.md) önceliklidir. Görevler öneridir ve henüz tamamlanmış sayılmaz. Ekip üyelerinin isimleri kesinleştiğinde K1–K4 kodlarının yanına yazılabilir. Eski [Pi ve RAPTOR deney notları](../docs/ROADMAP.md) ayrı tutulur.

## 1. Dört kişi, dört nihai teslim

| Sorumlu | Cevaplayacağı soru | Dördüncü hafta teslimi | Teslimi doğrulayan |
| --- | --- | --- | --- |
| [K1 · Mehmet Ali](#k1) | Deney adil ve tekrarlanabilir mi? | Üç yöntemi aynı kayıtta karşılaştıran deney akışı ve sonuç raporu | K3 |
| [K2 · Öğrenme](#k2) | Geçmiş deneyim ilk tercihi iyileştiriyor mu? | Koşula göre yöntem sıralayan, gerekçesini ve belirsizliğini veren modül | K1 |
| [K3 · Sensörler](#k3) | A ve B fiziksel olarak ayırt edilebiliyor mu? | Tekrarlanabilir IMU kayıt protokolü, kalite raporu ve bağımsız oturumlar | K2 |
| [K4 · Hafıza ve arayüz](#k4) | Sistem neyi, neden hatırladı? | Sürümlü deney geçmişi, yeniden başlatma testi ve karar ekranı | K1 |

**Ortak bitiş koşulu.** Ekip dışından bir mühendis, belgelenmiş adımlarla kayıtlı deneyi çalıştırabilmeli, ilk seçimin dayandığı geçmiş kaydı bulabilmeli ve rapordaki hata değerini yeniden hesaplayabilmeli. Sonuç olumsuzsa rapor bunu açıkça göstermeli.

### Nereden başlıyoruz?

- [Deney motoru](../engineering/experiments.py) yöntem geliştiriyor, seçim yapıyor ve ayrılmış veride doğruluyor. Mevcut karşılaştırma yöntemi son beş geçerli pencerenin medyanı.
- [Veri işleme](../engineering/datasets.py) sıcaklık, jiroskop saçılımı ve reddedilen pencereleri izliyor. Durağanlık varsayımı yavaş dönüşü her zaman ayırt edemez.
- [Karar mekanizması](../engineering/core.py) bulguları kaydediyor. [Depolama katmanı](../engineering/store.py) donanım profiline göre bulgu çağırabiliyor. Aynı bulgunun yenilenmesi bağımsız oturumların geçmişini tek başına korumuyor.
- [Önceki ölçümde](../docs/PROJECT_SUMMARY.md) 10 dakikalık jiroskop tahmin hatası 0,028392 °/s değerinden 0,025753 °/s değerine indi. Sıcaklık aralığı yalnızca 1,21 °C idi. Oturumlar arası öğrenme hâlâ araştırma sorusudur.

İlk sürümde öğrenilen şey, **hangi koşulda hangi tahmin yöntemine öncelik verileceğidir**. Her oturumda sapma yeniden hesaplanır. Önceki sayısal kalibrasyon cihaza doğrudan yazılmaz. Qwen yeniden eğitimi, robot hareketi, RAPTOR üzerinde değişiklik ve XY doğruluğu iddiası bu pilotun kapsamı dışındadır.

## 2. İlk 48 saat

| Zaman | Sorumlu | Yapılacak iş | Diğer kişilerin kullanacağı çıktı |
| --- | --- | --- | --- |
| İlk toplantı, 45 dk | Tümü, moderatör K1 | Rol sahiplerini belirleyin. Aynı IMU, 600 saniyelik tahmin aralığı, birimler ve test verisine erişim sırası üzerinde anlaşın. | Karar kaydı, dört görev sahibi ve Pi kullanım takvimi |
| 1. gün | K1 | Aşağıdaki veri alanlarını sabitleyin. Bir geçerli ve bir eksik sıcaklıklı örnek hazırlayın. | Sürümlü örnek girdi ve beklenen karar |
| 1. gün | K2 | Beş pencerenin medyanını ve iki alternatif yöntemi kayıt üzerinde çalıştırın. | Aynı giriş için beklenen yöntem kimlikleri ve hata hesabı |
| 1. gün | K3 | Sabit montajla bir açılış ve ısınma kaydı alın. Pencere sıklığını ve sıcaklık eğrisini çıkarın. | Gerçekçi kayıt süresi ve örnek oturum manifestosu |
| 1. gün | K4 | Geçici SQLite veritabanında karar yazma, kapatma ve tekrar okuma deneyi yapın. | K1 ve K2'nin kullanacağı örnek geçmiş |
| 2. gün sonu | Tümü | Örnek girdiyi sensör özetinden karar ekranına kadar birlikte yürütün. | Tek bir oturum kimliğiyle izlenebilen ilk uçtan uca akış |

Pi kullanımı K3 tarafından koordine edilir. Diğer üç kişi kayıtlarla paralel çalışır. Donanım gecikirse örnekler açıkça sentetik olarak işaretlenir ve fiziksel başarı hesabına girmez.

## 3. Kişi bazında iş paketleri

<a id="k1"></a>
### K1 · Mehmet Ali — Sistem mimarisi ve deney yönetimi

**Nihai hedef:** Bir mühendis tek bir deney başlattığında MSLP aynı kayıt üzerinde üç yaklaşımı çalıştırır, seçimleri ölçümden önce kaydeder ve her sonucun kaynağını gösterir.

Başlangıç dosyaları — [core.py](../engineering/core.py), [experiments.py](../engineering/experiments.py), [tools.py](../engineering/tools.py), [test_engineering.py](../tests/test_engineering.py).

- [ ] **K1.1 · 1. hafta — Deney sözleşmesi.** K3'ün ölçüm özetini, K4'ün geçmişini ve K2'nin kararını birleştiren örnekleri hazırlayın. Her deney için kod sürümü, ayarlar, veri kimliği ve rastgelelik tohumu kaydedilsin. Mevcut deneyin referans sonucunu saklayın.
- [ ] **K1.2 · 2. hafta — Karşılaştırma.** Sabit, geçmişsiz ve hafızalı kolları ayrı durumlarla çalıştırın. İki arama koluna aynı aday havuzunu, başlangıç verisini ve hesaplama bütçesini verin. Geçmişsiz kola önceki çözümlerin başka bir yoldan taşınmasını önleyin.
- [ ] **K1.3 · 3. hafta — Doğrulama.** İlk tercihi ve arama sonundaki tercihi ayrı kaydedin. Tüm seçimler sabitlenince ortak test aralığını tek işlemde değerlendirin. Test sonuçlarını değiştirmenin daha önceki seçimi etkilemediğini otomatik test edin.
- [ ] **K1.4 · 4. hafta — Yayın kararı.** K3 ile bağımsız kayıtları çalıştırın. Her kolun hatasını, süresini, aday sayısını ve başarısız oturumlarını raporlayın. Tekrar çalıştırma adımlarını ve kısıtları yazın.

**Kabul testi.** K3 aynı kayıt, başlangıç hafızası, yapılandırma ve tohumla deneyi tekrarlar. Yöntem kimlikleri ve sayısal skorlar belirlenen tolerans içinde eşleşir. Aynı test verisi ikinci bir öğrenme olayı oluşturmaz. Sürelerin birebir eşleşmesi beklenmez.

<a id="k2"></a>
### K2 · Nöroplastisite ve adaptif öğrenme

**Nihai hedef:** Aynı cihaz tanıdık koşullara döndüğünde önceki deneyimden yararlanmak, kanıt yetersizken güvenli başlangıç yöntemini seçmek ve kararın nedenini açıklamak.

Başlangıç dosyaları — [solutions.py](../engineering/solutions.py) ve [experiments.py](../engineering/experiments.py). Önerilen yeni modül `engineering/plasticity.py`. Deney motoruna bağlantıyı K1 yapar.

- [ ] **K2.1 · 1. hafta — Adaylar.** Medyan, ortalama, kırpılmış ortalama ve üstel hareketli ortalamayı aynı geçmişle değerlendirin. Her yöntemin ifadesini, sürümünü, minimum veri ihtiyacını ve başarısızlık durumunu tabloya ekleyin.
- [ ] **K2.2 · 2. hafta — İlk seçim kuralı.** Önce cihaz, sensör ayarları ve tahmin aralığını eşleştirin. Ardından yalnızca başlangıçta ölçülen sıcaklık ve gürültüyü kullanın. Pilot veride belirlediğiniz benzerlik sınırlarını ve asgari bağımsız oturum sayısını nihai testten önce sabitleyin.
- [ ] **K2.3 · 3. hafta — Güçlendirme ve zayıflatma.** Her yöntem için benzer geçmiş oturumlardaki medyana göre bağıl kazancı hesaplayın. Başlangıç puanı olarak oturum kazançlarının medyanını deneyin. Doğrulanmış kayıplar puanı düşürsün. Eksik veriyi başarısızlık saymayın. A bağlamındaki kanıtı B'deki kayıp nedeniyle silmeyin.
- [ ] **K2.4 · 4. hafta — Katkı analizi.** Aynı geçmişi bağlam eşleştirmesi açık ve kapalı olarak yeniden oynatın. Hangi kararın değiştiğini, hatanın neden arttığını veya azaldığını örneklerle açıklayın. Bu ek analizi ana karşılaştırmadan ayrı raporlayın.

**Önerilen puan.** Her geçerli oturum için `kazanç = 1 − RMS_yöntem / RMS_sabit`. Örneğin 0,030 °/s yerine 0,027 °/s ölçülürse kazanç %10 olur. Bu örnek hesap içindir. Referans sıfırsa oran üretmeyin. Test edilmemiş yönteme puan uydurmayın. Yeterli olumlu kanıt yoksa medyana dönün ve sebebi kaydedin.

**Kabul testi.** Kontrollü örneklerde geçmiş yokken medyan seçilir. A'da tekrarlı üstünlük gösteren yöntem öne çıkar. B'de farklı bir yöntem seçilebilir. A'ya dönüşte eski kanıt erişilebilir kalır. Sensör değişikliği, eksik bağlam ve çelişkili kanıt için beklenen sonuçlar ayrı ayrı test edilir. Gerçek veride yöntem değişimi zorlanmaz.

<a id="k3"></a>
### K3 · Fiziksel sistem ve veri kalitesi

**Nihai hedef:** Ekip, karar değişikliğinin sensör koşullarından mı, montaj farkından mı, yoksa ölçüm hatasından mı kaynaklandığını inceleyebilsin.

Başlangıç dosyaları — [pi_record.py](../rpi/pi_record.py), [datasets.py](../engineering/datasets.py) ve [deney kuralları](../docs/EXPERIMENT_ENGINE.md).

- [ ] **K3.1 · 1. hafta — Ölçüm protokolü.** IMU kimliğini, montaj yönünü, örnekleme hızını, ölçüm aralıklarını, filtreyi ve başlangıç sıcaklığını kaydedin. Sabit zeminde normal ısınma eğrisini ölçün. RAPTOR aynı anda sensöre erişmesin.
- [ ] **K3.2 · 2. hafta — Pilot kayıtlar.** A1 için soğuk başlangıç, B için ısınmış cihaz, A2 için yeniden soğumuş cihaz kullanın. Her aşamada ayrı kayıt açın. A2 öncesi Pi'yi yeniden başlatın. Aynı sıcaklığa ulaşıldığını ölçümle kontrol edin. İlk plan iki pilot döngüdür.
- [ ] **K3.3 · 3. hafta — Kalite ve bağımsızlık.** Hareket, doygunluk, sabitlenmiş örnek, zaman boşluğu ve eksik sıcaklık vakalarını raporlayın. Pilot kayıtları değerlendirme kayıtlarından ayırın. Yeni kayıt planını K1 ile imzalayıp gerçek test verisini seçimler sabitlenene kadar kapalı tutun.
- [ ] **K3.4 · 4. hafta — Bağımsız tekrar.** Protokolü başka bir ekip üyesine uygulatın. Her döngü için başlangıç ve bitiş sıcaklıklarını, kabul ve ret sayılarını, koşul uyuşmazlıklarını ve yeniden başlatma zamanını teslim edin.

**Kayıt süresi.** Mevcut motor en az 80 kullanılabilir pencere bekliyor. Her hedef için en az 600 saniye eski beş geçmiş pencere gerekiyor. Bu koşuldan sonra geliştirme, seçim ve son test için sırasıyla en az 20, 10 ve 20 hedef kalmalı. Kayıt bitmeden gerçek veriyi `split(rows, 600)` ile kontrol edin. Sadece 10 dakika kayıt almak yeterli olmaz.

**Kabul testi.** K2, oturum adlarını görmeden başlangıç ölçümleriyle koşulları değerlendirebilir. A1 ve A2 eşleşmiyorsa veya A ile B ölçülebilir biçimde ayrışmıyorsa ilgili döngüyü işaretleyin. Raporlayın ve yeni protokolü ayrı bir pilotta deneyin. Sonuca göre etiket değiştirmeyin.

<a id="k4"></a>
### K4 · Kalıcı hafıza ve karar ekranı

**Nihai hedef:** Pi yeniden başladığında MSLP önceki deneyimi bulabilsin. Kullanıcı bir öneriden o öneriyi destekleyen oturumlara ve varsa geri çekilme sebebine ulaşabilsin.

Başlangıç dosyaları — [store.py](../engineering/store.py), [console.html](../console.html) ve [ajan komutları](../docs/AGENT_CORE.md).

- [ ] **K4.1 · 1. hafta — Depolama.** Mevcut bulgu tablosunu inceleyin. Her oturumu ayrı koruyan, sürümlü ve geriye uyumlu deney kayıtları tasarlayın. Eski bir veritabanının kopyasıyla geçiş testi hazırlayın.
- [ ] **K4.2 · 2. hafta — Geri çağırma.** K2'ye karar anından önce tamamlanmış, aynı donanım ve ayarlara ait geçerli sonuçları verin. Tekrar içe aktarılan kaydın ağırlığı artmasın. Sentetik ve fiziksel deneyleri ayırın.
- [ ] **K4.3 · 3. hafta — Ekran.** A1, B ve A2'yi zaman sırasıyla gösterin. Her karar için ölçülen bağlamı, ilk tercihi, destekleyen oturum sayısını, referans ve yöntem RMS değerlerini, nihai tercihi ve geri dönüş nedenini gösterin. Henüz ölçülmeyen alanlara sıfır yazmayın.
- [ ] **K4.4 · 4. hafta — Kurtarma.** Yazma sırasında kesinti, aynı kaydın yeniden işlenmesi, veritabanı erişim hatası ve eski sürüme dönüş senaryolarını test edin. Önceki öneriye dönüldüğünde geçmiş sonuçları koruyun.

**Kabul testi.** K1 bir oturum kaydeder, uygulamayı kapatır ve Pi'yi yeniden başlatır. Aynı karar ve dayanakları ekranda görünür. Aynı kaydı tekrar yüklemek destek sayısını değiştirmez. Başka cihaz profili aynı öneriyi otomatik devralmaz.

## 4. Modüller arası veri sözleşmesi

Aşağıdaki alanlar ilk sürüm için önerilir. Mevcut API ile eşleştirmeyi K1 yapar. Bir alan değiştiğinde üretici ve tüketici aynı örnek kayıt üzerinde anlaşır.

| Veri | Akış | Zorunlu içerik |
| --- | --- | --- |
| Oturum | K3 → K1, K4 | `session_id`, `cycle_id`, `source`, kayıt kimliği, cihaz, ayarlar, montaj, UTC zamanları, ret nedenleri |
| Başlangıç gözlemi | K3 → K2 | Karar anı, sıcaklık (°C), jiroskop saçılımı (°/s), geçerli pencere sayısı, profil, `horizon_s` |
| Geçmiş | K4 → K2 | Önceki oturum kimlikleri, bağlamları, yöntem sürümleri, karşılaştırmalı skorlar ve geçerlilik |
| Karar | K2 → K1, K4 | `decision_id`, seçilen ifade, sıralama, dayanak kayıtları, gerekçe, yedek yönteme dönüş nedeni |
| Sonuç | K1 → K4 | Deney kolu, ilk ve son seçim, test zaman aralığı, RMS (°/s), süre (ms), aday sayısı, karar ve kod sürümü |

**İşlem sırası**  
K3 başlangıç ölçümünü verir. K4 o andan önceki geçmişi getirir. K2 ilk tercihi üretir. K1 kararları kaydeder ve testi yürütür. K4 yalnızca tamamlanmış sonucu yeni kanıt olarak sunar.

Etiketler, dosya adları, döngü sırası ve gelecekte ölçülen sıcaklık özeti ilk seçim girdisine girmez. Aynı ham kayda yeni dosya adı verilmesi yeni kanıt üretmez. Her kolda aynı yöntem aynı hedeflerde ölçülmüşse bu ölçüm hafızada bir kez sayılır.

## 5. Ortak deney ve başarı ölçütleri

### Üç karşılaştırma kolu

| Kol | İlk tercih | Arama sonu |
| --- | --- | --- |
| Sabit referans | Son beş geçerli pencerenin medyanı | Aynı yöntem |
| Geçmişsiz arama | Yalnızca mevcut oturumun ortak başlangıç verisiyle belirlenen tercih | Mevcut motor, önceki oturum bilgisi kapalı |
| Hafızalı arama | Aynı başlangıç verisi ve uygun geçmiş kayıtlarla belirlenen tercih | Aynı motor ve bütçe, geçmişe göre sıralama açık |

İlk tercih için her iki arama koluna aynı karar süresini ve aynı başlangıç pencerelerini verin. İki kolda da aynı adayları kullanın. Qwen'ı ana karşılaştırmada kapatın veya önerilerini önceden sabitleyip iki kola da verin. Tahmin anında erişilemeyecek sıcaklık bilgisinin kullanılıp kullanılmadığını kontrol edin ve raporlayın.

### Veri ayrımı ve değerlendirme

1. **Pilot.** K3 ölçüm koşullarını, K2 bağlam sınırlarını, K1 hesaplama bütçesini belirler. K4 başlangıç hafızasının sürümünü kaydeder. Pilot performansını nihai sonuca katmayın.
2. **Planı sabitleme.** Pilot değişkenliğine göre gereken bağımsız döngü sayısını, dışlama nedenlerini ve durma kuralını önceden yazın. İki pilot döngü istatistiksel başarı için yeterlilik ölçütü değildir.
3. **Bağımsız tekrar.** Her değerlendirme döngüsüne aynı dondurulmuş başlangıç hafızasının ayrı kopyasıyla başlayın. Döngü içinde A1 ve B sonuçları sonraki aşamaya aktarılabilir. A2 sonucu o döngünün seçimlerini değiştiremez.
4. **Puanlama.** Her test hedefinde tahmin edilen üç eksenli sapma ile ölçülen durağan ortalama arasındaki Öklid uzaklığını alın. Uzaklıkların karelerinin ortalamasının karekökü oturum RMS değeridir. Aynı hedefleri tüm kollarda kullanın.
5. **Belirsizlik.** Her kontrol için aynı A2 oturumlarından eşleştirilmiş sonuçlar alın. Oturumlara eşit ağırlık vererek hafızalı kolun ortalama RMS değerini kontrolün ortalamasına bölün. %95 güven aralığını bağımsız döngüleri eşleştirilmiş biçimde yeniden örnekleyerek hesaplayın. Tek kaydın pencerelerini bağımsız oturum saymayın.

### Sonuç nasıl yorumlanacak?

| Soru | Karar kuralı |
| --- | --- |
| Hatırlama çalışıyor mu? | Gerçek yeniden başlatma sonrası A2 kararında uygun A geçmişi bulunuyor ve kaynağı gösterilebiliyor. |
| İlk tercih daha iyi mi? | A2'de her iki kontrole karşı RMS oranı en fazla 0,95 ve her iki %95 güven aralığının üst sınırı 1'in altında. |
| B'de kayıp var mı? | B sonuçlarını ayrı gösterin. Oran 1'in üzerindeyse artışı belirtin. Güven aralığının tamamı 1'in üzerindeyse gerileme olarak işaretleyin. |
| Arama hızlandı mı? | İlk karar gecikmesini, toplam süreyi, değerlendirilen aday sayısını ve tepe belleğini aynı cihazda karşılaştırın. |
| Veri yetersiz mi? | Planlanan tekrar sayısı sağlanmadıysa, koşullar ayrışmadıysa veya oran hesaplanamıyorsa sonuç açık kalır. |

**Yazılım teslimi ile araştırma sonucu ayrı değerlendirilir.** Hafıza kusursuz çalışırken sabit medyan daha iyi sonuç verebilir. Bu durumda çalışan sistemi teslim edin, üstünlük iddiasını kaldırın ve hangi koşulda kayıp görüldüğünü yazın.

## 6. Haftalık entegrasyon ve karar noktaları

| Hafta | Cuma günü birlikte gösterilecek çıktı | Geçiş koşulu sağlanmazsa |
| --- | --- | --- |
| 1 · Ölçüm | K3'ün tek kaydından K1 referans hatayı hesaplar. K4 kaydı açar. K2 aynı hatayı bağımsız doğrular. | Birimleri, zaman sırasını ve reddedilen pencereleri düzeltin. |
| 2 · Karar | Üç kol aynı pilot kaydını işler. Geçmişsiz kola veri sızmadığı gösterilir. | Yeni algoritma eklemeyi durdurun ve veri akışını düzeltin. |
| 3 · Hatırlama | Pi yeniden başlatılır. A2 seçiminin kaynağı ekranda görülür. Sensör değişiminde eski profil elenir. | Sorunu ölçüm, seçim veya saklama katmanına ayırın. Nihai kayıtları açmayın. |
| 4 · Doğrulama | Bağımsız tekrarlar, belirsizlikler, olumsuz örnekler ve demo birlikte sunulur. | Eksik tekrarları ve yeni kayıt takvimini yazın. Pilot sonucu nihai başarı olarak sunmayın. |

### Çalışma düzeni

- Pazartesi her kişi haftanın çıktılarını ve bağımlılıklarını belirler. Çarşamba örnek kayıtla entegrasyon yapılır. Cuma her kişi kendi modülünü başka bir ekip üyesine çalıştırır.
- Önerilen dallar `feature/intelligence`, `feature/plasticity`, `feature/physical` ve `feature/memory`. Ortak denemeler `develop` üzerinde yapılır. Doğrulanmış sürüm `main` dalına alınır.
- Her değişiklikte görev kodunu, test komutunu, beklenen sonucu ve ölçülen sonucu yazın. Ortak dosyalarda K1 entegrasyonu koordine eder. Ham kayıtları, yerel veritabanlarını ve erişim bilgilerini Git'e eklemeyin.
- Mevcut test komutu `python -m unittest -q`. Donanım deneyi ayrı kaydedilir. Mevcut [ajan komutları](../docs/AGENT_CORE.md) ve [deney motoru](../docs/EXPERIMENT_ENGINE.md) başlangıç referansıdır.

## 7. Son gösterim ve sonraki aşama

| Sıra | Sunan | Gösterim |
| --- | --- | --- |
| 1 | K3 | A1, B ve A2 sıcaklık eğrilerini, montajı ve elenen verileri gösterir. |
| 2 | K2 | Geçmiş yokken ve geçmiş varken ilk tercihi, puanı ve dayanaklarını açıklar. |
| 3 | K4 | Yeniden başlatma sonrası saklanan kararı ve aynı kaydın iki kez sayılmadığını gösterir. |
| 4 | K1 | Üç kolun ilk tercih ve nihai RMS değerlerini, sürelerini ve güven aralıklarını açıklar. |

Sunumda 600 saniyelik ölçümler için önceden alınmış kayıtları kullanın. Canlı yapılan yeniden başlatma ile kayıttan oynatılan ölçümleri ekranda ayırın.

**İkinci aşama — UWB ve sensör füzyonu.** İlk deney tekrarlanabilir hâle geldiğinde K3 referans konumları ve anchor görünürlüğünü kaydeder. K2 farklı görünürlük koşullarında yöntem seçimini araştırır. K4 harita ve anchor düzeni değiştiğinde geçmişi ayırır. K1 aynı güzergâhta XY RMSE, konum üretilemeyen süre ve toparlanma süresini karşılaştırır. IMU deneyinden çıkan iyileşme oranı bu aşamaya taşınmaz.
