# MSLP · 20 Aralık 2026 teslim planı

**Son saat 17.30 Türkiye saati. Hedef 17.00'de göndermek, 17.10'da teslim kaydını doğrulamak.** Son 20 dakika yalnızca yükleme veya erişim sorunları için ayrıldı.

Bugün göstereceğimiz şey, Raspberry Pi 4 üzerinde çalışan bir mühendislik asistanının kayıtlı IMU ölçümleriyle farklı jiroskop sapması tahmin yöntemlerini karşılaştırmasıdır. Teslimin çekirdeği, bağlantı gerektirmeyen bir sonuç ekranı ve doğrulanabilir bir ölçümdür. Yeni algoritma geliştirmiyoruz.

## Önce teslim koşulları · 14.25–14.35

- [ ] **Mehmet Ali** teslim sayfasını hemen açar. Zorunlu alanları, dil, dosya biçimi, boyut ve süre sınırlarını, bağlantı izinlerini ve gönderim yetkisini kontrol eder. Gerekenleri ekibe tek mesajda iletir.
- [ ] **K2, K3 ve K4** eş zamanlı olarak aşağıdaki işlere başlar. Portalın istemediği ek belge veya video için ana teslim bekletilmez.
- [ ] Portalda depo bağlantısı isteniyorsa değerlendiricinin erişimi kontrol edilir. Yetki yoksa izin verilen dosya yükleme seçeneği kullanılır. Depo görünürlüğü kendiliğinden değiştirilmez.

## Dört kişi aynı anda ne yapacak?

| Sorumlu | 14.25–15.00 | 15.00–15.40 | 15.40'ta Mehmet Ali'ye teslim |
| --- | --- | --- | --- |
| **K1 · Mehmet Ali** | Portal koşullarını çıkarır. Problem, çözüm ve sonuç metnini aşağıdaki taslaktan uyarlar. | Formun zorunlu alanlarını doldurur, ekip bilgilerini ve bağlantıları toplar. | Gönderime hazır taslak ve eksiklerin kısa listesi |
| **K2 · Ölçüm ve bilimsel iddia** | [Deney özeti](docs/PROJECT_SUMMARY.md) ile [kayıtlı sonuç ekranını](console.html) karşılaştırır. Birimleri, örnek sayısını ve yüzdeyi kontrol eder. | Aşağıdaki sonuç cümlesini doğrular. Başvuruda geçen her performans iddiasını gözden geçirir. | Tek sonuç cümlesi, kaynak ve ölçümün sınırları |
| **K3 · Demo** | Bilgisayarda `console.html` dosyasını tarayıcıda açar. **Recorded trial** sekmesini seçer. Grafik, birim ve iki RMS değerini görünür hâle getirir. | Okunaklı ekran görüntüsü alır. Video isteniyorsa portal sınırına uygun kısa kayıt yapar. Pi erişimi hazırsa yalnızca ek bir canlı durum görüntüsü alır. | Açılabilen sonuç görüntüsü ve gerekiyorsa oynatılmış video |
| **K4 · Teslim kontrolü** | [README](README.md) ve [demo rehberini](docs/DEMO_REHEARSAL.md) açar. Başvuru metninde proje adının MSLP ve bağlantıların güncel olduğunu denetler. | K3'ün çıktısını ikinci cihazda açar. Bağlantıları değerlendiricinin sahip olacağı erişimle sınar. Dosya sınırlarını ve kişisel bilgi içermediğini kontrol eder. | Kontrol edilmiş dosyalar, çalışan bağlantılar ve varsa engeller |

**Tek gönderici Mehmet Ali.** K2 metin ve sayıların, K3 görselin, K4 erişim ve dosya kontrollerinin sorumlusudur. Bugün aynı dosyada dört kişi değişiklik yapmaz. Kaynak kod değişikliği yalnızca zorunlu bir teslim engeli varsa değerlendirilir.

## Son 110 dakika

| Saat | İş | Bitti sayılması için |
| --- | --- | --- |
| 15.40–16.00 | K1 tüm zorunlu parçaları birleştirir. K2 iddiaları, K3 medyayı, K4 formu kontrol eder. | Her zorunlu alan dolu veya eksik için bir sorumlu atanmış. |
| 16.00–16.20 | Bir kez baştan sona prova yapılır. Eksik zorunlu parça varsa tüm ekip onu tamamlar. | K4 teslimi kendi cihazından açabiliyor. K2 ekranla metnin aynı sonucu verdiğini onaylıyor. |
| 16.20–16.40 | İçerik sabitlenir. K1 dosyaları yükler ve önizlemeyi açar. | Doğru sürüm, doğru ekip ve oynatılabilir medya görünür. |
| 16.40–17.00 | K1 son kontrolü yapıp gönderir. | Portal gönderimi kabul etmiş. Taslak kaydı tek başına yeterli değil. |
| 17.00–17.10 | K4 ve K1 teslim durumunu birlikte doğrular. | Varsa başvuru numarası, onay e-postası veya zaman damgalı ekran görüntüsü saklanmış. |
| 17.10–17.30 | Yalnızca eksik onay, yükleme veya erişim sorunu çözülür. | Onaylı teslim üzerinde gereksiz değişiklik yapılmaz. |

## Başvuru için hazır metin

> MSLP, sensör füzyonu geliştiren mühendislerin farklı kalibrasyon yöntemlerini karşılaştırmasına yardımcı olan, Raspberry Pi 4 üzerinde çalışan yerel bir asistandır. Durağan olduğu varsayılan MPU6500 kaydında 60 aday yöntem değerlendirildi. Seçilen yöntem, test için ayrılan 1.075 ölçüm penceresinde jiroskop sapması tahmininin RMS hatasını 0,028392 °/s değerinden 0,025753 °/s değerine düşürdü. Bu, mevcut yönteme göre %9,29 azalma anlamına geliyor. Nöroplastisiteden ilham alan sonraki hedefimiz, benzer koşullar tekrarlandığında sistemin daha önce başarılı olmuş bir yöntemi hatırlayıp yeni ölçümlerle doğrulaması.

**Sınırlar.** 600 saniye, tahminde kullanılan geçmiş veriyle hedef ölçüm arasındaki asgari süredir. 1.075 pencere aynı kayıttan gelir. Bu deney hareket hâlinde konum doğruluğunu veya yeniden başlatma sonrası öğrenmeyi kanıtlamaz. Cihaza otomatik kalibrasyon uygulanmadı.

## 60 saniyelik demo akışı

1. **0–10 sn · Problem.** “Sensör füzyonuna odaklanmak isteyen bir mühendis hangi jiroskop düzeltmesinin işe yaradığını nasıl ölçebilir?”
2. **10–25 sn · Yöntem.** Recorded trial ekranını açın. Önceden tamamlanan deneyde 60 adayın karşılaştırıldığını ve son test verisinin seçimden ayrı tutulduğunu anlatın.
3. **25–45 sn · Kanıt.** İki RMS değerini gösterin. Durağan kayıtta mevcut yönteme göre %9,29 düşüşü açıklayın.
4. **45–60 sn · Araştırma hedefi.** “Cihaz aynı koşullara döndüğünde geçmiş deneyimin ilk seçimi iyileştirip iyileştirmediğini ölçeceğiz.”

## Zaman daralırsa

- **15.00'te Pi hazır değilse** canlı bölüm iptal edilir. Yerel `console.html` yalnızca tamamlanmış deneyin sonucunu gösterir. Yeni veri toplanmasını beklemeyin.
- **15.40'ta video yoksa** video isteğe bağlıysa ekran görüntüsü kullanın. Zorunluysa K3 doğrudan kayıtlı sonuç ekranını tek çekimde anlatır. K4 dosyayı oynatıp kontrol eder.
- **16.20'de metrik uyuşmazlığı varsa** doğrulanamayan iddiayı çıkarın. Ölçümün kaynağını koruyun.
- **Yükleme başarısızsa** hata ve saati kaydedin. Portalın desteklediği biçim ve boyutla tekrar deneyin. Onay görünmeden işi kapatmayın.

Yeni sıcaklık döngüleri, adaptif yöntem seçimi, kalıcı hafıza geliştirmeleri ve UWB testleri [teslim sonrası dört haftalık araştırma planında](docs/RESEARCH_PLAN.md) yer alıyor.
