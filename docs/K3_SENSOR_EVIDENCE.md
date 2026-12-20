# K3 · Yönlü optik akış ve zaman eşleme

Bu modül K2'nin `85680e6` sürümündeki `Window` sözleşmesi için kanıt üretir. Kamera açmaz, seri port okumaz, hareket komutu göndermez. Görüntü işleme NumPy ve OpenCV gerektirir. Modüller yoksa gerçek kareler için yön boş kalır ve `opencv_missing` raporlanır. Sentetik demo için iki paket de gereklidir.

## Gösterim

Depo kökünde çalıştırın.

```powershell
python -m engineering.sensor_evidence --demo --direction left
python -m engineering.sensor_evidence --demo --direction right
python -m engineering.sensor_evidence --demo --direction conflict
python -m engineering.sensor_evidence --demo --direction still
```

K2 henüz aynı dalda yoksa pencere ve akış sonuçları yine yazılır. Karar alanı K2 modülünün bulunmadığını belirtir. Birleşik çalışmada K2'nin kendi sınıflandırıcısı çağrılır. Sentetik çıktı bir fiziksel doğrulama değildir.

## K2 entegrasyonu

```python
from engineering.sensor_evidence import EvidenceStream, analyze
from engineering.fault_isolation import Monitor
from rpi.pi_wheel_demo import request_for

stream = EvidenceStream("REAL_SENSOR", rightward_yaw_sign=None)
monitor = Monitor('REAL_SENSOR', 'verified-profile-id', 'unique-recording-id')
rows = []

def collect(preview, gyro, command, encoder):
    row = stream.from_preview(preview, gyro=gyro, command=command, encoder=encoder)
    if row is None:
        return None
    rows.append(row)
    del rows[:-12]
    evidence = analyze(rows, monitor=monitor)
    messages, schema = request_for(evidence, row.source)
    return evidence, messages, schema
```

Bu örnek, K2 servisinde zaten çalışan Preview ile aynı süreç içinde kullanılacak çağrı biçimidir. Ekrandaki tek bir seçili kare ve daha sonra alınan IMU özeti zaman eşlemesi için yeterli değildir. Kamera iş parçacığında ağır işlem çalıştırmayın. Kısa süreli kilitle alınan son kareye ayrı tüketiciden erişin. Ayrı bir sırada biriktirilen zamanlı ölçümleri kullanın. Aynı kare yeniden işlenmez. Her yeni oturumda ve kamera kesintisinden sonra pencere listesini sıfırlayın. `from_preview` ilk karede, tekrar ve eski karede None verir. Testte kayıtlı görüntüleri işlemek için `push(frame_id, t_s, raw, ...)` kullanın.

- Kare biçimi 320 × 240 YUV420, 115200 bayt. İlk 76800 bayt parlaklık düzlemidir. Zaman Pi'nin monoton saniye saatidir. `frame_id` yalnızca kimliktir. Alım zamanları kamera pozlama anından farklı olabilir.
- Girdi sözlüklerinde `source` alanı akışla aynı olmalıdır. Desteklenen kaynaklar `REAL_SENSOR`, `ARCHIVED_REAL`, `SYNTHETIC`. Seri cihaz zamanı Pi saatine dönüştürülmeden kullanılamaz.
- `gyro` alanları `source, t_s, body_verified, gyro_z_rad_s`. Montajı doğrulanmış ve bias düzeltmesi yapılmış gövde dönüş hızı gerekir. Pozitif yön sola dönüş. Claude'un dönüşüm çıkışına bu noktada bağlanır. Ham sensör Z değeri doğrudan gönderilmez.
- `command` alanları `source, t_s, until_s, expected_yaw_rad_s`. Komutun kesintisiz geçerli olduğu aralık iki kareyi de kapsamalıdır. Bilinmeyen referans None kalır. Yüzde PWM açısal hıza çevrilmez.
- `encoder` alanları `source, t_s, speeds_m_s`. Örnek sentetik eşleme için `channels={"E1": "left", "E2": "right"}`, `track_m=0.4`. Kanal isimleri ve iz genişliği sahada doğrulanmalıdır. İşaretli ileri hızlar m/s cinsindendir. Ancak iki kanal ve iz genişliği varsa (sağ − sol) / iz genişliği raporlanır. Bu değer K2'nin komut referansı yerine geçmez.
- Jiroskop ve enkoder örnekleri kare aralığında, orta noktaya en fazla 80 ms uzakta olmalıdır. Bu tolerans değiştirilebilir. 40–500 ms dışındaki kare aralığında yön ve jiroskop eşleşmesi reddedilir.
- `row.window` K2'nin beş alanını taşır. `row.flow` piksel hareketi, izlenen nokta sayısı, RANSAC iç noktaları ve kaplanan bölgeleri içerir. `row.flags` eksikleri açıklar. K2 ve Qwen tarafına görüntü aktarılmaz.

## Yön kontrolü ve sınırlar

1. Kameranın görüşünde sabit, dokulu bir arka plan seçin. Ekip ile planlanmış ayrı kalibrasyon kaydında yönü bağımsız olarak bilinen sol ve sağ dönüşler kullanın. `rightward_yaw_sign=None` ile başlayın.
2. `engineering.optical_flow.orientation_candidate` fonksiyonuna her yönde en az üç farklı geçerli `(bilinen_yön, row.flow)` çifti verin. Sol +1, sağ −1. İki yönün işaretleri uyuşmazsa sonuç None olur. Önerilen işareti farklı kayıtta doğruladıktan sonra yeni akışa açıkça verin.
3. Düşük ışık, tek nesne hareketi, ileri sürüş, bilinçli dönüş, komut boşluğu ve ters eşleme örneklerini ayrıca sınayın. Kamera yer değiştirirse doğrulamayı tekrarlayın.

Shi–Tomasi köşeleri ileri ve geri Lucas–Kanade ile eşlenir. Bir pikselden fazla dönüş hatası elenir. RANSAC için en az %65 uyum ve 16 bölgeden en az 8'inde destek gerekir. Ölçek ve dönme kontrolünden sonra baskın yatay akış işareti değerlendirilir. Piksel kayması radyan değildir. Yanal öteleme veya görüntünün çoğunu kaplayan hareketli bir cisim de aynı akışı üretebilir. K2'nin `unexpected_turn` çıktısı teker tarafını veya güç kesilmesini kanıtlamaz.


## Arıza şüphesi, güven ve toparlanma

K2'nin kendi karar alanları korunur. Yukarıdaki örnekte K3'ün sonucu `evidence["k3"]` altında bulunur. K2'nin standart Qwen mesajı bu yeni alanı kendiliğinden içermez. K3 ağırlıkları yalnızca tanılama önerisidir. EKF veya motor davranışı otomatik değiştirilmez. Oturum bittiğinde `monitor.close()` çağrılmalıdır.

### Kısa gösterim

```powershell
python -m engineering.sensor_evidence --demo --direction left --brief
python -m engineering.sensor_evidence --demo --direction conflict --recover --brief --memory k3-demo.sqlite3
```

İkinci komutu iki kez çalıştırın. Yeni bir veritabanında ilk çalıştırma bir şüphe ve bir toparlanma kaydeder. İkincide `replayed` true, olay sayısı 2 kalır. Kamera puanı 1,00 → 0,80 → 0,84 olur. `--recover` ile son üç gözlem tutarlı olduğundan K2 çıktısı da son durumu gösterir. İlk çelişki kararını görmek için `--recover` olmadan çalıştırın.

### Karar kuralları

- Dönüş hızı büyüklüğü 0,025 rad/s altındaysa sıfır, 0,12 rad/s ve üstündeyse yön oyu üretilir. Aradaki değerlerde karar ertelenir. İki enkoder birlikte bir oy sayılır. Kamera yalnızca iyi kalitede oy verir.
- Aynı yöndeki jiroskop ile tekerlerin dönüş hızı 0,12 rad/s'den fazla ayrışıyorsa sonuç hız uyuşmazlığıdır. Kalan iki kanal aynı dönüş yönünü desteklediğinde ters yön bildiren kaynak üç kesintisiz pencereden sonra şüpheli olur. Yalnız iki kanaldan birini suçlamak mümkün değildir. Birbirine bağlı hatalar ve kayma bu kuralı yanıltabilir.
- Teker tarafı yalnızca üç kaynak yön konusunda uzlaştığında, hızlar aynı işareti taşıdığında veya biri sıfırken, iki hız büyüklüğü en az 0,05 m/s farklıysa değerlendirilir. Komutun bütün pencere boyunca geçerli, `expected_yaw_rad_s=0` ve `straight_motion=True` olması gerekir. Bu son işaret yalnızca verilmiş sıfırdan farklı düz sürüş komutuyla doldurulmalıdır. Şüpheli taraf daha yavaş olan taraftır. Hangi motorun fiziksel olarak arızalandığı kanıtlanmış değildir.
- 0,5 saniyeden büyük aralık, kopuk kare zinciri veya değişen oy dizisi ardışık gözlem sayısını sıfırlar. Şüpheden sonra `active` alanı son açık olayı korur. `suspected_sensor` ve `suspected_side` yalnız güncel yeterli kanıta dayanır.
- Kalıcı uyuşmazlıkta şüpheli sensörün puanı her doğrulanmış pencerede 0,8 ile çarpılır. Alt sınır 0,1. Üç ardışık tutarlı pencereden itibaren her güncellemede 1'e kalan farkın %20'si geri kazanılır. Eksik veri puanı değiştirmez. `advisory_weights` kullanılabilir ve şüpheli olmayan kaynakların göreli ağırlıklarıdır. Bunlar başarı olasılığı değildir.
- Hafıza için Monitor'a dördüncü argüman olarak ayrı bir SQLite yolu verin. Varsayılan hafıza geçicidir. Profil kimliğine cihaz, montaj ve kanal eşlemesi sürümünü ekleyin. Aynı kaynak ve profilde yeni oturum son puanları devralır, ardışık sayaçları devralmaz. Tek profil için oturumları sıralı işleyin. Tekrar oynatırken orijinal oturum kimliği ve zaman damgalarını koruyun. Aynı kimlik ve zamanda değişmiş veri reddedilir. Farklı oturum adıyla kopyalanan kaydı sistem kendiliğinden tanımaz. Yalnız sayısal kanıtlar, kare kimlikleri ve kararlar saklanır.
