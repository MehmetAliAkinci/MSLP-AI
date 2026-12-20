# MSLP | Sistem ve yetenek kılavuzu

**20 Aralık 2026 · main · a6c026b · Raspberry Pi 4 ve isteğe bağlı Windows hesaplama desteği**

MSLP, sensör incelemelerini ve sınırlı mühendislik deneylerini yürüten yerel bir asistandır. Örneğin bir mühendis sensör füzyonu üzerinde çalışırken MSLP, hareketsiz IMU kayıtlarından jiroskop sapmasının on dakika sonrasını tahmin eden yöntemleri karşılaştırabilir. Önerinin dayanağını ve hangi koşullarda geçerli olduğunu kaydeder. Kalibrasyonu uygulama kararı mühendiste kalır.

Bu belge depodaki uygulamayı ve kayda geçmiş deneyleri anlatır. Canlı cihaz durumunu görmek için asistan içinde `status` ve yeni bir sensör taraması kullanın. Geçmiş deney değerleri kurulumdan kuruluma taşınmaz.

**Hızlı erişim** · [Çalıştırma](#baslat) · [Görevler](#gorev) · [Araçlar](#arac) · [Sensörler](#sensor) · [Qwen](#model) · [Deneyler](#deney) · [Hafıza](#hafiza) · [Testler](#test) · [Kod dizini](#dizin)

## 1. Sistemin sınırları ve mimarisi

| Katman | Sorumluluk | Temel kaynak |
|---|---|---|
| Başlatıcı | Seçilen modu çalıştırır, Pi bağlantısını ve tünelleri yönetir | [pi4.py](pi4.py), [pi_setup.py](pi_setup.py) |
| Kullanıcı arayüzü | Komut, durum, ölçüm, görev ilerlemesi ve rapor gösterimi | [console.html](console.html), [pi_dashboard.py](rpi/pi_dashboard.py) |
| Asistan | Kullanıcı işlemleri, periyodik gözlem, öncelik ve iptal | [pi_assistant.py](rpi/pi_assistant.py), [pi_activity.py](rpi/pi_activity.py) |
| Fiziksel ajan | Soruyu sınıflandırır, kanıt toplar ve ölçümlere dayalı cevap üretir | [pi_physical_agent.py](rpi/pi_physical_agent.py) |
| Teşhis ve çevre | Olası nedenleri sınar, çevre ipuçlarını karşılaştırır | [pi_investigate.py](rpi/pi_investigate.py), [pi_explore.py](rpi/pi_explore.py) |
| Mühendislik motoru | Hedefi kanıtlara ayırır, aday geliştirir, doğrular ve raporlar | [engineering/core.py](engineering/core.py) |
| Hesaplama | Yerel model, PC desteği ve kaynak seçimi | [providers.py](engineering/providers.py), [pc_compute.py](pc_compute.py) |
| Kalıcı kayıt | Oturum, ölçüm, karar, bulgu ve kullanılan test dönemi | [pi_memory.py](rpi/pi_memory.py), [store.py](engineering/store.py) |

**Soru, görev ve araç farklı kavramlardır.** “UWB neden çalışmıyor?” bir kullanıcı sorusudur. Etiketin paket gönderip göndermediğini belirlemek gereken kanıtlardan biridir. `check_uwb` fiziksel ölçümü yapan araçtır. Birden fazla görev aynı aracı kullanabilir. Aşağıdaki sayılar bu nedenle toplanmamalıdır.

| Arayüz | Kapsam |
|---|---|
| Fiziksel ajan | 8 soru kategorisi ve 1 ret sınıfı |
| Teşhis | 5 problem ailesi |
| Asistan | 2 periyodik gözlem türü |
| Basit hedef planlayıcısı | 3 hazır hedef |
| Mühendislik motoru | 8 anahtar sözcük grubu, model için 4 teknik seçenek ve ret, deney için 2 ölçüm türü |
| Araç kayıtları | Fiziksel ajanda 10, mühendislik motorunda 8 kayıt. Donanım keşfi ve UWB okuma adları ortaktır. |

<a id="baslat"></a>

## 2. Çalıştırma ve günlük kullanım

Komutlar yapılandırılmış Windows bilgisayarında proje kökünden çalıştırılır. SSH anahtarı, Pi üzerindeki Python ortamı, model dosyaları ve donanım izinleri ayrı kurulum gerektirir. RAPTOR ile aynı fiziksel sensörü eşzamanlı okumayın.

```powershell
$env:MSLP_SSH_KEY = "$HOME\.ssh\raptor_logger"
python pi4.py --assistant
```

Pi hazır olduğunda [yerel paneli](http://127.0.0.1:8765/) açın. Asistan oturumu terminalle birlikte kapanır. Kalıcı kullanım için aşağıdaki komutları ihtiyaca göre ayrı ayrı çalıştırın.

| PowerShell komutu | Sonuç |
|---|---|
| `python pi4.py --assistant --service` | Pi üzerinde terminalden bağımsız asistan başlatır |
| `python pi4.py --connect` | Çalışan servise panel tüneli açar ve PC desteği sunar |
| `python pi4.py --connect --no-pc` | Hesaplama desteği sunmadan bağlanır |
| `python pi4.py --stop-service` | Bağımsız asistanı durdurur |
| `python pi4.py --discover` | Model başlatmadan işletim sisteminin cihaz envanterini inceler |
| `python pi4.py --help` | Bu sürümün tüm başlatıcı seçeneklerini listeler |

[systemd kullanıcı servisi](deploy/physical-ai.service) isteğe bağlıdır. Betikler otomatik kurmaz. Şablon `~/physical_ai/current` altında çalışır, 2500M bellek sınırı kullanır ve hata sonrasında 30 saniye bekleyerek yeniden başlatır. Terminalden ayrılabilme ve cihaz açılışında otomatik başlama ayrı özelliklerdir.

### Asistan içindeki komutlar

Aşağıdaki komutlar PowerShell yerine asistanın komut alanına girilir. İngilizce ifadeler kodun beklediği biçimdedir.

| Komut | Kullanım |
|---|---|
| `help`, `status`, `tools` | Yardım, görev durumu ve mühendislik araçları |
| `ask Which sensors are available?` | Fiziksel ajana tek soru |
| `imu`, `location` | Bir kez IMU veya çevre gözlemi |
| `start imu`, `start location` | Sırasıyla 15 ve 60 saniyelik nominal aralıklarla gözlem. Bunlar sensör örnekleme frekansı değildir. |
| `stop imu`, `stop location` | İlgili periyodik görevi kapatır |
| `imu report` | Kayıtlı IMU deneyini gösterir |
| `cancel`, `priority`, `resume`, `q` | Etkin işlemi iptal eder, işleri duraklatır, sürdürür veya etkileşimli oturumdan çıkar |
| `goal imu`, `goal uwb`, `goal localization` | Basit planlayıcı ile sapma, menzil veya konum yeterliliğini inceler |
| `plan`, `continue goal`, `retry goal`, `stop goal` | Basit hedefi görüntüler, ilerletir, yeniden dener veya durdurur |
| `objective Evaluate gyro bias held for 10 minutes` | Numaralı mühendislik hedefi açar |
| `objectives`, `objective report 4` | Son hedefler ve örnek olarak 4 numaralı hedefin raporu. Kendi kurulumunuzdaki kimliği kullanın. |
| `experiments`, `findings` | Deney kayıtlarını ve saklanan bulguları getirir |
| `continue objective`, `run objectives` | Motoru bir adım veya çalışabilir adımlar boyunca ilerletir |
| `pause objective 4`, `resume objective 4`, `stop objective 4` | Tek hedefin yaşam döngüsünü yönetir |
| `retry objective 4`, `recheck objective 4` | İlki hedefi yeniden dener. İkincisi seçilmiş yöntemi değiştirmeden daha sonraki verilerde tekrar sınar. |

Panelde `/` asistan görünümünü, `/classic` klasik görünümü açar. `GET /api/state` durum sağlar. Kontrol etkinse `POST /api/mission` ve `POST /api/cancel` görev ve iptal taleplerini işler. Donanımsız sunum için [console.html](console.html) içindeki **Recorded trial** seçeneği arşiv sonucunu gösterir.

<a id="gorev"></a>

## 3. Görev yönlendirmesi

### 3.1 Fiziksel ajan

`python pi4.py --agent` ile başlar. Donanıma müdahale isteyen talepler önce elenir. Tek anlama gelen açık ifadeler kurallarla eşleştirilir. Belirsiz ifadelerde Qwen sınırlı listeden seçim yapabilir. Model yoksa anahtar sözcükler denenir. Kanıt eksikse sonuç `INCOMPLETE` olabilir. Panelde **Who decided what** bölümü yorumun kaynağını gösterir.

| Sınıf | Örnek soru | Gerekli kanıt |
|---|---|---|
| `sensors` | Which sensors are connected? | Kamera, IMU, UWB ve rapor |
| `position` | Where am I? | Görüntü kalitesi, IMU kararlılığı, UWB yeterliliği ve konum engelleri |
| `camera` | Why is the image dark? | Kare kalitesi |
| `stationary` | Am I moving? | IMU kararlılığı |
| `uwb_why` | Why is UWB unavailable? | Etiket, paket ve anchor durumu |
| `changes` | What changed since the last scan? | Üç sensörün güncel verisi ve önceki ölçümle karşılaştırma |
| `alternative` | What can I use instead of UWB? | Üç sensörün kullanılabilirliği. Alternatif sensörün konum doğruluğunu garanti etmez. |
| `full_diagnostic` | Run a full diagnostic. | Üç analiz, konum yeterliliği, karşılaştırma ve rapor |
| `unsupported` | Start the motors. | Araç çalıştırılmaz |

Ajan soru başına en fazla 12 farklı araç kullanacak şekilde sınırlandırılmıştır. Kayıtlı fiziksel araç sayısı 10'dur. Süresi dolan sensör verisi bir kez yenilenebilir. Yeni soru yeni ölçüm gerektirir. USB değişiklikleri boşta yaklaşık iki saniyede bir denetlenir.

### 3.2 Teşhis

`python pi4.py --investigate` bir sorunu en fazla beş deneyle araştırır. Qwen özellikle kamera, UWB ve IMU için kayıtlı hipotez veya test önerebilir. Python geçersiz, gereksiz veya yinelenen seçimleri eler. Konum ve kalan yetenekler için sıra kurallarla belirlenir.

| Problem | Ayırt edilmeye çalışılan olasılıklar |
|---|---|
| `camera` | Düşük ışık, kapalı lens, aşırı pozlama, meşgul kamera, eksik kamera, normal görüntü |
| `uwb` | Etiket yok, port meşgul, veri yok, anchor yok, yetersiz anchor, kesintili menzil, yeterli menzil |
| `imu` | Sağlıklı, yanıt yok, meşgul, donmuş değerler, ofset veya ölçek, hareket veya titreşim, yapılandırma sorunu |
| `localization` | Etiketten çözücüye kadar zincirde eksik bağlantı, anchor geometrisi ve çözücü eksikliği dahil |
| `capabilities` | Arıza sonrasında görüntü, hareket ve mesafe ölçümünden hangileri kullanılabilir? |

Tek karanlık kare hem zayıf ışık hem kapalı lens ile açıklanabilir. Hipotez listesinde bir nedenin bulunması o nedenin doğrulandığı anlamına gelmez. [Teşhis karşılaştırmasında](docs/INVESTIGATION.md) modelin kullanıldığı 16 vakada 5 kez daha az, 10 kez aynı ve 1 kez daha fazla test gerekti. Model yaklaşık 19 saniye ek yük getirdi. Hız önceliğinde kurallı karşılaştırma için `--no-llm` kullanılabilir.

### 3.3 Basit hedef ve mühendislik hedefi

[Basit planlayıcı](rpi/pi_planner.py) tek kalıcı hedef ve 18 adımlık sınırla çalışır. IMU karşılaştırmasında sekiz vektörün beşi kestirim, üçü değerlendirme içindir. Bu kısa kontrol, aşağıdaki ayrılmış veriyle yapılan kapsamlı deneyden farklıdır.

[Hedef motoru](engineering/core.py) önce anahtar sözcükleri dener. Tanınmayan ifadeyi model yalnızca `gyroscope`, `accelerometer`, `localization`, `uwb` veya `unsupported` olarak sınıflandırabilir.

| Tanınan hedef | Beklenen çıktı | Bugünkü kapsam |
|---|---|---|
| Gyroscope | `validation:gyro_bias` | Durağan jiroskop sapması tahminini sınar |
| Accelerometer | `validation:accel_rest` | Duruş ivme vektörünü sınar |
| IMU | Yukarıdaki iki çıktı | Her iki büyüklük için ayrı kanıt ister |
| Localization | `localization` | Konum hesabının eksiklerini listeler |
| UWB | `uwb` | Menzil kanıtını toplar |
| Encoder / odometry | `wheel_encoder` | İlgili mühendislik aracı eksik |
| Camera calibration | `camera_calibration` | İç parametre kalibrasyonu aracı eksik |
| Magnetometer | `magnetometer` | İlgili mühendislik aracı eksik |

<a id="arac"></a>

## 4. Araç kataloğu

### Fiziksel ajan

[Kaynak ve önkoşullar](rpi/pi_tools.py). Süre sütunu araç tanımındaki zaman sınırıdır. Normal ölçüm süresi daha kısa olabilir.

| Araç | Girdi ve işlem | Üretilen kanıt | Sınır |
|---|---|---|---|
| `discover_hardware` | USB, seri port, I²C ve kamera işletim sistemi bilgileri | `inventory` | 5 sn |
| `check_camera` | Envanterden uygun kamerayı bulur, bir kare alır | `camera` | 35 sn |
| `check_imu` | Bir saniyede 50 MPU6500 örneği okur | `imu` | 10 sn |
| `check_uwb` | Uygun T2 portundan dört saniye okur | `uwb` | 10 sn |
| `analyze_camera_quality` | Güncel parlaklık ve kontrastı değerlendirir | `camera_quality` | 5 sn |
| `analyze_imu_stability` | Güncel IMU örneklerinde kararlılığı inceler | `imu_stability` | 5 sn |
| `analyze_uwb_availability` | USB bağlantısı, paket ve menzil düzeyini açıklar | `uwb_availability` | 5 sn |
| `evaluate_localization_capability` | Mutlak konum için eksikleri belirler | `localization` | 5 sn |
| `compare_previous_measurements` | Geçmiş ve güncel sonuçları karşılaştırır | `comparison` | 5 sn |
| `generate_system_report` | Sağlık ve yetenek özetini derler | `report` | 5 sn |

### Mühendislik motoru

[Araç tanımları](engineering/tools.py) ve [kayıt mekanizması](engineering/registry.py). Yıldız işareti yerine `gyro_bias` veya `accel_rest` gelir. Motor istenen sonuçtan geriye doğru önkoşulları bulur. Çalışmaya hazır olanlardan kısa sürede tamamlanması beklenen aracı önce seçer.

| Araç | Gerekli kanıt | Çıktı ve etkisi |
|---|---|---|
| `discover_hardware` | Yok | `hardware` envanteri, 900 sn geçerli |
| `recall_findings` | Ölçüm türü | `history:*` ile uyumlu geçmiş bulgular ve yöntemler |
| `inspect_dataset` | Geçmiş | `dataset:*` ile kaynak, yapılandırma, pencere sayısı ve kullanılmamış dönemler |
| `characterize_noise` | Veri kümesi | `noise:*` ile gürültü, sürüklenme, sıcaklık etkisi ve Allan sapması. En az 10 pencere kontrolü |
| `develop_solution` | Veri ve gürültü | `solution:*` ile seçilen aday, tablo ve geliştirme sınırı. Deney kaydı oluşturur. |
| `validate_solution` | Dondurulmuş aday | `validation:*` ile karar, metrik ve öneri. Kullanılan son test dönemini işaretler. |
| `check_uwb` | Envanter ve uygun port | `uwb` ile paket başına en yüksek anchor sayısı ve yeterlilik düzeyi, 900 sn geçerli |
| `assess_localization` | Donanım, UWB ve jiroskop doğrulaması | `localization` ile eksikler. Kısmi kanıtla değerlendirebilir. |

<a id="sensor"></a>

## 5. Fiziksel sensörler ve çevre

[Durum katmanı](rpi/pi_state.py) kaynak ve ölçüm zamanını saklar. Fiziksel ajanda kamera 30, IMU 10, UWB 20 saniye sonra güncelliğini kaybeder. Bu süreler mühendislik envanterinin geçerlilik süresinden bağımsızdır.

- `OPERATIONAL` kullanılabilir ölçümü, `DEGRADED` sınırlı kaliteyi, `CONNECTED` bağlantı kanıtını belirtir.
- `UNAVAILABLE` erişilememe, `BUSY` başka bir kullanıcının kaynağı tutması, `UNVERIFIED` ise güncel doğrulama eksikliğidir.

**IMU.** MPU6500 I²C üzerinden okunur. Durağan kabul edilen bir pencerede jiroskobun ortalaması sapmaya, ivmeölçerin ortalaması yerçekimi yönüne ilişkin kanıt sağlar. Çok yavaş dönüş sapma gibi görünebilir. İvme vektöründeki değişim yönelimden de kaynaklanabilir. Bu deney tek başına tam eksen kalibrasyonu veya hareketli konum kestirimi sağlamaz.

**Uzun kayıt.** Pi üzerindeki proje dizininde `python3 -I -B rpi/pi_record.py --hours 8` süreli kayıt başlatır. `touch ~/physical_ai/recordings/STOP` tamamlanma talebidir. [Kaydedici](rpi/pi_record.py) aynı I²C kilidini kullanır, RAPTOR okuyucusu varken çekilir ve asistanın periyodik sensör izlemesi sırasında bekler. JSONL kaydındaki ham çerçeve zaman ofseti, üç ivme ekseni, sıcaklık ve üç jiroskop eksenini içerir. Zaman ofseti 0,1 ms birimindedir.

**UWB.** T2 etiketi J-Link CDC seri bağlantısından okunur. USB bağlantısı, paket alınması, geçerli mesafe ve XY çözümü ayrı aşamalardır. Dört saniyede 20 paket geldiği halde kullanılabilir menzil bulunmayan gerçek kayıt vardır. 2B çözüm için en az üç uygun anchor, ölçülmüş koordinatlar ve doğrulanmış çözücü gerekir. MSLP'nin bu akışı doğrulanmış canlı XY üretmez.

**Kamera ve OCR.** OV5647 kare istatistikleri ile metin okuma ayrı işlemlerdir. [OCR süreci](rpi/pi_ocr.py) görüntüyü saklamadan metin satırları, aydınlık bilgisi ve 64 bit görünüm özeti üretir. Qwen burada metin ipuçlarını yorumlar. Serbest görsel nesne tanıma yeteneği varsayılmamalıdır.

**Konum ipucu.** `python pi4.py --explore --watch` kamera metni, Wi-Fi, hareket ve UWB gözlemlerini birlikte toplar. Enter yeni gözlem, `p` duraklatma, `q` çıkıştır. `--wifi-sudo` yalnızca önceden izinli sistemde ağ listesini okumak içindir. Tabela ve ağ adları güvenilmeyen veridir. Komut olarak yürütülmez.

| Kanıt | Ortam yorumu |
|---|---|
| Kamera ve Wi-Fi aynı türü destekliyor | Muhtemel ortam türü |
| Tek kaynakta sözcük kuralı eşleşiyor | Olası ortam türü |
| Sadece model öneriyor veya karşı kanıt var | Zayıf ipucu |
| İpucu yok veya çelişki dengeli | Bilinmiyor |
| Metin özel ad olarak sınıflandırılmış | Okunduğu biçimiyle olası ad |

Aynı tabelayı tekrar okumak bağımsız ikinci kaynak sağlamaz. Sistem gözlemi geçmişle karşılaştırır. Mekân tahminini koordinat veya kesin kimlik olarak sunmaz. [Çevre politikası](docs/ENVIRONMENT.md)

<a id="model"></a>

## 6. Qwen, Python ve kaynak yönetimi

Qwen ihtiyaç üzerine çağrılır. Her örnek için model çalıştırılmaz. Örneğin “Everything I photograph comes out black” ifadesini kamera problemiyle ilişkilendirebilir. Karanlık kararına dayanak olan piksel değerlerini sensör okuyucusu üretir.

| İş | Karar sahibi |
|---|---|
| Açık istek, yasak işlem, önkoşul, veri güncelliği | Python kuralları |
| Belirsiz soru veya mühendislik konusu | İzinli etiketler arasından model seçimi |
| Arıza hipotezi ve test önerisi | Uygun modda Qwen önerisi, Python kontrolü |
| Tabela ve ağ adı yorumu | Sözcük kuralları ve gerekirse model. Kanıt birleştirme Python'dadır. |
| Yeni kestirici adayı | Hazır yöntemler, varyasyon araması ve uygunsa PC modeli |
| Sayısal sonuç, başarı kararı, öneri ve rapor | Ölçüm ve Python hesapları |

Fiziksel ajanın belgelenmiş çalışma düzeni llama.cpp üzerinde Qwen3-1.7B Q4_K_M, 1.024 token bağlam, tek istek yuvası ve varsayılan üç iş parçacığıdır. Kısa niyet yanıtı en fazla sekiz tokendir. Komut önbelleği `~/physical_ai/prompt_cache` altındadır. Model veya talimat değişirse ilk çağrı uzayabilir. [Ajan mimarisi](docs/AGENT_ARCHITECTURE.md)

### Uyarlanabilir asistan

[Kaynak seçimi](rpi/pi_assistant.py) tabloyu üstten aşağı değerlendirir. Bir satırdaki koşullardan biri yeterlidir.

| Kullanılabilir RAM | Sıcaklık | CPU | Seçim |
|---|---|---|---|
| < 700 MiB | ≥ 78 °C | ≥ %90 | Bekle |
| < 1300 MiB | ≥ 72 °C | ≥ %70 | Kurallarla sınırla |
| < 2200 MiB | ≥ 65 °C | ≥ %45 | Qwen3 0.6B |
| Diğer | Diğer | Diğer | Qwen3 1.7B |

[Kaynak yöneticisi](engineering/resources.py) gerektiğinde hemen daha düşük seviyeye geçer. Üst seviyeye çıkmadan önce koşulların varsayılan olarak 30 saniye iyi kalmasını bekler. Konum gözlemi yalnızca kurallar için yeterli kaynak bulunduğunda ertelenebilir.

### PC desteği

Pi sensör, planlama, kayıt ve nihai karardan sorumludur. PC'deki yardımcıya Pi'nin `127.0.0.1:11503` adresinden ters SSH tüneliyle erişilir. PC ucu yerel ve rastgele port kullanır. Oturuma özel erişim belirteci bağlantı bitince kaldırılır. Yardımcı sınırlı model isteği ve aday değerlendirmesi sunar. Genel kabuk erişimi sağlamaz.

- Tanınmayan hedefte ilk tercih uygun PC üzerindeki Qwen3 4B'dir. Gerektiğinde Pi modeli denenir.
- Yeni matematiksel yöntem önerisi PC modelinden alınabilir. PC yoksa hazır yöntemler ve varyasyonlar kullanılabilir. Pi'deki küçük modelin aday üretmesi varsayılmaz.
- Büyük değerlendirme işleri PC'ye gönderilebilir. Kullanılamıyorsa Pi hesaplar. Hedef yorumuna 180, öneriye 120 saniyelik süre sınırı uygulanır.
- PC tarafında CPU %85 veya GPU %60 üzerindeyken yardımcının kendi yakın dönem yükü hesaba katılarak yoğunluk değerlendirilir. Model üç dakika boşta kalınca kaldırılır. [Hibrit hesaplama](docs/HYBRID_COMPUTE.md)

<a id="deney"></a>

## 7. Mühendislik deneyinin tamamı

**Örnek amaç** — Cihaz harekete geçtiğinde on dakika boyunca yeni durağan referans alınamadığını varsayalım. Hareket öncesi ölçümlerden hangi yöntem jiroskop sapmasını daha iyi tahmin eder? Sistem zaman boşluğunu geçmiş durağan kayıtta canlandırır. Gerçek hareket sırasında oluşacak hatayı doğrudan ölçmez.

1. **Hedefi ayır.** `Evaluate` doğrulanmış bir değerlendirme ister. `Improve` mevcut yöntemi geçmeyi gerektirir. İyileştirme için en fazla iki tur öngörülür ve ikinci tur yeni test verisi ister.
2. **Kaynağı kontrol et.** [Veri katmanı](engineering/datasets.py) zaman, donanım profili, birim, ölçüm alanı ve reddedilen pencereleri izler. Sensör aralığı, filtre ayarı veya poz değişimi farklı veri kümesi gerektirebilir. Geçmişten yalnızca uyumlu bulgular alınır.
3. **Referansı belirle.** `gyro_bias` için `gyro_mean_dps` ve sıfır dönüş varsayımı kullanılır. `accel_rest` için `accel_mean_g` ve sabit yerçekimi vektörü kullanılır. İkinci deneyin ölçtüğü büyüklük sabit yöndeki ivme vektörüdür.
4. **Zamana göre böl.** İlk %50 geliştirme, sonraki %25 seçim, son %25 nihai test içindir. Motorun alt sınırları toplam 80, son testte 20 ve geçmişte 5 penceredir. Zaman boşluğu ve kalite şartları nedeniyle daha fazla kayıt gerekebilir.
5. **Aday geliştir.** Başlangıç yöntemi `median(last(5, history))` ifadesidir. Düzeltmesiz seçenek, hazır formüller, uyumlu geçmiş çözümler ve varsa model önerileri denenir. İyi adaylar değiştirilerek 60 adaylık bütçe kullanılır. Aynı davranışı üreten tekrarlar elenir.
6. **Seçimi dondur.** En iyi altı aday ve en iyi sonucun %2 yakınındaki en fazla üç daha basit aday seçim diliminde değerlendirilir. Verinin ayırt edemediği durumlarda basit çözüm tercih edilir.
7. **Bağımsız son kontrolü yap.** Seçilen tek formül, başlangıç yöntemiyle aynı saklı dönem üzerinde bir kez karşılaştırılır. Tahmin anına örneğin 600 saniyeden yakın ölçümler geçmişe alınmaz. Kullanılan dönem kaydedilir.
8. **Karar ver.** Hata oranı aday RMS değerinin mevcut RMS değerine bölümüdür. Komşu hataların bağımlılığını gözetmek için eşleştirilmiş blok bootstrap ile %95 aralık hesaplanır. `recheck objective <n>` aynı formülü yeni dönemde ayar yapmadan sınar.

### 14 izinli işlem

| Grup | İşlemler | Anlamı |
|---|---|---|
| Geçmiş seçimi | `last`, `recent` | Son N pencere veya yakın zaman |
| Filtreleme | `inlier`, `quiet` | Aykırı değerleri eleme veya düşük gürültülü pencere seçme |
| Sıcaklık | `temp_adjust` | Sıcaklığa bağlı değişimi hesaba katma |
| Merkez tahmini | `mean`, `median`, `trimmed`, `huber` | Ortalama, medyan, kırpılmış ortalama, dayanıklı kestirim |
| Ağırlıklandırma | `weighted`, `ema` | Ağırlıklı veya üstel hareketli ortalama |
| Kontrol ve birleşim | `zero`, `blend` | Sıfır referansı veya iki tahminin karışımı |

Örneğin `blend(0.5, mean(last(20, history)), ema(900, history))` son 20 pencerenin ortalamasını üstel tahminle eşit ağırlıkta birleştirir. Bu bir örnek ifadedir. [Ayrıştırıcı](engineering/solutions.py) türleri, parametre sınırlarını ve en fazla 12 işlem koşulunu kontrol eder. Serbest Python kodu çalıştırılmaz.

| Deney kararı | Ölçüt | Yorum |
|---|---|---|
| `IMPROVED` | %95 aralığın tamamı 1 altında ve RMS düşüşü en az %5 | Adayı öner |
| `REGRESSION` | Aralığın tamamı 1 üzerinde | Yeni yöntem daha kötü |
| `NO_MEASURABLE_IMPROVEMENT` | Diğer geçerli karşılaştırmalar | Mevcut yöntemi koru |

**Görev durumu ile bilimsel sonuç ayrı kayıtlardır.** `CREATED` ve `PLANNING` hazırlığı, `ANALYZING`, `ANALYZING_RESULTS`, `DEVELOPING_SOLUTION` ve `VALIDATING` işlem aşamalarını gösterir. `WAITING_FOR_DATA` yeni veri, `WAITING_FOR_CONDITIONS` uygun koşul bekler. `PAUSED` ve `STOPPED` kullanıcı kontrolünü gösterir. `COMPLETED` hedefin yerine geldiğini, `BLOCKED` bir gereksinimin eksik olduğunu, `FAILED` başarısızlığı belirtir. `WAITING_FOR_HARDWARE` ve `RUNNING_EXPERIMENT` gelecekteki araçlar için ayrılmıştır. [Motor kılavuzu](docs/AGENT_CORE.md)

### Kaydedilmiş gerçek deneyler

| Büyüklük | Tahmin boşluğu | Mevcut RMS | Aday RMS | Son test penceresi |
|---|---:|---:|---:|---:|
| Jiroskop sapması | 10 dk | 0,028392 °/s | 0,025753 °/s | 1.075 |
| Durağan ivme vektörü | 2 dk | 0,000886 g | 0,000784 g | 27 |

[Özgün deney özetinde](docs/PROJECT_SUMMARY.md) 4 numaralı hedefte 60 aday karşılaştırılmıştır. Üstel ortalama ile son 20 pencerenin ortalamasını eşit ağırlıkla birleştiren yöntem jiroskop RMS değerini %9,29 azaltmıştır. Hata oranının %95 aralığı 0,8935–0,9196'dır. Sıcaklık aralığı yalnızca 1,21 °C'dir. Bu sonuç titreşim, farklı oturumlar, hareket veya XY doğruluğu için genellenemez. Donanıma kalibrasyon yüklenmemiştir.

<a id="hafiza"></a>

## 8. Hafıza, hata kurtarma ve nöroplastisite

Pi 4 çalışma kökü `~/physical_ai/` olarak korunmuştur. Eski adı MALI olan projenin güncel adı MSLP'dir. Başlatıcı önce `MSLP_SSH_KEY`, yoksa eski `MALI_SSH_KEY` değerini okur. Windows proje klasörünün adını değiştirmek gerekmez.

| Kayıt | Sakladığı bilgi | Kullanım |
|---|---|---|
| `agent_memory.sqlite3` | `requests`, `actions`, `events`, `investigations`, `environment_looks`, `interpretations` | Karar geçmişi, önceki taramalar, teşhis ve ortam karşılaştırması |
| `missions.sqlite3` | `missions`, `settings`, `observations`, `engineering_goals` | Zamanlanmış işler, duraklatma, ölçüm pencereleri, basit hedef |
| `engineering.sqlite3` | `goals`, `events`, `experiments`, `findings`, `model_calls`, `final_tests` | Numaralı hedefler, deneyler, model seçimi, bulgular ve kullanılmış test dönemleri |
| `reports/`, `recordings/` | Raporlar ve ham kayıtlar | Sonuç incelemesi ve yeni deney hazırlığı |
| `service.pid`, `agent.lock`, `pc_link.json` | Servis, tekil çalışma ve geçici PC bağlantısı | Çalışma zamanı yönetimi. Bağlantı dosyasını paylaşmayın. |

Bir deney kesilirse `INTERRUPTED` olarak işaretlenip adımı yeniden çalıştırılabilir. [Gece doğrulamasında](docs/OVERNIGHT_VALIDATION.md) PC bağlantısı kaybolduğunda Pi servisi çalışmayı sürdürmüş, deney sırasında servis zorla kapatıldığında yeniden başlatma sonrası hedef tamamlanmıştır. Yeni bir Git klonu eski Pi veritabanlarını içermez.

### Deneyimle öğrenme hedefi

**Bugün** sistem önceki çözümü bulabilir, yeni adaylarla karşılaştırabilir ve daha sonraki veride yeniden sınayabilir. SQLite geçmişi Qwen ağırlıklarını güncellemez. Sensör sürücüsü yazma, yeni araç kaydetme veya kendi kaynak kodunu değiştirme otomasyonu yoktur.

**Planlanan pilot** aynı IMU'nun bağımsız soğuk, sıcak ve yeniden soğuk oturumlarını A–B–A sırasıyla karşılaştırır. İlk gözlemden sonra yöntem tercihi test verisi görülmeden kaydedilir. Sonuçlar sabit medyan, oturum geçmişi kullanmayan arama ve bağlama göre hatırlayan arama arasında eşit bütçeyle karşılaştırılır. İlk tercih ile arama sonunda bulunan yöntem ayrı ölçülür.

Tekrarlanan başarı yöntemin tercih edilme olasılığını artırmalı, doğrulanmış gerileme azaltmalıdır. Eksik kayıt başarısızlık sayılmamalıdır. Önceki bağlama dönüldüğünde eski yöntemin hatırlanması bağımsız oturumlarda gösterilmelidir. [README](README.md) önerilen kabul ölçütlerini, [ekip yol haritası](ROADMAP.md) sorumlulukları içerir. [Eski deney notları](docs/ROADMAP.md) ayrı bir belgedir.

<a id="test"></a>

## 9. Doğrulama ve sorun giderme

Yerel test komutu `python -m unittest discover` şeklindedir. Testler sensör taklitlerini, kayıt tekrarını ve algoritma kontrollerini içerir. Gerçek donanım deneyi ayrıca yapılır. [Donanım kayıtları](docs/HARDWARE_VALIDATION.md), [gece deneyleri](docs/OVERNIGHT_VALIDATION.md) ve [demo provası](docs/DEMO_REHEARSAL.md) geçmiş gözlemleri belgeler.

| Belirti | İlk kontrol | Beklenen ayrım |
|---|---|---|
| Panel açılmıyor | Başlatıcının yazdığı adresi ve çalışan servise `--connect` bağlantısını kontrol edin | Pi servisi çalışırken yerel tünel kapanmış olabilir |
| Sensör bağlı fakat veri yok | `--discover`, ardından ilgili `--check-*` komutu | Envanter, meşgul cihaz ve gerçek ölçüm ayrılır |
| UWB paketleri var ama konum yok | `goal uwb`, ardından `goal localization` | Geçerli mesafe, anchor sayısı, geometri ve çözücü ayrı denetlenir |
| IMU hedefi bekliyor | `status`, `objectives`, ilgili rapor | Hareket, veri yetersizliği, kullanılmış dönem veya kaynak yükü incelenir |
| Model yanıt vermiyor | Kaynak seviyesini ve PC bağlantısını inceleyin, `--no-llm` ile karşılaştırın | Kural yolu ile model gecikmesini ayırır |
| Önceki rapor yok | Doğru Pi ve veritabanında `objectives` çalıştırın | Örnek hedef kimliği her kurulumda bulunmaz |
| Yeni hedef engellendi | `tools` çıktısını ve rapordaki eksik kanıtı karşılaştırın | Eksik aracı eklemek ile veri toplamak farklı çözümlerdir |

### Yeni bir yetenek nasıl eklenir?

Örneğin encoder için önce hız, tik sayısı veya mesafe gibi ölçülecek büyüklüğü ve referansını tanımlayın. Okuyucuda cihaz kimliği, birim, zaman, meşguliyet ve geçersiz veri durumlarını test edin. Mühendislik aracının hangi kanıtı ürettiğini, önkoşulunu, zaman sınırını, izinlerini ve çıktı kontrolünü kaydedin. Yeni bir kestirim deneyi gerekiyorsa veri tanımını, hedef eşlemesini ve doğrulama ölçütünü ekleyin. Kayıt tekrarı, hatalı giriş ve bağımsız gerçek ölçümle sınayın. Yalnızca bir sözcük kuralı eklemek işlevi tamamlamaz.

## 10. Diğer çalışma modları ve geçmiş prototipler

Aşağıdaki seçenekler `python pi4.py` sonuna eklenir. Ana modlar tek tek seçilir. Yardımcı seçenekler ilgili modla kullanılır.

| Seçenek | Kapsam |
|---|---|
| `--auto`, `--live`, `--assess` | Üç otomatik kontrol ve rapor, isteğe bağlı anlık tarama veya pasif envanterden kontrol önerisi |
| `--check-camera`, `--check-imu`, `--check-uwb` | Tek kare istatistiği, MPU6500 kimliği ve örnekleri, dört saniyelik seri paket ölçümü |
| `--imu-a`, `--imu-poses`, `--imu-motion` | Kayıtlı ivme profili, üç sabit poz, yönlendirmeli göreli hareket |
| `--raptor`, `--recompute` | Arşiv sorgulama veya ham veriden çevrimdışı yeniden hesaplama |
| `--camera-demo`, `--cover-test`, `--live-cover` | Önerilen kare kontrolü, açık–kapalı–açık lens deneyi, yerel 4B kamera demosu |
| `--review-cover`, `--plan-cover` | Kayıtlı parlaklık değerlerini ve takip önerilerini kamera açmadan inceleme |
| `--compare-camera`, `--large-camera` | Yedi kamera vakasını modeller arasında karşılaştırma. İkinci mod `qwen`, `llama` veya `both` alır. |
| `--compare`, `--verify`, `--model` | Türkçe ve İngilizce niyet testi, 18 İngilizce örnek, model seçimi |
| `--fault-bench`, `--label-bench` | Teşhis ve ortam metni karşılaştırmaları. Sentetik tabela tekrarı gerçek mekân doğrulaması sağlamaz. |
| `--cycles`, `--threads`, `--dashboard-port` | Ajan tanılama döngüsü, iki veya üç CPU iş parçacığı, panel portu |
| `--watch`, `--looks`, `--wifi-sudo` | Sürekli çevre gözlemi, sayı sınırı, izinli ek Wi-Fi taraması |
| `--session`, `--ask`, `--local` | Oturum seçimi, soru girdisi ve Pi tarafında yerel yürütme |

**RAPTOR köprüsü.** [pi_raptor.py](rpi/pi_raptor.py) varsayılan olarak `Demo1_r1_20261215_001718` arşivini kullanır. `motion` duruş ile ZUPT/ZARU güncellemelerini, `uwb` fix durumlarını, `fusion` son füzyon çıktısını, `summary` genel özeti döndürür. `unsupported` kapsam dışı istektir. NO_FIX satır sayısı ayrı kesinti olaylarının sayısı değildir. Arşivdeki füzyon konumu canlı MSLP ölçümü olarak kullanılamaz.

<a id="dizin"></a>

Başlatıcıdaki gizli `--env-started` işareti Python ortamına geçişin gerçekleştiğini belirtir. Başlatıcı bunu kendisi ekler.

## 11. Kaynak kod dizini


**Başlatma ve kullanıcı arayüzü**

[pi4.py](pi4.py) · [pi_setup.py](pi_setup.py) · [rpi/pi_activity.py](rpi/pi_activity.py) · [rpi/pi_assistant.py](rpi/pi_assistant.py) · [rpi/pi_dashboard.py](rpi/pi_dashboard.py)

**Cihaz okuma ve canlı durum**

[rpi/pi_auto.py](rpi/pi_auto.py) · [rpi/pi_camera.py](rpi/pi_camera.py) · [rpi/pi_imu.py](rpi/pi_imu.py) · [rpi/pi_inventory.py](rpi/pi_inventory.py) · [rpi/pi_live.py](rpi/pi_live.py) · [rpi/pi_record.py](rpi/pi_record.py) · [rpi/pi_state.py](rpi/pi_state.py) · [rpi/pi_uwb.py](rpi/pi_uwb.py)

**Karar, araç, hafıza ve hedef yönetimi**

[rpi/pi_investigate.py](rpi/pi_investigate.py) · [rpi/pi_investigate_bench.py](rpi/pi_investigate_bench.py) · [rpi/pi_memory.py](rpi/pi_memory.py) · [rpi/pi_physical_agent.py](rpi/pi_physical_agent.py) · [rpi/pi_planner.py](rpi/pi_planner.py) · [rpi/pi_router.py](rpi/pi_router.py) · [rpi/pi_tools.py](rpi/pi_tools.py)

**Çevre, metin ve ağ gözlemi**

[rpi/pi_explore.py](rpi/pi_explore.py) · [rpi/pi_explore_bench.py](rpi/pi_explore_bench.py) · [rpi/pi_ocr.py](rpi/pi_ocr.py) · [rpi/pi_ocr_bench.py](rpi/pi_ocr_bench.py) · [rpi/pi_places.py](rpi/pi_places.py) · [rpi/pi_textguard.py](rpi/pi_textguard.py) · [rpi/pi_wifi.py](rpi/pi_wifi.py)

**Deney ve veri yönetimi**

[engineering/core.py](engineering/core.py) · [engineering/datasets.py](engineering/datasets.py) · [engineering/experiments.py](engineering/experiments.py) · [engineering/registry.py](engineering/registry.py) · [engineering/solutions.py](engineering/solutions.py) · [engineering/store.py](engineering/store.py) · [engineering/tools.py](engineering/tools.py)

**Model, kaynak ve karşılaştırma**

[engineering/providers.py](engineering/providers.py) · [engineering/resources.py](engineering/resources.py) · [engineering_bench.py](engineering_bench.py) · [engineering_calibration.py](engineering_calibration.py) · [local_model.py](local_model.py) · [pc_bench.py](pc_bench.py) · [pc_compute.py](pc_compute.py)

**Arşiv, önceki ajan ve tanılama bileşenleri**

[agent.py](agent.py) · [mslp_core/devices.py](mslp_core/devices.py) · [mslp_core/diagnosis.py](mslp_core/diagnosis.py) · [mslp_core/planner.py](mslp_core/planner.py) · [mslp_core/replay.py](mslp_core/replay.py) · [mslp_core/report.py](mslp_core/report.py) · [mslp_core/session.py](mslp_core/session.py) · [physical_ai.py](physical_ai.py) · [rpi/pi_agent.py](rpi/pi_agent.py) · [rpi/pi_raptor.py](rpi/pi_raptor.py)

**Test modülleri**

[tests/test_agent.py](tests/test_agent.py) · [tests/test_diagnosis.py](tests/test_diagnosis.py) · [tests/test_engineering.py](tests/test_engineering.py) · [tests/test_physical_ai.py](tests/test_physical_ai.py) · [tests/test_pi.py](tests/test_pi.py) · [tests/test_pi4.py](tests/test_pi4.py) · [tests/test_pi_activity.py](tests/test_pi_activity.py) · [tests/test_pi_assistant.py](tests/test_pi_assistant.py) · [tests/test_pi_auto.py](tests/test_pi_auto.py) · [tests/test_pi_camera.py](tests/test_pi_camera.py) · [tests/test_pi_explore.py](tests/test_pi_explore.py) · [tests/test_pi_imu.py](tests/test_pi_imu.py) · [tests/test_pi_investigate.py](tests/test_pi_investigate.py) · [tests/test_pi_live.py](tests/test_pi_live.py) · [tests/test_pi_physical_agent.py](tests/test_pi_physical_agent.py) · [tests/test_pi_raptor.py](tests/test_pi_raptor.py) · [tests/test_pi_record.py](tests/test_pi_record.py) · [tests/test_pi_uwb.py](tests/test_pi_uwb.py)

[Önceki PC prototipleri](docs/PC_REFERENCE.md) ve [mimari denetim](docs/ARCHITECTURE_AUDIT.md) geçmiş kararları açıklar. Paketlerdeki `__init__.py` dosyaları Python paket girişleridir. Model ağırlıkları, özel anahtarlar, ham oturumlar ve yerel veritabanları bu kılavuza dahil edilmemiştir.
