# Hareket kestirimi ve deneyim hafızası

## Çalıştırma

Asistana `motion demo` yazın veya depo kökünde aşağıdaki komutları kullanın. Bu yollar motora, seri porta veya I²C hattına erişmez.

```powershell
python -m engineering.motion --demo
python -m engineering.motion --demo --trace
python -m engineering.motion --input recordings/motion.json --trace
```

Son komut için kullanıcı tarafından hazırlanmış tek oturumluk JSON gerekir. Aşağıdaki örnek sentetiktir.

```json
{
  "source": "SYNTHETIC",
  "track_m": 0.4,
  "initial_pose": [0, 0, 0],
  "start_s": 0,
  "samples": [
    {"t_s": 0.5, "left_m_s": 0.2, "right_m_s": 0.2, "gyro_rad_s": 0, "vision_rad_s": 0, "uwb_xy_m": [0.1, 0], "straight_command": true},
    {"t_s": 1.0, "left_m_s": null, "right_m_s": 0.2, "gyro_rad_s": 0, "vision_rad_s": null, "uwb_xy_m": null}
  ]
}
```

Gerçek arşiv için `ARCHIVED_REAL` kullanılır. Kaynak etiketi operatör beyanıdır. Aynı dosyada farklı kaynak etiketleri reddedilir. Ham görüntü, ESP32 metni ve UWB menzilleri bu biçime otomatik çevrilmez. IMU'nun durağan pencere kayıtları da hareket girdisi değildir.

- Zamanlar saniye cinsinden, aynı saatte, artan sırada olmalı. Hızlar bir önceki zaman ile satır zamanı arasındaki ortalamalardır. Kullanılamayan veya eski sinyali `null` bırakın.
- Başlangıç pozu x ve y metre, yön radyan. Gövde önü +x, sol +y, saat yönünün tersi pozitif. Teker hızları ileri yönde pozitif m/s. İz genişliği metre.
- Kamera ve jiroskop gövde dönüş hızını rad/s olarak vermeli. UWB konumu aynı haritada, etiket ofseti düzeltilmiş gövde merkezi olmalı. Dünya koordinatı ile yerel koordinatı karıştırmayın.
- `straight_command` yalnızca o aralıkta geçerli, sıfırdan farklı düz sürüş isteği doğrulandıysa true olmalı. Bilinçli dönüşte false, bilinmiyorsa null.

## Çıktı nasıl okunur?

`health` kullanılabilir görünen satır oranını ve kanal bazında ret nedenlerini verir. Bu oran kalibre edilmiş güven olasılığı değildir. `--trace` her adımda kullanılan yöntemi, uyuşmazlıkları, pozu ve kovaryans köşegenini (m², m², rad²) gösterir.

1. Öncelik jiroskopta. Kamera veya iki tekerden hesaplanan dönüş hızı eksik bilgiyi tamamlayabilir. Jiroskop ve kamera çelişirse ancak tekerler birini desteklediğinde seçim yapılır.
2. Tek teker ölçümü ve bağımsız dönüş hızı varsa kaymasız diferansiyel sürüş varsayımıyla merkez hızı hesaplanır. Örneğin sağ teker için v = vR − ωb/2. Fiziksel tahrik kaybının nedeni bu eşitlikten çıkarılamaz.
3. EKF orta açıyla ilerler. UWB ölçümünün iki boyutlu normalize yenilik karesi 9,21'i aşarsa güncelleme reddedilir. Pilot varsayımlarında UWB eksen başına standart sapma 0,10 m, ilk kovaryans köşegeni 0,01, süreç varyansları saniyede 0,0025 / 0,0025 / 0,01. Alternatif kaynağa geçince süreç varyansı dört katına çıkar.
4. Bir saniyeyi aşan boşluk, çözülemeyen çelişki veya eksik hareket girdisi pozu geçersiz kılar. Sonraki satırlarda yeni başlangıç pozu verilene kadar yalnızca varsa ham konum ayrı sunulur. Yeniden başlatmak için yeni bir kayıt bölümü gerekir.
5. Düz komut altında iki teker, jiroskop ve kamera aynı sapmayı üç ardışık örnekte desteklerse yavaş taraf için şüphe oluşur. Dönüş eşiği 0,4 rad/s, hız büyüklüğü farkı eşiği 0,1 m/s. Üst giriş sınırları 5 m/s ve 12 rad/s. Bu eşikler sentetik pilot içindir. Kablo kopması veya motor arızası kesinleştirilmez.

## Kalıcı deneyim

Durağan IMU deney motoru, son testten geçen yöntemlerin sonuçlarını aynı SQLite dosyasındaki `estimator_trials` tablosunda tutar. Kaynak, ölçülen büyüklük, veri katmanının sağladığı cihaz profili, tahmin süresi ve sürüm birlikte eşleşmelidir. Aynı profil iki fiziksel kartı ayırt edemeyebilir. A1/B/A2 adı kullanılmaz. Sadece yeni girdinin ilk satırından önce bitmiş deneyler öneri oluşturur. Eski ve yeni oturumlar birleştirilmişse geçmiş tercih görünmeyebilir.

Puan 0,5'ten başlar. Bağımsız iyileşmede 1'e, gerilemede 0'a kalan mesafenin %20'si kadar ilerler. Belirsiz sonuç puanı değiştirmez. Son testinde iyileşmiş ve puanı 0,5'in üstünde olan ilk üç yöntem yeniden sınanır. Önceki kayıtlar silinmez. Dönemi bilinmeyen eski bulgular listelenir ancak puan üretmez. Bu IMU puanları hareket stratejilerinden ayrı tutulur.

## Son gösterim

1. Windows'ta `console.html` dosyasını açın. **Motion demo** kayıtlı sentetik deneyi ve bilgisayardaki Qwen3 4B önerisini gösterir. **Replay path** hesaplanmış yayı tekrar çizer. **Recorded trial** ayrı bir gerçek durağan IMU çalışmasıdır.
2. `python demo_show.py --qwen` proje içindeki Qwen3 4B ile yeniden çalışır ve sonucu `.runtime/MSLP-Qwen.html` içine yazar. Model yanıtı yoksa Python karşılaştırması `.runtime/MSLP-offline.html` dosyasına gider. Ollama yoksa `python demo_show.py` kullanın.
3. Güncel Pi asistanında **Run with model** veya `motion learning` komutu deneyi yeniden hesaplar. Önceki servis bu komutu tanımaz. Model erişilemezse arama kurallarla sürer. `python -m engineering.motion_learning --trace` model olmadan bütün kararları gösterir.

**Tek anchor** · `anchor_xy_dz_m` içinde anchor x, y ve etikete göre yükseklik farkını metreyle, her satırda `range_m` ile eğik mesafeyi verin. Konum başlangıcı ve anchor koordinatları biliniyorsa EKF, mesafe yeniliğini tek boyutlu 6,635 eşiğiyle sınar. Mesafe tek başına yön vermez. Koordinatlar bilinmiyorsa mesafe izlenir. XY ölçümü olan satırda aynı veriyi iki kez saymamak için mesafe düzeltmesi yapılmaz. Kalite puanı son ölçüme %20 ağırlık verir. Düşük kalite sonraki tahminin süreç belirsizliğini artırır.

**Strateji deneyi** · Sol teker kilitli A1, sağ teker kilitli B. SQLite kapatılıp açıldıktan sonra A2 yeni hız ve yeni hedefle başlar. Her deneme alarm anındaki yerel koordinatlarda sıfırdan başlar. İz genişliği 40 cm, yay yarıçapı 20 cm, tolerans 2,5 cm. Kısa yay, hedef açısı ve küçük adımlarla yeniden tahmin adayları aynı simülatörde denenir. Puanlar yalnız denenen stratejiler için güncellenir. A2 ve kontrol hedefleri puan değiştirmez. Sabit yöntem tek deneme, diğer kollar en çok üç deneme yapar. Model ilk adayı seçer. Sonraki denemeleri Python sıralar. Qwen'in ağırlıkları değişmez.

`motion_demo.sqlite3` içindeki `motion_v1` tablosu yalnız sentetik veriyi tutar. Aynı kanıt tekrar puan kazanmaz. Bir engel haritası veya serbest yuvarlanan teker modeli yoktur. Hedefe erişilebilirlik bu sınırlı yarım çember için geçerlidir. Deneme sayısı fiziksel süre ölçümü değildir.
