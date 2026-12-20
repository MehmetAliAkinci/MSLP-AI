# MSLP · Bir teker tahrikini kaybettiğinde robot ne öğrenebilir?

**20 Aralık 2026 · 14.30–17.30 · Türkiye saati**
**16.30** kodu sabitle · **16.50** demoyu bitir · **17.15** gönder · **17.30** son süre

**Ana deney.** Robot düz ilerlerken bir tarafta tahrik kayboluyor. Gövde beklenmedik biçimde dönüyor. MSLP kamera ve IMU ile sapmayı fark edebiliyor mu? Kalan tekerle hedefe yaklaşmanın mümkün olup olmadığını sınayabiliyor mu? Aynı sorun yeniden yaşandığında önceki başarılı denemeyi hatırlayarak daha az denemede çözüm bulabiliyor mu?

**Bugünkü teslim** bilgisayarda çalışan, sonuçları izlenebilir bir benzetimdir. Gerçek sensör kaydı varsa algılama ayrıca sınanır. MSLP donanıma komut yazmaz. Fiziksel araçta tek tekerle görev tamamlama henüz gösterilmedi. Kutuları yalnızca karşılık gelen test geçince işaretleyin.

## 1. Görevi nasıl küçülteceğiz?

Örnek görev, işaretli bir hedef bölgesine girmektir. Önce iki tekerle izlenen yolu kaydedin. Tahrik kaybında eski düz sürüş varsayımını bırakın. Kalan hareketi tahmin edin, alternatifleri aynı başlangıçtan benzetin ve hedefi değiştirmeden sonucu ölçün.

| Fiziksel durum | Denenecek çözüm | Başarı sınırı |
| --- | --- | --- |
| Bir teker kilitli, diğeri hareketli | Kaymasız modelde gövde merkezi kilitli teker çevresinde, iz genişliğinin yarısı yarıçaplı yay çizer. İzinli yay üzerindeki en yakın noktayı bulun. | Hedef bölgesi yaya değmiyorsa ileri ve geri aynı yayı tarar. Hedefe varış vaat etmeyin. |
| Bir teker tahriksiz ama serbest dönüyor | Kayıttan veya benzetimden pasif tekerin tepkisini tahmin edin. Kısa hareketten sonra yeni gövde yönüyle tahmini yenileyin. | Serbest tekeri sıfır hızda varsaymayın. Tepki belirsizse yeni gözlem önerin. |
| Taraf, hareket veya çevre belirsiz | Hareket önerisini askıya alın. Eksik kanıtı ve operatör kontrolü ihtiyacını gösterin. | Durma önerisi fiziksel durdurma veya görev başarısı sayılmaz. |

**Somut birim testi.** Sentetik iz genişliği 0,40 m, başlangıç (0, 0), yön +x, sol teker kilitli. Dönüş merkezi (0, 0,20) m. Çeyrek yay sonunda gövde merkezi (0,20, 0,20) m olur. 0,05 m toleransla bu hedef erişilebilir. (1, 0) m hedefi aynı çemberden erişilemez. Sağ kilit için y işaretini ters çevirin. Bunlar araç ölçüsü değildir.

## 2. Dört kişinin sorumluluğu

| Kişi ve deneyim | Tek başına teslim edeceği çıktı | İlk bağımlılık | Kontrol eden |
| --- | --- | --- | --- |
| K1 · Mehmet Ali · ileri yapay zekâ | Kalan hareket modeli, alternatiflerin benzetimi ve deney akışı | K3 geometrisi veya sentetik örnek | K3 |
| K2 · ileri yapay zekâ | Görsel hareket, sensör uyuşmazlığı ve deneyimden strateji sıralama | K3 zamanlı örnekleri veya yapay özellikler | K1 |
| K3 · elektrik mühendisi | Donanım doğrulaması, sinyal kalitesi ve bağımsız test etiketleri | Mevcut kayıtlar ve cihaz envanteri | K2 |
| K4 · temel yapay zekâ bilgisi | Test senaryoları, kalıcı kayıt, sonuç tablosu ve demo | K1 karar örneği ve K2 puanları | K1 |

K1 ve K2 algoritmaları geliştirir. K3 ölçümün güvenilirliğine karar verir. K4 model eğitmeden testi yeniden üretebilmelidir. Dosya adları öneridir. Her kişi kendi dalında çalışır, ortak arayüzü değiştirmeden önce tüketen kişiyle anlaşır.

### K1 · Kalan hareketi modelleme ve görevi yeniden planlama

- [ ] **14.45** Önerilen `engineering/wheel_replay.py` içinde başlangıç pozu, hedef, tolerans, iz genişliği, süre ve deneme bütçesini sabitleyin. Tek girişten sabit, geçmişsiz ve geçmişli yöntemleri çalıştırın.
- [ ] **15.30** İlk olarak kilitli teker örneğini çözün. Her adımda `v = (vR + vL)/2` ve `ω = (vR − vL)/b` ile gövde pozunu ilerletin. `b` iz genişliğidir. Gerçek tek enkoderden ikinci hız üretmeyin. Benzetimin gizli arıza etiketini karar katmanına vermeyin.
- [ ] **16.00** Adayları oluşturun. Sabit kısa yay, hedefe en yakın noktada biten yay ve kısa adımdan sonra yeniden tahmin. Ölçümle desteklenmeyen hareketleri eleyin. Her aday için son mesafeyi, sınır ihlalini ve adım sayısını hesaplayın. İlerleme yoksa veya bütçe dolduysa sonlandırın.
- [ ] **16.30** K2 sıralamasını alın, ilk tercihi K4'e yazdırın, sonra sonucu açın. Yeni gözlem eski modelle çelişirse modeli bırakıp yeniden değerlendirin. Sağlıklı duruma dönüşte normal planı geri yükleyin.

**Kabul** · Sol ve sağ kilit testlerinde yönler aynalanır. Erişilebilir hedefte toleransa giriş, diğerinde erişilemezlik gösterilir. Yalnızca yaklaşmak ayrı raporlanır. Bir kayıt tek başına denenmemiş hareketlerin sonucunu vermez. Alternatiflerin sonuçları benzetim olarak kalır.

### K2 · Kamera destekli algılama ve plastisite

- [ ] **14.45** `engineering/wheel_perception.py` için zamanlı girdi belirleyin. Duruş, düz gidiş ve bilinçli dönüşte beklenen gövde dönüşünü ayrı çıkarın. Eşikler ve art arda gereken geçerli pencere sayısı geliştirme verisinde sabitlensin.
- [ ] **15.30** Önce sentetik görsel dönüş ve IMU özelliklerini kullanın. Ardışık kareler varsa sabit arka plan noktalarını optik akışla izleyin. Aykırı eşleşmeleri eleyin. Takip edilen nokta sayısı, tutarlı eşleşme oranı ve kontrastı kaydedin. Kamera montajı ve kalibrasyonu bilinmiyorsa yalnızca doğrulanmış yön bilgisini kullanın.
- [ ] **16.00** Düz komutla çelişen sürekli dönüşü, gövde eksenine çevrilmiş jiroskop ve kamera ile karşılaştırın. Enkoder tepkisini yalnızca ölçülen tarafta ekleyin. Komut yoksa gözlenen dönüşü bildirin. Karanlıkta görsel kanıtı çıkarın. Tek kanıttan arıza tarafı veya kablo kopması sonucu üretmeyin.
- [ ] **16.30** `engineering/plasticity.py` içinde aşağıdaki puan güncellemesini ve bağlam ayrımını uygulayın. K1'e uygun adayların sırasını, dayanak kayıtlarını ve gerekçeyi döndürün. Qwen karar vermez.

**Kabul** · Bilinçli dönüş, kamera önünden geçen nesne, karanlık ve USB kesintisi tek başına tahrik alarmı oluşturmaz. Aynı kayıtları kamerayla ve kamerasız oynatın. Gecikmeyi, kaçırılan olayları ve yanlış alarmları sayın. Yapay özellik kullanıldıysa görüntü işleme doğrulanmış sayılmaz.

### K3 · Elektrik, enkoder ve referans ölçümleri

- [ ] **14.45** [Donanım notlarını](SISTEM.md#donanim) ve [ESP32 doğrulamasını](SISTEM.md#esp32) izleyin. Enkoder → ESP32 → USB → Raspberry Pi 4 zincirinde kart, port kimliği, firmware, veri biçimi ve seri hızı için doğrulandı/bilinmiyor tablosu çıkarın. UWB portunu ayırın.
- [ ] **15.30** Ölçülen tekeri, yönü, sayım/tur değerini, yarıçapı ve iz genişliğini belgeleyin. Motor sürücüsü, komut kaynağı ve varsa hata çıkışını yazın. İkinci enkoderi varsaymayın. Gerçek paket yoksa K1'e hangi değerlerin sentetik kalacağını bildirin.
- [ ] **16.00** Pi alım zamanı ile cihaz saatlerini eşleyin. Sayaç sıfırlanması, tekrar, kesinti ve zaman kaymasını işaretleyin. Kamera yönüyle pozitif jiroskop dönüşünün işaretini kontrol edin. Eski paketi sıfır hız olarak işlemeyin.
- [ ] **16.30** Normal hareket, dönüş, sabit sayaç ve paket kaybı için beklenen durumları ayrı cevap dosyasında tutun. K1 ve K2 seçimi kaydedene kadar arıza başlangıcı ve gerçek taraf gizli kalsın.

**Kabul** · K2 bir örneğin zamanını ve birimini izleyebilir. Ölçülmeyen alanlar `null` kalır. Pi kullanımı ekipte koordine edilir, RAPTOR boşta tutulur. Kablo kesme, fiziksel teker kilitleme ve motor komutu bu sprintte yoktur.

### K4 · Hafıza, senaryo testi ve gösterim

- [ ] **14.45** Aşağıdaki örneklerden bir test tablosu hazırlayın. Her satıra beklenen sonuç, gözlenen sonuç, geçti/kaldı ve kayıt kimliği ekleyin.
- [ ] **15.30** [Depolama katmanını](engineering/store.py) örnek alarak ayrı deneme veritabanına ilk kararı ve sonucu iki aşamada yazın. Aynı kaynak kaydı, pencere, aday ve sürüm tekrar işlendiğinde ikinci kez puan vermeyin.
- [ ] **16.00** Önce terminalde, zaman kalırsa [konsolda](console.html) dört bilgiyi yan yana gösterin. Robot ne gözledi, hangi yöntemi neden seçti, hedefe ne kadar yaklaştı, sonraki tercih nasıl değişti?
- [ ] **16.30** Uygulamayı kapatıp açın. Kayıt sayısını ve puanları karşılaştırın. Geçmişsiz kontrol için ayrı boş veritabanı kullanın. Aynı oturumu tekrar yükleyin ve çift güncelleme olmadığını gösterin.

**Kabul** · Her kararın dayandığı önceki oturum bulunur. Gerçek, arşivlenmiş gerçek ve sentetik veri ayrı görünür. Deney olumsuzsa ekranda başarısızlık nedeni korunur.

## 3. Plastisiteyi nasıl kanıtlayacağız?

**Öğrenilen şey** benzer fiziksel belirtilerde hangi uygulanabilir hareket stratejisinin önce denenmesi gerektiğidir. Algılama eşiğini değiştirmek veya aynı alarmı ikinci kez göstermek bu soruyu yanıtlamaz.

| Sıra | Deney | Beklenen kontrol |
| --- | --- | --- |
| N | Sağlıklı düz hareket, duruş ve komutlu dönüş | Normal davranışın referansını çıkarın. |
| A1 | Sol tarafta tahrik kaybı belirtileri, erişilebilir hedef | Eşit puanla başlayın. İlk tercihi kaydedip alternatifleri aynı başlangıçtan ayrı ayrı sınayın. |
| B | Sağ tarafta farklı tepki veya farklı zemin | Yeni bağlam için ayrı puan açın. A'nın puanlarını koruyun. |
| Yeniden açılış | Aynı hafızayı yükleyin | Yeni kanıt gelmeden puanlar değişmemeli. |
| A2 | A'ya benzeyen yeni başlangıç, farklı hedef veya gürültü | Üç kontrolün ilk tercihlerini sonuçlardan önce kaydedin. A1'i tekrar oynatmak yeni deney sayılmaz. |
| N2 | İki teker yeniden normal tepki veriyor | Arıza stratejisini bırakın. A geçmişini silmeyin. |

### Karar ve güncelleme kuralı

1. **Bağlamı gözlemden çıkarın.** Platform ve model sürümü, kullanılabilir sensörler, gözlenen yön sapması, pasif teker tepkisine ilişkin kanıt ve hedefin göreli yönünü kullanın. A1/A2 adı, gizli arıza etiketi ve gelecekteki mesafe kullanılamaz.
2. **Önce uygulanabilirliği kontrol edin.** Geçmiş puan, fiziksel kısıtı geçersiz kılamaz. Kanıt yetersizse yeni gözlem isteyin. Geometrik olarak imkânsız hedefi ayrı raporlayın.
3. **Seçimi dondurun.** Adaylar 0,50 puanla başlar. Eşitlikte sabit kısa yay, sonra hedefe göre yay, sonra yeniden tahmin gelir. Uygun olmayanları atlayın. İlk seçim ve sonuç sonrası tercih ayrı kaydedilir.
4. **Sonucu ölçün.** Önerilen ilk testte başlangıç mesafesi `d0` toleransın üstündeyse ve sınır ihlali yoksa hedefe giriş 1 puan, diğer durumlarda `0,5 × max(0, 1 − d_son/d0)` verin. Sınır ihlali 0 puandır. Eksik kanıt, zaten hedefte olma ve denenmemiş aday güncelleme üretmez.
5. **Yalnızca geçerli sonucu işleyin.** `yeni = eski + 0,20 × (ödül − eski)`. Aynı bağlamdaki başarı tercihi güçlendirir, başarısızlık zayıflatır. Önceki sürümü saklayın. Son değerlendirme boyunca hafızayı dondurun.

**K4 için sayısal test.** A1'de sabit yay mesafeyi yarıya indirir ama toleransa girmez. Ödülü 0,25, yeni puanı 0,45 olur. Hedefe göre yay toleransa girerse puanı 0,60 olur. Üçüncü aday denenmezse 0,50 kalır. B sonrası A2'de tüm adaylar uygunsa geçmişli seçim hedefe göre yay, boş hafıza seçimi sabit yaydır. Bu örnek yalnızca yazılım mantığını sınar.

### Adil karşılaştırma

K1 aynı A2 başlangıcını, hedefi, gürültü dizisini ve hareket sınırlarını üç ayrı kopyada kullanır. Sabit yöntem tek stratejiyi korur. Geçmişsiz arama eşit puanlarla, geçmişli arama A1'den kalan puanlarla başlar. İki aramaya aynı adayları ve en fazla üç deneme hakkı verin. Başarısız denemeleri sayımdan çıkarmayın.

| Soru | Ölçü | Karar |
| --- | --- | --- |
| Tahrik şüphesi zamanında oluştu mu? | Etiketli başlangıçtan ilk alarma süre, kaçırılan olay, normal koşulda yanlış alarm | Kamera katkısını aynı oturumda kamera kapalı sonuçla karşılaştırın. |
| Robot çözüm buldu mu? | İlk denemede hedefe giriş, son mesafe (m), sınır ihlali, hedefe kadar deneme sayısı | Başarısızlığı bütçe sonunda ayrıca sayın. Erişilemez vakaları ayrı gösterin. |
| Hafıza fayda sağladı mı? | A2'de üç yöntemin ilk seçim başarısı ve deneme sayısı | Geçmişli yöntem daha az denemede aynı başarıya ulaşıyor veya ilk seçimde daha sık başarıyor mu? İhlaller artarsa kazanım ilan etmeyin. |

Tek örnek mekanizmayı gösterir. Genelleme için önceden ayrılmış bağımsız oturumlarda sonuçları eşleştirin. Aynı başarı ve deneme sayısında fayda gösterilemediğini yazın. Başarılı adayın her koşulda aynı olup olmadığını sabit yöntemle kontrol edin.

## 4. İlk 15 dakikada paylaşılacak veri

| Sorumlu → alıcı | Alanlar | Kural |
| --- | --- | --- |
| K3 → K2 | `session_id, source, profile_id, boot_id, seq, t_ms, pi_rx_ns, encoders, drive_command, gyro_z_rad_s, frame_time_ns` | Saat uyumu ve geçerlilik belirtilir. Her kaynağın kökeni korunur. |
| K2 → K1 | `context, flow_direction, vision_quality, yaw_residual, suspected_side, evidence_ids, unknown_reason` | Kanıt yetersizse taraf boş kalır. |
| K4 → K2 | `weights_before, update_count, evidence_ids` | Yalnızca önceki uygun oturumlar okunur. |
| K1 → K4 | `decision_id, method_version, candidates, selected_before, reason, decision_time` | Sonuç açılmadan yazılır. |
| K1 → K2 ve K4 | `decision_id, method_id, d0_m, d_end_m, reached, violation, attempts, outcome_source` | Gerçek girdiye dayanan benzetim sonucu da sentetiktir. |
| K2 → K4 | `reward, weights_after, selected_next, skip_reason` | Sonuç ve güncelleme birlikte saklanır. |

Ham kayıtlar, görüntüler ve yerel veritabanları Git'e eklenmez. K3'ün cevap anahtarı değerlendirme aşamasına kadar ayrı tutulur.

## 5. Entegrasyon ve teslim

| Saat | Ekip kararı |
| --- | --- |
| 14.30–14.45 | K1 geometri örneğini, K2 puan örneğini, K3 mevcut sinyalleri, K4 boş test tablosunu paylaşır. |
| 14.45–15.30 | Her kişi bağımsız örneğini çalıştırır. Pi veya video yoksa yapay özelliklerle ilerleyin. |
| 15.30–16.00 | K1 tek akışta birleştirir. Önce sol kilit ve erişilebilir hedefi bitirin. Ardından sağ kilit, ulaşılamayan hedef ve veri kaybına geçin. |
| 16.00–16.30 | K3 cevap anahtarını açar. K2 kontrol sonuçlarını denetler. K4 yeniden başlatmayı sınar. K1 sürümü sabitler. Arayüz gecikirse terminal yeterlidir. |
| 16.30–16.50 | K3 kaydı alır. K1 ilk 15 saniyede sapmayı, K2 sonraki 15 saniyede alternatifleri, K4 sonraki 15 saniyede hafızayı, K1 son 15 saniyede A2 karşılaştırmasını ve sınırları gösterir. |
| 16.50–17.15 | K1 sunumu ve başvuruyu gönderir. K2 iddiaları, K3 veri etiketlerini, K4 video ve bağlantıları kontrol eder. |
| 17.15–17.30 | K4 gönderim onayını saklar. Ekip yalnızca teslim sorunlarını giderir. |

### Bugün yetişmezse ve sonraki fiziksel doğrulama

- **Yedek demo** · Teker benzetimi çalışmazsa [mevcut kayıtlı deneyi](docs/DEMO_REHEARSAL.md) gösterin. [IMU araştırma hedefinde](README.md#main-research-direction) K3 durağan A1–B–A2 bölümlerini ayırır, K2 medyan, ortalama ve EMA'yı aynı 600 saniyelik tahmin aralığında karşılaştırır. K1 seçimleri sonuçtan önce kaydeder. K4 yeniden açılışı doğrular. Adaptif akış hazır değilse yalnızca kayıtlı sonucu sunun. [Önceki %9,29 RMS azalması](docs/PROJECT_SUMMARY.md) durağan jiroskop deneyine aittir.
- **İlk donanım adımı** · [Mevcut yönlendirici](engineering/core.py) enkoder isteğini tanıyor ancak [test](tests/test_engineering.py) hâlen eksik yetenek bekliyor. K3 gerçek paketi doğruladıktan sonra K1 salt okunur okuyucuyu ve eksik/eski veri testlerini ekler. [Kamera kodu](rpi/pi_camera.py) tek kare kalitesi ölçüyor. K2'nin optik akış için zaman damgalı ardışık karelere ihtiyacı var.
- **İkinci adım** · K3 normal dönüş ve bağımsız etiketlenmiş tahrik kaybı kayıtlarını sağlar. K2 kamera katkısını sınar. K1 gerçek gövde tepkisiyle benzetim tahminini karşılaştırır. K4 gecikme, yanlış alarm ve model hatasını raporlar. Fiziksel hareket kontrolü ve bağımsız durdurma araç denetleyicisinin sorumluluğunda kalır.
- **Araştırma kapsamı** · Bu genişletme [dört haftalık IMU pilotundan](docs/RESEARCH_PLAN.md) ayrı değerlendirilir. Ayrı sonuç tabloları ve ayrı hafıza kullanılır. [Sistem referansı](SISTEM.md#ariza) güncel donanım sınırlarını açıklar.
