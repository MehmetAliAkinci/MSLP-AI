# Physical AI | Pi 4 ve RAPTOR

## Demo1 sorgulama

PowerShell'de `python pi4.py --raptor` komutu Pi üzerindeki ~/raptor/fusion_root/fusion/data/sessions/Demo1_r1_20261215_001718/outputs.jsonl dosyasını okur. Yerel Qwen3 1.7B, İngilizce soruyu üç kayıt raporundan birine yönlendirir. Model yalnızca soruyu ve işlem tanımlarını görür. Sayılar kayıttan gelir. Canlı ölçüm veya cihaz komutu yoktur.

| Örnek soru | Doğrudan seçim | Çıktı |
|---|---|---|
| Was the robot stationary at the end? | /motion | Füzyon motorunun son duruş kararı, kabul edilen ZUPT ve ZARU sayaçları |
| How often did UWB lose its fix? | /uwb | Durum başına kayıt sayısı ve son durum. NO_FIX sayısı kesinti olayı sayısını vermez. |
| What was the final fused tag position? | /fusion | Son füzyon tahmini, güncelleme ve sıfırlama sayıları |

Çıkmak için q girin. Ayrı `python pi4.py --recompute` komutu model yüklemeden mevcut RAPTOR motoruyla inputs.jsonl ve arena.yaml üzerinden yeniden hesaplama yapar. Sensörleri açmaz. Profil B, S3_nhc_zupt_zaru ve oturumun manuel başlangıç koşulları kullanılır. Kaydın başındaki hareketsiz bölüm jiroskop referansını sağlar.

Windows'taki RAPTOR kopyasıyla yeniden hesaplanan son etiket konumu (2,4331 m, −0,6812 m), 3.082 ZUPT ve 319 ZARU kabulü kayıtla eşleşti. Son füzyon örneği yeniden hesaplamada 412,901 s, orijinalde 412,8949 s oldu. Bu karşılaştırma mutlak konum doğruluğunu ölçmez.

## Pi 4 sonucu ve sonraki test

Pi 4 büyük model karşılaştırmasında Qwen3 4B sayısal sınıflandırmada 2/3 ve öneri seçiminde 3/4 aldı. Llama 3.2 3B sonuçları 1/3 ve 2/4 oldu. Yedi isteğin ortalaması 25,77 ve 20,48 saniye olduğundan ikisi de 20 saniye hedefini aşmıştır. Gerçek toparlanma örneğinde iki model de referans öneriyi seçemedi.

### Canlı prova

RAPTOR deneyleri kapalıyken Windows PowerShell üzerinden `python pi4.py --live-cover` çalıştırın. SSH bağlantısı gerekir. Pi önceden indirilmiş Qwen3 4B dosyasını doğrular, modeli bir kez yükler ve sentetik bir örnekle hazırlar. OPEN, COVER, UNCOVER aşamalarında lensi hazırlayın ve Enter'a basın. Her aşamada üç kare alınır. Python sayısal sonucu gösterir, Qwen bu sonucun metinsel açıklamasına göre bir öneri seçer. Referans öneri ayrıca gösterilir. Görüntüler kaydedilmez. Otomatik müdahale yoktur. Tekrar için y, bitirmek için Enter kullanın. Pi üzerinde birleşik prova henüz doğrulanmadı.

Öncelik Pi 4 üzerinde çevrimdışı çalışan bir EggClub demosudur. İlk model indirmesi için internet gerekir. Windows yalnızca komutu başlatır ve sonuçları gösterir.

RAPTOR deneyi çalışmıyorken PowerShell üzerinden `python pi4.py --large-camera qwen` komutuyla Qwen3 4B'yi, `python pi4.py --large-camera llama` ile Llama 3.2 3B'yi deneyin. `python pi4.py --large-camera both` ikisini sırayla çalıştırır. Dosyalar ~/physical_ai altında SHA-256 ile doğrulanır. Test canlı kamerayı açmaz. Modeli başlatmadan önce dosya boyutu + 768 MiB kullanılabilir bellek aranır. Çalışma sırasında 0,5 saniyede bir örneklenen kullanılabilir bellek 512 MiB altına inerse model durdurulur. Bu sınırlar deneysel önlemlerdir ve bellek yalıtımı sağlamaz.

Önceki fiziksel Pi 4 karşılaştırmasında Qwen3 1.7B iki bölümde 1/3 ve 1/4, Gemma 3 1B 2/3 ve 1/4, Llama 3.2 1B 1/3 ve 1/4 aldı. Aynı yedi örnek üzerinde öneri uyumunu, toplam çıkarım süresini ve tepe belleğini karşılaştırın. İlk istek dahil tekil süreler request_seconds dizisindedir. Bu adım model seçimi için ön denemedir.

Qwen3 1.7B ile yapılan ilk öneri testinde Python 4/4, model 2/4 aldı. Model üç kez ek referans ölçümü istedi. Bu istek bazı durumlarda makul olabilir. Puan yalnızca belirlenmiş ilk kontrolle uyumu ölçer.

`python pi4.py --compare-camera` Qwen3 1.7B, Gemma 3 1B IT ve Llama 3.2 1B Instruct modellerini sırayla çalıştırır. İki yeni GGUF dosyasını ilk kullanımda indirip SHA-256 ile doğrular. Ortak tek kullanıcı mesajı biçimi için Qwen yeniden ölçülür. Yedi isteğin toplam süresi model yüklemesini içermez. Sonuçlar çalışma klasöründeki camera-comparison.jsonl dosyasına yazılır. Kamera açılmaz. İki test aynı gerçek ölçümü kullandığından yedi bağımsız saha deneyi sayılmaz.

Qwen3 1.7B ham sayılarla üç dizinin tümüne recovered dedi ve yalnızca birini doğru sınıflandırdı. Önceki testi karşılaştırma için koruduk.

`python pi4.py --plan-cover` bir gerçek kayıt ve üç sentetik örnek üzerinde çalışır. Python parlaklık ve kontrastın başlangıca göre birlikte en az %50 düşmesini ve başlangıca yakınlığı (her ölçü için 3 birim veya %25 değerlerinden büyük olanı) değerlendirir. Eşikler deneyseldir. Model yalnızca sözel bulguyu alır ve dört öneriden birini seçer. rule_correct Python sınıflandırmasını, model_matches önerilerin önceden tanımlı tercihlerle uyumunu gösterir. Test kamerayı açmaz veya önerileri uygulamaz.

OV5647 ile dokuz karelik kapatma deneyinde açık, kapalı ve yeniden açık koşullarındaki parlaklık medyanları 127,94 / 12,05 / 128,23 ve kontrast medyanları 57,62 / 3,10 / 55,21 oldu. Python geri dönüşlü kontrast düşüşünü doğruladı.

`python pi4.py --review-cover` bu üç ölçüm çiftini ve iki sentetik kontrol dizisini Qwen3 1.7B ile sınıflandırır. Kamera açılmaz. Modele koşul etiketleri ve Python sonucu verilmez. Bu küçük deney ölçüm örüntüsünü tanımayı sınar. Fiziksel nedeni belirlemez.

İlk pasif keşifte OV5647 sürücüsü, v4l-subdev0 ve unicam-image video0 görüldü. USB seri portu ve kayıtlı IMU sürücüsü görülmedi. Pi 4 üzerinde ayrı tek kare testi 640×480 YUV420 görüntü aldı. Boyut 460.800 bayt, parlaklık ortalaması 59,03 ve standart sapması 28,97 idi.

`python pi4.py --camera-demo` iki Pi denemesinde de kare aldı. Qwen iki kez frame_ok seçti. Modelin gördüğü özet Python'ın low_contrast kararını da içerir. Bu sonuç bağımsız görüntü yorumlama başarısını ölçmez.

`python pi4.py --cover-test` modeli çağırmadan açık, kapalı ve yeniden açık koşullarda üçer kare ölçer. Her aşamayı Enter ile başlatın ve sonraki isteme kadar koşulu koruyun. Deneysel ölçütler ilk kontrastın en az 10 olması, iki açık ölçümün parlaklık ve kontrast farklarının her biri için 3 birim veya %25 toleranstan büyük olanın aşılmaması ve kapalı kontrastın iki açık değerin küçüğünün en çok yarısı olmasıdır. Test kapatmanın fiziksel nedenini belirlemez.

PowerShell üzerinden `python pi4.py --assess` komutu envanteri yeniler. Qwen3 1.7B, Python tarafından sınırlandırılan seçeneklerden bir sonraki kontrolü önerir. Python kamera kanıtı varsa kamera kontrolüne öncelik verilmesini ister. Tek seçenek kalırsa Python doğrudan bağlantı kontrolünü önerir. Öneri otomatik uygulanmaz.

Qwen3 1.7B İngilizce doğrulama setinde tek başına 13/18, Python kontrolüyle 18/18 doğru seçim yaptı. Model 12 analiz sorusunu doğru yönlendirdi. Altı kapsam dışı komuttan birini kendisi reddetti. Diğer beşini metin filtresi düzeltti. Bu sonuç daha önce incelenmiş sorulara aittir. Fiziksel eylem yetkisi için yeterli güvence sağlamaz.

PowerShell'de `python pi4.py --discover` çalıştırın. Kod SSH üzerinden bellekte çalışır. Modeli başlatmaz, seri port açmaz, I2C taraması yapmaz ve kamera görüntüsü almaz. Linux kayıtlarında IMU görünmeyebilir. Seri port adı UWB verisini, video arayüzü de çalışan bir kamerayı doğrulamaz.

## Model karşılaştırması

Ana hedef forge-pi üzerinde mevcut Ubuntu kurulumunu korumak. Aşağıdaki komut Windows PowerShell'de mali klasöründen, RAPTOR deneyleri durmuşken çalıştırılır.

```powershell
python pi4.py
```

Yalnızca küçük model için python pi4.py --model 0.6 kullanılabilir. Kart ve kullanıcı doğrulandıktan sonra yedi Python dosyası ~/physical_ai/run.XXXXXXXX altına aktarılır. Bu dizinde ayrı bir Python ortamı oluşturulur. GitHub üzerinden hazır ARM64 llama-server ve Hugging Face üzerinden GGUF modelleri indirilir. Dosya özetleri doğrulanır. Derleyici, sudo, sistem paketi ve kalıcı servis kullanılmaz.

İki model sırayla aynı 12 soruyu yanıtlar. Her modelin çıktısı kendi test dosyasına yazılır. Model açılış süresi, yanıt süresi, sıcaklık, bellek ve doğru seçim sayısı karşılaştırılır. İlk eleme ölçütü 10/12 ve kapsam dışı soruların üçünde de doğru seçimdir. Bu aşamada sensörler açılmaz. Pi üzerinde kurulum ve ARM64 uyumluluğu henüz doğrulanmadı.

## Alternatif Pi 3 kurulumu
## 1. Kurulum ve ilk ölçüm

Windows PowerShell'de proje klasöründen Ethernet bağlantısı için aşağıdaki komutu çalıştırın. Kampüs bağlantısı kullanılıyorsa jarvis-ethernet yerine jarvis seçin. Önceden doğrulanmış SSH anahtarı ve parolasız oturum gerekir.

```powershell
python pi_setup.py --host jarvis-ethernet
```

- Betik önce kartın Pi 3 Model B ailesinden olduğunu, 64 bit Linux ve Python kullandığını kontrol eder. Farklı cihazda kurulumu durdurur.
- Pi'de internet, Python 3.9+, git, cmake, make, C++ derleyicisi ve ilk kurulum için en az 2 GiB boş alan öngörülür. Betik sistem paketlerini değiştirmez.
- Altı Python dosyası ~/mali-pi/run.XXXXXXXX altında yeni bir dizine aktarılır. Gerçek dizin adı ekrana yazılır. RAPTOR kayıtları ve PC modeli aktarılmaz.
- Pi, yaklaşık 397 MB Qwen3-0.6B-Q4_K_M.gguf dosyasını indirir ve SHA-256 değerini doğrular. llama.cpp v1.2.0 tek derleme işiyle hazırlanır. İlk derleme uzun sürebilir veya bellek yetersiz kalabilir. Model ve derleme ~/mali-pi/runtime altında tekrar kullanılır.
- llama-server yalnızca 127.0.0.1:11502 üzerinde, 512 token bağlam ve 3 işlemci iş parçacığıyla açılır. Deneme bitince kapatılır. Başlatma hatalarında çalışma dizinindeki server.log incelenir.

## 2. Türkçe komut testi

Kurulum sonunda 12 soruluk test otomatik başlar. Qwen yalnızca kısa bir işlem adı seçer. Python hesapları yapar. Dört kategori son konum, UWB kesintisi, IMU hızı ve desteklenmeyen sorudur. Her kategoriye üç soru ayrılmıştır.

Önerilen ilk eşik 12 sorudan en az 10 doğru yanıt ve kapsam dışı üç sorunun tamamının reddidir. Bu küçük test genel Türkçe başarısını kanıtlamaz. Her yanıtın süresini, sunucunun birikimli CPU süresini, anlık ve tepe RAM kullanımını, kullanılabilir belleği, boş takas alanını ve sıcaklığı inceleyin. Sürekli takas veya aşırı gecikme varsa canlı sensörlere geçmeden önce ayarları yeniden deneyin.

## 3. Kayıttan soru cevaplama

Pi'de çalışma dizinine geçin. inputs.jsonl ve outputs.jsonl içeren bir oturum Pi'de mevcutsa aşağıdaki örnek yolu gerçek dizinle değiştirin.

```bash
python3 pi_setup.py --local --session ~/ornek_oturum
```

İlk soruyu “Konum neden kayboldu?” olarak girin. Ardından “IMU kaç Hz?” diye sorun. Aynı model açık kalır. Boş satırla çıkılır. Model yalnızca soruyu görür. Analizler kayıtlar üzerinde çalışır ve cevapları Python oluşturur. IMU hızı ilk ve son geçerli örnek arasındaki ortalamadır.

## 4. Canlı deneye geçiş

1. Model açıkken seri porttan UWB paketlerini oku. Port kapanınca canlı konumu temizle.
2. Dört anchor ile başla. Birini ve sonra ikincisini kapat. Gerçek zamanlarla eksik ölçümleri karşılaştır.
3. IMU akışını ekle. Model çalışırken örnekleme hızını ve kayıp paketleri tekrar ölç.
4. Model yeterince güvenilir çalışırsa ölçümlerle desteklenen sonraki deney önerisini ekle. Kamera ve Wi-Fi daha sonraki aşamalardır.

## Doğrulama durumu

Windows üzerinde manuel kayıt analizi ve otomatik testler çalıştı. SSH bağlantısı kurulamadığı için Pi kurulumu, gerçek 0.6B çıkarımı ve performans ölçümü bekliyor. 4B Ollama testi bu aşamaların doğrulaması sayılmaz.

## Bugün çalışan komutlar

PowerShell'i proje klasöründe açın. Bu iki rapor modeli çağırmadan ve kaynak dosyalarını değiştirmeden çalışır.

```powershell
python -m unittest -q
$root = '..\FORGE-ee493\MehmetAliAkinci\fusion\data\sessions'
python physical_ai.py --report --session "$root\Demo1_r1_20261215_001718"
python physical_ai.py --report --session "$root\denemesel2_r1_20261215_131537"
```

