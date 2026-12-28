# Matriks alarmı için uygulama kılavuzu

Durum: 28 Aralık 2026. Bu belge, 28 Aralık'ta iletilen yanıtlara göre aracın nasıl ayarlandığını,
gerçek veriyle çalıştırmak için kurum tarafında yapılacakları ve ölçülen sınırları toplar.
Buradaki bütün sayılar sentetik veridendir. Gerçek alarm ve fiyat verisi bu depoya ve aracı
geliştiren tarafa hiç ulaşmamıştır; analiz kurumun kendi ortamında, ağ bağlantısı olmadan çalışır
ve rapor dahil hiçbir çıktı dışarı gönderilmez.

## 1. Yanıtlar araca nasıl işlendi

| Yanıt | Araçtaki karşılığı |
|---|---|
| Alarm fiyat, işlem/hacim ve emir defterinden türeyen bileşik bir skor; eşik paylaşılmıyor | Alarmın kuralı yeniden üretilmez. Alarm bir "olay" dosyası olarak alınır. Fiyattan türediği için düz ölçüm tek başına yeterli sayılmaz; iki kıyas kuralıyla yarış ayrı planlardır. |
| Kıyas 1: 5 dakikalık bar aralığı, önceki 12 barın ortalamasının 3 katını aşar. Kıyas 2: buna ek olarak hacim, önceki 12 barın ortalamasının 3 katını aşar | `versus: range_rule` ve `versus: range_volume_rule`; eşikler plan alanı `rival` içinde kilitlenir. 1 dakikalık barlardan 5 dakikalık barlar seans açılışına hizalı toplanır. |
| Ana iddia: alarmdan sonra mutlak fiyat hareketi artar. İkincil: hareket etiketlenen yönde sürer | İki ayrı plan: `abs_car_vs_control` (yönsüz) ve `car` (yönlü). Geri dönüş iddiası sınanmaz. |
| Ana ufuk 5 dakika, ikincil 15 ve 30 dakika | `horizons: [5, 15, 30]`, `primary: 5` (1 dakikalık bar). Üç ufuk aynı ailede Holm ile düzeltilir; karar ana ufka bakar. |
| Nötr alarmlar yalnızca yönsüz sınamaya girer | Yön alanı boş bırakılan alarm yönlü planda dışlanır ve sayılır, yönsüz planda kalır. |
| Asgari etki: aynı hissenin aynı saatteki alarmsız anlarına göre en az yüzde 20 | `min_effect_rel: 0.2`. İstatistiksel eşiği geçen ama oranı yüzde 20'nin altında kalan sonuç doğrulama sayılmaz. |
| Yönlü etki işlem maliyetini aşmalı (maliyet verilmedi) | Yönlü plana `min_effect` yazılmadı; araç bir maliyet varsaymaz. Kurum maliyeti (getiri oranı olarak, ör. 0.0005) kilitlemeden önce plana ekler. Eklenmezse plan denetimi bunu bilgi notu olarak gösterir. |
| Aynı hissede 30 dakika içindeki alarmlar tek olay | En uzun ufuk 30 bar olduğundan ilk alarm tutulur, penceresi bitmeden gelenler atılır ve sayılır. |
| Zaman damgası tetikleyen piyasa verisinin zamanı, UTC, saniye altı; gecikme bilinmiyor | Damga hangi saat diliminde olursa olsun okunur. Ölçüm alarmdan sonraki ilk tam bardan başlar: 10:02:17 alarmında 10:03 barı. Bilinen bir gecikme varsa `entry.delay_seconds` ile eklenir. |
| 1 dakikalık bar, damga bar başlangıcı, XU100 aynı çözünürlükte | `bar_minutes: 1`, `benchmark_symbol: "XU100"`. |
| Takvim ve yarım gün kaynağı dosya olarak verilebilir | Takvim dosyasında isteğe bağlı `close` sütunu; yarım günde pencere erken kapanışı aşamaz. |
| Önem derecesi ve yön etiketi var; seansın ilk dakikaları ayrı raporlansın; ayarlar dönem içinde değişmiş olabilir | Raporda betimleyici döküm: seansın ilk 30 dakikası ve kalanı, önem derecesi, yön etiketi, alt dönem. Alt dönem sınırları `report.period_breaks` ile verilir. Bu tablolar karara girmez. |
| Gün içi fiyatların düzeltme durumu bilinmiyor | Araç düzeltme yapmaz. Pencereler tek seansın içinde kaldığı için gece gerçekleşen bölünme ve temettü olay penceresine girmez; kontrol pencereleri de kendi günlerinin içinde ölçülür. |
| Sonuç özeti dahil hiçbir çıktı dış modele gitmemeli; asistan bağlantısı gerekmiyor | MCP bağlantısı kurulmaz; çekirdek kurulum onu içermez. Araç ağ çağrısı yapmaz, rapor tek HTML dosyasıdır. |
| İşletim sistemi ve Python sürümü belli değil; kurulum çevrimdışı olmalı | `tools/cevrimdisi_paket.py` hedef sistem için internetsiz kurulum klasörü üretir (bkz. bölüm 3). |
| Açık kaynak kütüphane ve lisans listesi | `docs/bagimliliklar.md`. |
| Analiz skorları ve teknik sinyaller; skor formülleri Kasım sonu ile Aralık ortası arasında değişti | Bu belge alarmı kapsar. Skorlar için mevcut skor planı (`ic`, `quantile_spread`) kullanılır; değişiklik öncesi ve sonrası ayrı dosya ve ayrı planla çalıştırılır, birleştirilmez. Kesin tarihler gelince planlar yazılır. |

## 2. Dört plan

`examples/matriks/` klasöründedir. Her plan tek bir soruya tek bir karar verir.

| Dosya | Soru | Hedef |
|---|---|---|
| `plan-mutlak.json` | Alarmdan sonra mutlak hareket olağan düzeyin en az yüzde 20 üstünde mi? | `abs_car_vs_control`, `min_effect_rel: 0.2` |
| `plan-yon.json` | Hareket etiketlenen yönde sürüyor mu? | `car` |
| `plan-kiyas1.json` | Alarmdan sonraki artış, Kıyas 1 kuralından sonraki artıştan büyük mü? | `abs_car_vs_control`, `versus: range_rule` |
| `plan-kiyas2.json` | Aynısı, Kıyas 2 (aralık ve hacim) için | `abs_car_vs_control`, `versus: range_volume_rule` |

Kilitlemeden önce kurumun dolduracağı alanlar: `owner`; seans saatleri (`session`); endeksin fiyat
dosyasındaki yazımı; alarm ayarlarının değiştiği tarihler (`report.period_breaks`); yönlü planda
işlem maliyeti (`min_effect`). Planlar veriye bakmadan kilitlenir.

Sonuçlar nasıl birlikte okunur:

- Alarm fiyat hareketinden türediği için `plan-mutlak` büyük olasılıkla istatistiksel eşiği geçer,
  ama karar kapısı "sinyalden önceki pencere" plasebosunda ya da alarm teşhisinde kalır ve karar
  "doğrulandı ama güvenilmez" olur. Bu beklenen ve doğru davranıştır: düz ölçüm, alarmın mı yoksa
  onu tetikleyen hareketin devamının mı ölçüldüğünü ayıramaz. Raporun "Olağan düzeye göre etki"
  tablosu büyüklüğü yine de gösterir.
- Asıl soru iki kıyas planındadır. Alarm, kuralın kendiliğinden yakaladığı artışı geçerse kazanır.
- Yönlü plan fiyat tetiklemesinden etkilenmez: etkisiz dünyada, yön etiketi tetikleyen hareketin
  yönü olsa bile yanlış doğrulama oranı kriterin altındadır (bölüm 4).

## 3. Kurulum ve çalıştırma (kurum tarafı)

İnternete açık bir makinede, hedef sistem için paket hazırlanır:

```
python tools/cevrimdisi_paket.py --out svk-cevrimdisi --platform win_amd64 --python 3.13 --zip
```

(`--platform`: `win_amd64`, `manylinux_2_28_x86_64`, `macosx_14_0_arm64`; seçenekler verilmezse
paketi hazırlayan makine için üretilir.) Klasör kapalı makineye taşınır; içindeki `KURULUM.txt`
adımlarıyla ağ olmadan kurulur. Paket beş açık kaynak kütüphane ile aracın kendisini içerir.

Kurulumdan sonra önce prova (sentetik, gerçek veriye dokunmaz):

```
python examples/matriks/ornek_uret.py --out prova
```

Dört rapor üretir. Beklenen kararlar: `mutlak` → `confirmed_unreliable`, `yon` →
`confirmed_conditional` (`--audit-reps 200` ile yöntem denetimi de çalışır ve karar `confirmed`
olur; yaklaşık 15 dakika sürer), `kiyas1` ve `kiyas2` → `not_confirmed`. Kurgusal alarmın yarısı fiyat
hareketinden türediği ve 5 dakikalık ufukta kıyas kurallarını geçecek kadar güçlü bir etki
gömülmediği için bu sonuçlar doğrudur; prova, kurulumun ve dosya biçiminin çalıştığını gösterir.

Gerçek veriyle, her plan için:

```
svk lint  --plan plan-kiyas1.json
svk lock  --plan plan-kiyas1.json --out kilit/ --approver "onaylayan"
svk audit --lock kilit/matriks-alarm-kiyas1-v1.lock --out denetim-kiyas1.json --final
svk run   --lock kilit/matriks-alarm-kiyas1-v1.lock --signals alarmlar.csv --prices barlar.csv \
          --calendar takvim.csv --audit denetim-kiyas1.json --out rapor-kiyas1.html
```

Dosya biçimleri `docs/girdi-formati.md` içindedir. Alarm dosyasında sütunlar: `timestamp` (UTC,
`Z` ekiyle), `symbol`, `event_type` (hepsi `composite`), `direction` (`1` yukarı, `-1` aşağı, nötr
için boş), isteğe bağlı `severity` ve `event_id`. Fiyat dosyasında endeks `XU100` sembolüyle aynı
dosyada gelir; hacim sütunu Kıyas 2 için gereklidir.

`svk audit` gerçek veriye bakmaz; planın kendisiyle sentetik dünyalarda yöntemi sınar. Denetim
dosyası verilmeden koşulsuz doğrulama çıkmaz.

## 4. Ölçülen sınırlar (sentetik)

Ölçüm düzeni: 1 dakikalık bar, 12 hisse, 60 işlem günü, hisse başına günde yaklaşık 1 alarm,
ufuklar 5/15/30 dakika, ana ufuk 5 dakika. Her satırda bütün karar süreci (asgari örnek, Holm)
baştan çalıştırıldı. Ham sayılar ve betik: `docs/kanit/sim-matriks-2026-12-28.json`.

**Etkisiz dünyada yanlış doğrulama** (alarmın sonrasına hiçbir etki gömülmedi; kriter en fazla yüzde 5):

| Plan | Dünya | Yanlış doğrulama |
|---|---|---|
| Mutlak, asgari etki sınırı olmadan | Rastgele zamanlı alarm | 23/1.000 (yüzde 2,3) |
| Mutlak, asgari etki sınırı olmadan | Aynısı, oynaklık daha değişken | 13/1.000 |
| Mutlak, yüzde 20 sınırıyla (teslim edilen plan) | Rastgele zamanlı alarm | 0/1.000 |
| Mutlak, sınırsız | Alarmın yarısı fiyat hareketinden türüyor | **400/400** |
| Yön | Rastgele zamanlı alarm | 32/1.000 (yüzde 3,2) |
| Yön | Alarm fiyattan türüyor, yön etiketi tetikleyen hareketin yönü | 42/1.000 ve 39/1.000 |
| Kıyas 1 ve Kıyas 2 | Rastgele zamanlı alarm | 0/500 ve 0/500 |
| Kıyas 1 ve Kıyas 2 | Alarm, kıyas kuralının gürültülü hali (fiyat ağırlığı 0,6) | 0/500 ve 0/500 |
| Kıyas 1 ve Kıyas 2 | Alarm tamamen aynı orandan türüyor, aynı sıklıkta | 1/500 ve 0/500 |
| Kıyas 1 ve Kıyas 2 | Aynısı, oynaklık daha değişken | 0/500 ve 0/500 |
| Kıyas 1 ve Kıyas 2 | Alarm başka bir fiyat penceresinden türüyor (tek bar) | 0/500 ve 0/500 |
| Kıyas 1 ve Kıyas 2 (bilgi amaçlı) | Alarm aynı oranın daha seçici hali, beşte bir sıklıkta | **234/500 ve 10/500** |

Okuma:

- Dördüncü satır, düz ölçümün fiyattan türeyen bir alarmda neden tek başına kanıt sayılmadığını
  gösterir: etki gömülmediği halde her denemede eşik geçiliyor. Araç bunu gerçek veride plasebo
  testi ve alarm teşhisiyle yakalar ve kararı "güvenilmez" yapar (provada görülür).
- Son satır yarışın sınırıdır: hiçbir fiyat dışı bilgisi olmayan, yalnızca Kıyas 1'in baktığı
  oranın daha uç değerlerinde çalan bir alarm Kıyas 1'i denemelerin yaklaşık yarısında geçer.
  Hacim koşullu Kıyas 2 bu duruma çok daha dayanıklıdır (500'de 10). Bu dünya yöntem denetiminde
  bilgi amaçlı gösterilir, karara bağlanmaz.

Dört planın kendi `svk audit --final` denetimi de çalıştırıldı (2.000 tekrar, aracın varsayılan
denetim dünyası: 8 hisse, 40 gün): mutlak 34/2.000 (aynı denetimin "fiyat hareketiyle tetiklenen alarm" dünyasında 1.294/2.000; düz ölçümün tek başına yeterli sayılmamasının nedeni budur ve karar bu yüzden "güvenilmez" çıkar), yön 69/2.000 ve 74/2.000, Kıyas 1 yarışı
0/2.000 ve 0/2.000, Kıyas 2 yarışı 0/1.957 ve 0/1.920. Bilgi amaçlı "daha seçici kural" dünyasında
Kıyas 1 495/2.000, Kıyas 2 93/1.960.

**Güç** (ana ufukta doğrulama oranı; etki alarmdan sonraki 30 dakikaya gömüldü):

| Plan | Gömülü etki | Doğrulama |
|---|---|---|
| Mutlak, yüzde 20 sınırıyla | Oynaklık +%20 (tam sınırda) | 222/500 (yüzde 44) |
| Mutlak, yüzde 20 sınırıyla | Oynaklık +%30 | 476/500 (yüzde 95) |
| Mutlak, yüzde 20 sınırıyla | Oynaklık +%50 | 500/500 |
| Yön | Dakikada 0,5 baz puan yönlü getiri | 497/500 |
| Kıyas 1 | Oynaklık +%50 | 4/300 (yüzde 1) |
| Kıyas 1 | Oynaklık +%75 | 76/300 (yüzde 25) |
| Kıyas 1 | Oynaklık +%100 | 244/300 (yüzde 81) |
| Kıyas 1 | Oynaklık +%150 | 299/300 |
| Kıyas 2 | Oynaklık +%100 | 8/300 (yüzde 3) |
| Kıyas 2 | Oynaklık +%150 | 60/300 (yüzde 20) |

Okuma:

- Düz ve yönlü sınamalar bu veri boyutunda güçlüdür.
- Yarış zordur ve bu, sorunun kendisinden gelir: sentetik dünyada Kıyas 1 kuralından sonraki
  5 dakikada mutlak hareket olağan düzeyin yaklaşık 2,4 katı, Kıyas 2'den sonra yaklaşık 3 katıdır
  (prova verisinde ölçüldü; oynaklık kalıcı olduğu için). Alarm yarışı ancak kendi sonrasındaki hareket bundan büyükse
  kazanır. Alarmın beklenen etkisi "olağan düzeyin yüzde 20 üstü" büyüklüğündeyse, gerçek veride
  kıyas kurallarından sonraki hareket de sentetiktekine benzer büyüklükteyse yarışın kazanılması
  beklenmez. Bu durumda sonuç "alarm işe yaramıyor" değil, "alarm bu kurallardan daha büyük bir
  harekete işaret etmiyor" olarak okunmalıdır.
- Yarışa bir düzeltme eklendi (`rival.skip_after_alarm`, açık): bir alarmın penceresi içinde çalan
  kıyas sinyali yarışa alınmaz, çünkü alarmın gerçek etkisi kıyas kuralını da tetikler ve etki
  rakibe yazılır. Düzeltmeden önce oynaklık +%100 iken Kıyas 1 yarışı 500 denemede 2 kez
  kazanılıyordu; düzeltmeyle 300'de 244. Etkisiz dünyalardaki yanlış kazanç değişmedi (yukarıdaki
  tablo düzeltmeyle ölçüldü).

## 5. Bu çalışmanın söyleyemeyeceği

- Yarışı kazanmak, alarmın bu iki kuraldan daha iyi an seçtiğini gösterir. Alarmın fiyat dışı
  (emir defteri, işlem akışı) bilgi taşıdığını tek başına kanıtlamaz: daha seçici bir fiyat kuralı
  da bu kuralları geçebilir (bölüm 4, bilgi amaçlı satırlar).
- Yarışı kaybetmek, alarmın işe yaramadığını göstermez; alarmdan sonraki hareketin bu kurallardan
  sonraki hareketten ayırt edilemediğini gösterir. Rapordaki "rakip kuralın çalmadığı anlardaki
  alarm" satırı, alarmın kuralların görmediği anlarda ne yaptığını betimleyici olarak verir.
- En fazla üç aylık veri küçük etkileri yakalamaya yetmeyebilir; güç tablosu hangi büyüklüğün
  yakalanabildiğini gösterir. Veri boyutu belli olunca `svk sufficiency` kendi boyutlarınızla
  yeniden hesaplar.
- Sentetik dünyadaki oynaklık kalıcılığı gerçek piyasanınkiyle aynı değildir. Kıyas kurallarından
  sonra görülen artışın büyüklüğü gerçek veride farklı olacaktır.
- Alarm ayarları dönem içinde değiştiyse birleşik sonuç iki farklı sistemin ortalamasıdır; alt
  dönem dökümü bunu gösterir ama ayrı ayrı sınamaz.
- İşlem durmaları için kaynak yoktur; durma sırasında bar gelmiyorsa o pencere "eksik bar"
  gerekçesiyle dışlanır, bar geliyor ama fiyat sabitse araç bunu ayırt edemez.
