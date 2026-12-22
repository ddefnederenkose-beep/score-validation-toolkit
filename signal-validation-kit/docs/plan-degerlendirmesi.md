# Uygulama planının değerlendirmesi

Değerlendirilen belge: "Sinyal doğrulama kiti ve MCP", uygulama planı v1.0, 21 Aralık 2026.
Karşılaştırılan belge: Matriks'in 16 Aralık 2026 tarihli staj projesi tanımı.

Aşağıdaki sayılar bu depodaki kodla, sentetik veride ölçülmüştür. Kanıt dosyaları `docs/kanit/`
klasöründedir.

## Planın sağlam tarafları

- Matriks'in yedi analizini ve altı kabul koşulunu çekirdek sayıyor, MCP'yi eklenti olarak
  ayırıyor. Tanımla çelişmiyor: tanım "komut satırı ya da kütüphane yeterli" diyor, yasaklamıyor.
- Tek hesap, iki ince arayüz. Uygulandı; komut satırı ve MCP aynı işlevi çağırıyor ve testte aynı
  sayıları veriyor.
- Zaman kuralları (giriş sinyalden kesinlikle sonra, seans taşması yok, bekleyen ile eksik ayrı)
  açık ve sınanabilir yazılmış.
- "Bir özet tek başına kilidin veriden önce oluşturulduğunu kanıtlamaz" uyarısı doğru.

## Bulunan eksikler

### 1. Ana örnek soru, fiyattan türeyen alarmda alarmı ölçmüyor (en önemli bulgu)

Plan şunu soruyor: alarmdan sonraki 30 dakikada oynaklık, alarm olmayan benzer günlere göre arttı
mı? Anomali alarmı büyük olasılıkla fiyat ya da hacimdeki olağan dışı bir hareketle çalıyor.
Oynaklık kalıcı olduğu için böyle bir hareketten sonra oynaklık zaten yüksek kalır. Aynı saatteki
sıradan günler bu hareketi yaşamadığı için karşılaştırma alarmın bilgisini değil, oynaklığın
kalıcılığını ölçer.

Ölçüm: alarmın yalnızca "bu barın aralığı son altı barın ortalamasının 3,5 katını aştı" kuralıyla
çaldığı, alarmdan sonra hiçbir ek etki gömülmeyen sentetik dünyada yöntem **300 tekrarın 300'ünde**
hipotezi doğruladı (yanlış pozitif oranı %100, %95 aralık %98,8–%100). Kontrolü olay öncesi
oynaklığa göre eşleştirmek sonucu değiştirmedi (300/300). Olay öncesi oynaklık ve tetik barına
göre, yakın saatleri de kapsayan geniş aday havuzuyla eşleştirmek de çözmedi (100 tekrarda %91 ve
%96). Nedeni yapısal: alarm fiyatın bir işleviyse, aynı büyüklükte hareket yaşayıp alarm çalmamış
pencere neredeyse yoktur.

Öneri: Matriks'e alarmın kuralının fiyat hareketinden türeyip türemediği sorulmalı. Türüyorsa
hipotez "alarm, aynı veriden kurulabilecek basit bir tetikten daha iyi mi" biçimine çevrilmeli.

İlk adım atıldı: `control.match: "naive_trigger"` seçeneği kontrol olarak, aynı hissede geçmiş
günlerde alarm çalmamış ama benzer büyüklükte hareket yaşanmış barları kullanır (hareketin ölçüsü:
barın aralığı bölü önceki altı barın ortalama aralığı, ±%25 içinde). Ölçüm (80 gün, 12 hisse):

- Etkisiz, tetiklenen alarm dünyasında yanlış pozitif %100'den **%31,2'ye** indi (312/1.000;
  aralık %28,3–%34,2). Hâlâ eşiğin çok üstünde; sorun çözülmedi, küçüldü.
- Rastgele zamanlı alarmda oran %5,8 (58/1.000; aralık %4,4–%7,4).
- Tetiklenen alarma gerçek etki gömüldüğünde güç: %10 artışta %76, %20 artışta %98 (200 tekrar).
- Kontrolü ayrıca olay öncesi oynaklığa göre eşleştirmek sonucu kötüleştirdi (125/300 = %41,7) ve
  benimsenmedi.

Kalan farkın nedeni ölçüldü: alarm eşiğin üstündeki barları seçtiği için, aynı büyüklükte hareket
yaşanmış alarmsız bar neredeyse yoktur. Kontroller hep biraz daha küçük hareketlerden gelir ve
beklenen artışı eksik tahmin eder. Bu bir örtüşme sorunudur; eşleştirmeyle giderilemez.

**İkinci deneme, benimsenmedi: regresyonla düzeltme.** Beklenen artış, alarmsız barlarda hareket
büyüklüğü, önceki oynaklık ve günün saati üzerine regresyonla kurulup eşiğin ötesine uzatıldı. Beş
ayrı biçim denendi (`docs/kanit/sim-regresyon-denemeleri.json`). En iyisi ana dünyada 20/1.000 =
%2 verdi, ama oynaklığın daha oynak olduğu dünyada 133/300 = %44, rastgele alarmda 0/1.000 (aşırı
temkinli) çıktı. Diğer biçimler rastgele alarmda %8 ile %92 arasında yanlış ret verdi. Sonuç
seçilen fonksiyon biçimine ve piyasa koşuluna bağlı; tek bir dünyada iyi görünen biçim o dünyaya
uydurulmuş olur. Kod tabanına alınmadı.

**Üçüncü adım, eklendi: basit kurala karşı yarış** (hipotezde `versus: "naive_trigger"`). Soru
değişir: "alarmdan sonra oynaklık artıyor mu" yerine "alarmın ardından görülen artış, aynı sıklıkta
çalan basit bir fiyat aralığı kuralının ardından görülenden büyük mü". Rakip kuralın eşiği, aynı
veride gerçek alarmlarla aynı sayıda alarm üretecek şekilde yalnızca fiyat aralıklarından seçilir.
İki küme aynı kontrol pencereleriyle ölçülür, fark gün kümeli bootstrap ile sınanır. Alarm ile
rakip neredeyse aynı barlarda çalıyorsa (ayrışan olay sayısı `control.rival_min_distinct`,
varsayılan 20, altındaysa) fark sınanmaz, p = 1 yazılır ve rapor bunu söyler.
Ölçüm (80 gün, 12 hisse, `docs/kanit/sim-yaris.json`):

- Alarm rakip kuralın kendisiyken (tetiklenen alarm dünyası) yanlış doğrulama **0/1.000**
  (üst sınır %0,4). 40 günde 0/1.000, çarpan 2,5 ile 0/300, oynak oynaklıkta 1/300.
- Bilgisiz rastgele alarm yarışı kazanamaz: 0/1.000.
- Güç: rastgele zamanlı alarmın ardına gömülen oynaklık artışı %30 iken %0, %60 iken %36,5,
  %100 iken %100 (200 tekrar). Yani basit kural kendiliğinden yaklaşık %60'lık bir artış
  "yakalıyor"; alarmın değerli sayılması için bunu geçmesi gerekir.
- **Sınır, ölçüldü:** rakip kural alarmın gerçek kuralından farklı kurulursa (alarm 6 barlık
  ortalamaya, rakip 3 ya da 12 barlık ortalamaya bakıyorsa) bilgisiz alarm yarışı %94 ve %43
  oranında "kazanıyor" (282/300 ve 128/300). Yarışı kazanmak, alarmın *o* basit kuraldan iyi
  olduğunu gösterir; fiyatın ötesinde bilgi taşıdığını göstermez.

Bu yüzden Matriks'e sorulacak soru aynı kalıyor ve daha da önem kazanıyor: alarm fiyat
hareketinden türüyorsa, ona en yakın basit kural nedir? Rakip o kurala göre kurulmalı. Rapor bu
sınırı "Yöntem sınırları" bölümünde yazıyor.

### 2. Yanlış pozitif kabul kuralı, doğru çalışan bir yöntemi yarı yarıya reddeder

Plan "pay kilitli alfayı aşarsa kabul başarısız" diyor ve 2.000 tekrarda 101 reddi başarısız
sayıyor. Gerçek oranı tam %5 olan bir yöntem bu kuralla yaklaşık her iki denemeden birinde kalır.
Ölçüm: rastgele zamanlı alarm dünyasında 2.000 tekrarda 102 yanlış ret (%5,1; aralık %4,2–%6,2).
Plan kuralına göre kaldı, istatistiksel olarak %5'ten ayırt edilemiyor.

Öneri: "aralığın alt sınırı alfayı aşarsa kaldı; aralık alfayı içeriyorsa belirsiz; üst sınır
alfanın altındaysa geçti". Kod plan kuralını değiştirmedi; her iki bilgiyi birlikte raporluyor.

### 3. Skor tarafında Newey-West testi aşırı reddediyordu

Bilgisiz, kalıcı bir skorla (30 hisse, 60 gün; 1 ve 5 günlük IC ile 1 günlük dilim farkı, Holm)
2.000 tekrarda 123 yanlış ret: %6,15, aralık %5,1–%7,3. Aralık %5'i içermiyor, yani bu gerçek bir
aşırı reddetmedir. Aynı sorun skor çalışmasında 8 Aralık'ta örtüşen ufuklarda görülmüş ve orada
permütasyon testine geçilmişti. Plan yalnızca Newey-West öneriyor.

**Düzeltildi.** Skor hipotezlerinde varsayılan çıkarım artık hisse permütasyonudur: bir hissenin
bütün skor geçmişi başka bir hisseye verilir, böylece skorun kalıcılığı ve örtüşen ufukların
bağımlılığı korunur. Aynı dünyada 2.000 tekrarda 59 yanlış ret: %2,95, aralık %2,3–%3,8. Güç
kaybı küçük: IC 0,10 için 60 günde %96 (öncesi %96,5), 30 günde %73 (öncesi %75,5). Newey-West
p değeri raporda ikincil olarak durur ve `score_method: "newey_west"` ile seçilebilir.

Permütasyon p değeri, aynı karıştırmalarla scipy ve düz döngülerle ayrıca hesaplanıp eşitlendi.
Bu karşılaştırma bir hata yakaladı: ilk sürüm skoru olmayan referans endeksi de karıştırıyordu.

### 4. Asgari gün koşulu ile kontrol penceresi birbirini yiyor

Kontrol için en az 5 geçmiş gün gerektiğinden ilk günlerin olayları dışlanır. Plandaki "asgari 20
gün" ile 20 günlük veride hiçbir hipotez sınanmaz (güç %0 ölçüldü). 30 günde %20'lik oynaklık
artışı için güç %82, 60 günde %99; %10'luk artış için 60 günde %61. Planın "%80 hedef" örneği için
gereken gün sayısı, veri toplamadan önce etki büyüklüğü varsayımına bağlanmalı.

### 5. Seans açılışı ve kapanışı çevresindeki alarmlar sessizce kaybolur

Olay öncesi pencere eşit süreli olmak zorunda ve seans taşması yasak. 30 dakikalık hedefte ilk 30
dakikada çalan alarmların öncesi, son 30 dakikada çalanların sonrası yoktur. Rastgele zamanlı
sentetik örnekte 163 alarmın 13'ü ön pencere, 13'ü seans sonu nedeniyle dışlandı. Gerçek alarmlar
açılışta yoğunlaşıyorsa kayıp çok daha büyük olur. Kod bunları gerekçesiyle sayıyor; plan bu kaybı
öngörmüyor.

### 6. Yönsüz alarm için ölçü tanımlanmamış

Plan "yönsüz alarmı salt yükselişle değerlendirme" diyor ama ne ile değerlendirileceğini
söylemiyor. Mutlak CAR sıfır hipotezi altında da pozitiftir, bu yüzden tek başına test edilemez.
Kod mutlak CAR'ı kontrol pencerelerinin mutlak CAR'ı ile karşılaştıran bir hedef ekledi
(`abs_car_vs_control`). Bu hedef de 1. maddedeki sınırı taşır.

### 7. "Sinyal girişten sonraysa sızıntı" kuralı, varsayılan giriş kuralında hiç tetiklenmez

Giriş sinyalden türetildiğinde (ilk tam bar) bir sinyal kendi girişinden sonra gelemez. Matriks'in
"geç sinyali yakala" koşulu yalnızca girişin sinyalden bağımsız sabitlendiği durumda anlamlıdır
(günlük veride gün kapanışı). Kod iki kuralı ayırdı: `next_full_bar` kuralında geç erişim girişi
kaydırır ve sayılır; `same_close` kuralında kapanıştan sonra gelen kayıt sızıntı olarak dışlanır.
Matriks'in hangi durumu kastettiği sorulmalı.

### 8. Quantex tekrarı için iki engel

- Mevcut çalışma girişte gün kapanışını kullanıyor; planın yeni kuralı bunu yasaklıyor. Tekrar
  üretim için `same_close` seçeneği gerekti ve eklendi.
- 10⁻¹⁰ tolerans IC ortalaması için tutuyor. t değeri ilk denemede tutmadı: mevcut kod n/(n−1)
  küçük örnek düzeltmesi uyguluyor. Fark bulundu ve aynı düzeltme seçenek olarak eklendi;
  tolerans büyütülmedi.
- Gerçek veriyle tekrar yapılmadı: veri yetkili ortamda ve sonuçlar açılma tarihine kadar kapalı.

### 9. Takvim

Plan "beş yoğun iş günü" diyor; staj 31 Aralık'ta bitiyor. Format onayı, gerçek veri denemesi ve
kurum devri Matriks'in takvimine bağlı ve planın kendi ifadesiyle ayrıca izleniyor. Bu üç adım
olmadan altı kabul koşulundan ikisi (Quantex tekrarı, kurum devri) kapanamaz.

### 10. Küçük eksikler

- Kontrol penceresi sayısı, yeniden örnekleme sayısı ve tohumlar planda "kilitle" denmiş ama hangi
  alanların varsayılanı olduğu yazılmamış. Kodda her birinin varsayılanı var ve kilide giriyor.
- "Blok uzunluğunu sentetik pilotta belirle": sentetik verinin bağımlılığı gerçek verininkini
  göstermez. Blok uzunluğu gerçek sinyalin kümelenmesine göre seçilmeli.
- Çalışma klasörü, veri kümesi kaydı ve MCP ayarını kimin yazacağı (yetkili kişi) tanımlı, ama
  çalıştırma kayıtlarının ne kadar saklanacağı yazılmamış.
- Tavan ve taban kilitli barlarda Parkinson oynaklığı sıfırdır; BIST'te bu sık görülür ve oynaklık
  farkını aşağı çeker. Planda yok, raporun sınırlar bölümüne eklendi.
- Depo lisanssız. Matriks'in çalıştırabilmesi için lisans ya da yazılı izin gerekir.
