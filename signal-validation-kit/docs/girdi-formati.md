# Girdi formatı (v0.1 taslak)

Bu belge Matriks'in format değerlendirmesi için hazırlanmış bir **taslaktır**. Kurum onayı gelene
kadar şema sürümü `0.1-taslak` olarak kalır. Aşağıdaki bütün örnek veriler kurgusaldır.

Araç yalnızca üç dosya alır: sinyal (CSV), fiyat (CSV) ve plan (JSON). Dosyalar UTF-8 olmalıdır.
Bir çalıştırma tek sinyal türü alır: ya sürekli skor ya da olay.

## 1. Fiyat dosyası

| Alan | Tür | Zorunlu | Birim ve kural | Hatalı örnek |
|---|---|---|---|---|
| `timestamp` | ISO 8601 metin | evet | Barın **başlangıcı**. Gün içi barda saat dilimi eki olmalı (`+03:00`, UTC için `Z` ya da `+00:00`). Günlük barda yalnızca tarih (`2026-12-16`). | `16.12.2026 10:05` |
| `symbol` | metin | evet | Sinyal dosyasındaki sembolle aynı yazım. Referans endeks de aynı dosyada, planda adı verilen sembolle gelir. | `aaa ` (boşluk, farklı harf) |
| `open`, `high`, `low`, `close` | ondalık sayı | evet | Fiyat birimi. Sıfırdan büyük. `high` en yüksek, `low` en düşük olmalı. Ondalık ayırıcı nokta. | `100,5` · `high < close` |
| `volume` | sayı | evet | Yalnızca hacim koşullu kıyas kuralında (`versus: range_volume_rule`) kullanılır. Okunamayan ya da negatif değer barın fiyatını geçersiz kılmaz; o barın hacmi "yok" sayılır ve sayısı raporlanır. Dosyada hiç pozitif hacim yoksa hacim koşullu yarış çalışmaz (`RIVAL_NEEDS_VOLUME`). | |

```
timestamp,symbol,open,high,low,close,volume
2026-12-16T10:05:00+03:00,AAA,100,102,99,101,25000
2026-12-16T10:05:00+03:00,INDEX,200,203,199,201,90000
```

Kurallar:

- Gün içi barlar seans açılışından başlayan sabit ızgaraya oturmalıdır (5 dakikalık barda 10:00,
  10:05, ...). Izgara dışındaki satırlar sayılır ve kullanılmaz.
- Aynı `timestamp` ve `symbol` iki kez gelirse ilki tutulur, yinelenen sayılır.
- Eksik bar doldurulmaz. Penceresinde eksik bar olan olay "eksik bar" gerekçesiyle dışlanır.
- Damgalar herhangi bir saat diliminde verilebilir; ek (`Z`, `+00:00`, `+03:00`) zorunludur. Araç
  hepsini planın saat dilimine çevirir. UTC damgalı ve saniye altı kesirli dosya, yerel saatli
  dosyayla birebir aynı sonucu verir (testle sabit).
- Fiyatların düzeltme politikası (bölünme, temettü) dosyayı hazırlayanın sorumluluğundadır;
  pencere içinde düzeltilmemiş bir bölünme sahte getiri üretir.

## 2. Sinyal dosyası

### 2a. Sürekli skor

| Alan | Tür | Zorunlu | Kural |
|---|---|---|---|
| `timestamp` | ISO 8601 metin | evet | Skorun **üretildiği an**. Saat dilimi eki olmalı. |
| `symbol` | metin | evet | |
| `value` | ondalık sayı | evet | Yüksek değerin anlamı planda `higher_is` ile verilir (`good` ya da `bad`). |
| `signal_id` | metin | hayır | Aynı dosyada birden çok skor varsa ayırır (ör. `technical`). |
| `available_at` | ISO 8601 metin | hayır | Skor üretildikten sonra geç erişilebiliyorsa erişim anı. Doluysa giriş için bu an kullanılır. |

```
timestamp,symbol,value,signal_id
2026-12-16T10:02:00+03:00,AAA,72.5,technical
```

### 2b. Olay (alarm)

| Alan | Tür | Zorunlu | Kural |
|---|---|---|---|
| `timestamp` | ISO 8601 metin | evet | Alarmın oluştuğu an. |
| `symbol` | metin | evet | |
| `event_type` | metin | evet | Her tür ayrı değerlendirilir (ör. `anomaly`). |
| `direction` | `1`, `-1` ya da boş | hayır | Yönlü hedefte (`car`) zorunlu. Boşsa olay yönlü hedefte dışlanır. |
| `severity` | metin | hayır | Önem derecesi (ör. `düşük`, `orta`, `yüksek`, `kritik`). Teste girmez; raporda yalnızca betimleyici dökümde kullanılır. |
| `event_id` | metin | hayır | Kurum içi iz sürme için. Rapora yazılmaz. |
| `available_at` | ISO 8601 metin | hayır | Skorla aynı. |

```
timestamp,symbol,event_type,direction,event_id
2026-12-16T10:02:00+03:00,AAA,anomaly,,evt01
```

## 3. Zaman kuralları

| Durum | Kural |
|---|---|
| 10:02 alarmı, 5 dakikalık bar | 10:00–10:05 barı alarmı içerir, kullanılmaz. Giriş 10:05 barıdır. 30 dakikalık hedefin son barı 10:35'te biter. |
| Eşit damga | Sinyal tam 10:05:00'da ise 10:05 barı giriş sayılmaz; giriş 10:10 barıdır. Giriş her zaman sinyalden kesinlikle sonradır. |
| Geç erişim | `available_at` doluysa ve `timestamp`'ten sonraysa giriş ona göre kayar ve sayılır. |
| Henüz oluşmamış pencere | "Bekliyor" olarak sayılır. Veri eksiği ile karıştırılmaz. |
| Seans sınırı | Gün içi pencere sonraki seansa taşmaz. Kapanışa sığmayan pencere dışlanır ve sayılır. Yarım günde kapanış, takvim dosyasındaki saattir. |
| Yinelenen alarm | Aynı hisse ve türde, önceki alarmın en uzun ufku bitmeden gelen alarm atılır ve sayılır. En uzun ufuk 30 dakikaysa 30 dakika içindeki alarmlar tek olaydır. |
| Seans dışı sinyal | Gün içi veride kapanıştan sonra gelen sinyal dışlanır. Açılıştan önce gelen sinyalin girişi ilk bardır; olay öncesi penceresi yoktur. |
| Günlük veri, `same_close` | Giriş sinyal gününün kapanışıdır. Kapanıştan sonra kullanılabilir olan kayıt **sızıntı** sayılır, dışlanır ve raporda gösterilir. |

## 4. Plan dosyası (hipotezler)

Plan veriyi görmeden yazılır ve `svk lock` ile kilitlenir. Bilinmeyen alan hata sayılır.

Kilit neyi sabitler: kilit dosyası planı yazıldığı gibi (`plan`, özeti `plan_sha256`) ve
varsayılanları doldurulmuş haliyle (`effective_plan`, özeti `effective_sha256`) taşır; ayrıca
oluşturulduğu yöntem sürümünü (`method_version`) yazar. İkisi de kayıt defterine işlenir. Hesap
her zaman `effective_plan` ile yapılır. Yazılım güncellenip varsayılanlar değişse de kilitli bir
planın parametreleri ve yöntemi değişmez.

- Kilitten sonra yazılıma eklenen bir plan alanı, o kilitte "alan yokkenki davranış" değeriyle
  dolar (`contracts.LEGACY_DEFAULTS`), güncel varsayılanla değil.
- 23 Aralık'tan önce oluşturulmuş kilitlerde bu alanlar yoktur (kilit biçimi 1). Bu kilitler
  değiştirilmez. Hangi yazılım sürümüyle kullanıldıkları kilitten anlaşılamaz ve o dönemde iki
  varsayılan değişmiştir: olay çıkarımı (`event_method`: önce `bootstrap_t`, 7e565b2 sürümünde
  `control_attribution`) ve skor çıkarımı (`score_method`: ilk sürümde `newey_west`, sonra
  `symbol_permutation`). Plan ilgili alanı açıkça yazmıyorsa ve sonuç ondan etkileniyorsa
  yazılım varsayım yapmaz: analiz ve denetim çalışmaz (çıkış kodu 2, `LOCK_METHOD_AMBIGUOUS`),
  kırmızı uyarılı rapor iki seçeneği gösterir. İki yol vardır:
  - Kilidin o dönemde hangi yöntemle kullanıldığını bilen kişi bir kez beyan eder:
    `svk declare-method --lock <kilit> --event-method control_attribution --by <kişi>`
    (skor planında `--score-method`). Kilit dosyası değişmez; beyan yanına ayrı bir dosyaya
    (`<kilit>.yontem.json`) ve kayıt defterine zincirli bir satır olarak yazılır, sonradan
    değiştirilemez. Rapor, yöntemin kilitten doğrulanamayan bir beyana dayandığını yazar.
  - Ya da plan yeni bir `plan_id` ile yeniden kilitlenir (biçim 2).
  Yalnız yarış (`versus`) hipotezi içeren ya da yöntemi planda açıkça yazan eski kilitler beyan
  gerektirmez.
- Yazılımın yeniden üretemediği bir yöntem sürümüyle oluşturulmuş kilit çalıştırılmaz
  (çıkış kodu 2, `LOCK_METHOD_UNSUPPORTED`); sessizce başka yöntemle hesaplanmaz.
- Yöntem denetimi dosyası plan özetine ek olarak etkin plan özetine de bağlıdır: aynı planın
  başka yöntemle kilitlenmiş halinin denetimi kabul edilmez.

Raporun "Kilitli plan" tablosundaki "Çıkarım (kullanılan yöntem)" satırı plan alanından değil,
sonuç kayıtlarından yazılır: her hipotez, plasebo testleri ve alarm teşhisi için gerçekten
kullanılan yöntem ayrı ayrı gösterilir (sonuç dosyasında her satırın `method` alanı).

| Alan | Zorunlu | Açıklama |
|---|---|---|
| `schema_version` | evet | `0.1-taslak` |
| `plan_id`, `owner` | evet | Plan kimliği ve sorumlusu. Değişen plan yeni kimlik alır. |
| `signal_name`, `signal_description` | hayır, önerilir | Sinyalin adı ve bir iki cümlelik açıklaması: ne zaman, ne için üretilir, yüksek değer ya da alarm ne anlama gelir. Raporun "Test edilen sinyal" bölümüne aynen yazılır. Kilide girer. |
| `timezone` | evet | Ör. `Europe/Istanbul`. |
| `signal_kind` | evet | `event` ya da `score`. |
| `bar_minutes` | evet | Bar süresi. Günlük için `1440`. |
| `session` | evet | `{"open":"10:00","close":"18:00"}` |
| `benchmark_symbol` | `car` hedeflerinde | Fiyat dosyasındaki referans endeks sembolü. |
| `entry` | hayır | `rule`: `next_full_bar` (varsayılan) ya da `same_close` (yalnızca günlük). `delay_seconds`. |
| `universe`, `data_cutoff` | hayır | Uygun semboller ve veri kesim anı. |
| `families` | evet | Aile başına `alpha` ve `adjust` (`holm` ya da `none`). |
| `hypotheses` | evet | Aşağıya bakın. |
| `inference` | hayır | Yeniden örnekleme sayısı, tohum, HAC gecikmesi, skor yöntemi (`score_method`) ve olay yöntemi (`event_method`: varsayılan `control_attribution`, eski yöntem `bootstrap_t`; aşağıya bakın). |
| `control` | hayır | Kontrol pencerelerinin eşleştirme kuralı, geriye bakış, asgari sayı. |
| `score` | hayır | Kesitte asgari hisse sayısı ve dilim sayısı. |
| `simulation` | hayır | Yöntem denetiminin tekrar sayıları ve tohumları. |

Her hipotez: `id`, `target`, `horizons` (bar adedi), `primary`, `direction`
(`positive`, `negative`, `two_sided`), `family`, `min_days`, `min_events`; olaylarda `event_type`;
skorlarda isteğe bağlı `signal_id` ve `higher_is`; isteğe bağlı `min_effect` (ekonomik anlamlılık
sınırı) ve `text`.

| `target` | Sinyal | Ölçü |
|---|---|---|
| `ic` | skor | Kesit bazlı Spearman IC'nin günlük ortalaması |
| `quantile_spread` | skor | En yüksek dilim ortalaması eksi en düşük dilim ortalaması |
| `car` | olay | Yönle çarpılmış kümülatif anormal getiri |
| `abs_car_vs_control` | olay | Mutlak CAR eksi kontrol pencerelerinin mutlak CAR ortalaması |
| `parkinson_delta_vs_control` | olay | Olay sonrası eksi öncesi Parkinson oynaklığı, eksi kontrol pencerelerindeki aynı fark |

İsteğe bağlı plan alanı `abnormal_return`: `{"model": "market_adjusted"}` (varsayılan, hisse
eksi endeks) ya da `{"model": "market_model", "estimation_days": 20, "estimation_min_days": 10}`
(hisse eksi alfa artı beta çarpı endeks; alfa ve beta yalnızca olaydan önceki günlerden).

İsteğe bağlı takvim dosyası (plan alanı değil, çalıştırma girdisi): CSV, başlık `date`, her
satır bir işlem günü (`2026-01-05`). Özeti rapora yazılır. İsteğe bağlı ikinci sütun `close`
(`HH:MM`, planın saat diliminde): o gün seans erken kapanıyorsa kapanış saati; boşsa tam gündür.
Erken kapanış plan seansının içinde ve bar ızgarasında olmalıdır. Yarım günde kapanıştan sonraki
barlar atılır ve sayılır; pencere erken kapanışa sığmıyorsa olay "seans sonu" gerekçesiyle
dışlanır, kontrol penceresi olarak da kullanılmaz.

```
date,close
2026-12-30,
2026-12-31,13:00
```

İsteğe bağlı hipotez alanı `min_effect_rel` (yalnızca kontrollü olay hedefleri, yarışsız): etkinin
olağan düzeye oranı için alt sınır. Olağan düzey, aynı hissenin alarm olmayan önceki günlerdeki
aynı saatte ölçülen değerinin ortalamasıdır. `0.2`, "olağan düzeyin en az yüzde 20 üstünde"
demektir. İstatistiksel eşiği geçen ama oranı bu sınırın altında kalan sonuç doğrulama sayılmaz
(`reject_below_min_effect`). Oran raporda "Olağan düzeye göre etki" tablosunda gösterilir.

İsteğe bağlı plan alanı `report`: `{"open_minutes": 30, "period_breaks": ["2026-12-01"]}`.
Raporun "Alt gruplara göre döküm" bölümünü ayarlar: seansın ilk kaç dakikasının ayrı gösterileceği
ve alt dönemlerin hangi tarihlerde bölüneceği (boşsa veri iki yarıya bölünür). Döküm seans bölümü,
önem derecesi, yön etiketi ve alt döneme göre olay sayısı, ortalama etki ve standart hatayı verir.
Betimleyicidir: p değeri hesaplanmaz, karara girmez.

İsteğe bağlı `versus: "range_rule"` ya da `"range_volume_rule"` (sabit eşikli kıyas kuralı) ve
plan alanı `rival`: `{"bar_minutes": 5, "lookback_bars": 12, "range_mult": 3.0, "volume_mult": 3.0,
"skip_after_alarm": true}`.
`range_rule`: `bar_minutes` uzunluğundaki barın aralığı (en yüksek eksi en düşük), aynı seanstaki
önceki `lookback_bars` barın ortalama aralığının `range_mult` katını aşarsa kural çalar.
`range_volume_rule`: buna ek olarak barın hacmi önceki barların ortalama hacminin `volume_mult`
katını aşmalıdır. Kıyas barları fiyat barlarından seans açılışına hizalı olarak toplanır; kural
bar kapandığında bilinir ve ölçüm bir sonraki fiyat barından başlar. Eşik planda kilitlidir,
veriye göre ayarlanmaz. Kural yalnızca en az bir alarmı olan hisselerde aranır ve alarmlarla aynı
yineleme kuralına tabidir. Kuralın sinyal sayısı `min_events` altında kalırsa sonuç "yetersiz
veri"dir; iki taraf da neredeyse aynı anlarda çalıyorsa p değeri 1 yazılır.
`skip_after_alarm` (varsayılan açık): analize giren bir alarmın sinyal barından sonra ve en uzun
ufku bitmeden çalan kıyas sinyali yarışa alınmaz. Böyle bir sinyal alarmın işaret ettiği hareketin
içindedir; alarmın gerçek bir etkisi varsa onu rakibe yazar. Kural yalnızca sinyallerin zamanına
bakar. Ölçüm (`docs/kanit/sim-matriks-2026-12-28.json`): bu kural olmadan, alarm sonrası hareket
iki katına çıksa bile yarış 500 denemede 2 kez kazanılıyordu; kuralla 300 denemede 244 kez. Etkisiz
dünyalarda yanlış kazanç kuralla da en fazla 500'de 1.

İsteğe bağlı `versus: "naive_trigger"` (yalnızca gün içi olay verisi, kontrollü hedefler): etki,
alarmın tek başına ölçüsü yerine basit bir rakip kurala göre farkı olur. Rakip kural, bir barın
fiyat aralığı önceki `control.trigger_lookback_bars` barın ortalamasının eşik katını aşınca çalar;
eşik aynı sayıda alarm üretecek şekilde veriden seçilir. Alarm fiyat hareketinden türüyorsa bu
alan kullanılmalı ve geriye bakış, alarmın gerçek kuralına en yakın değere ayarlanmalıdır.

Olay etkilerinin çıkarımı (`inference.event_method`):

- `control_attribution` (varsayılan): etki, olay değeri eksi kontrol pencerelerinin ortalamasıdır.
  Yakın günlerdeki olaylar aynı kontrol günlerini paylaşır; yalnız olay gününe göre kümelemek bu
  ortak gürültüyü görmez. Bu yöntemde her kontrol penceresinin sapması kendi gününe yazılır
  (olay başına toplamı sıfırdır, tahmin değişmez), standart hata gün toplamlarından hesaplanır.
  p değeri iki hesabın büyüğüdür: olay günü sayısı eksi bir serbestlik dereceli t dağılımı ve
  sıfır hipotezi dayatılmış, gün bazında işaret çevirmeli wild küme bootstrap-t (Cameron, Gelbach
  ve Miller 2008). Sonuçta ikisi de ayrı alan olarak yazılır (`p_t`, `p_wild`).
- `bootstrap_t`: 23 Aralık öncesinin gün kümeli bootstrap-t yöntemi. Karşılaştırma için durur;
  ölçümlerde etkisiz dünyada yüzde 5'in üstünde reddettiği için önerilmez.

Plasebo testleri aynı yöntemi kullanır. Yarış farkı (`versus`) ve alarm teşhisi gün kümeli
bootstrap-t ile kalır: ikisi de ölçümlerde zaten kriterin çok altındadır.

İsteğe bağlı plan alanı `gate` (karar kapısı, varsayılan açık):
`{"enabled": true, "placebo_alpha": 0.05, "placebo_min_events": 20, "min_audit_reps": 200}`.
İstatistiksel eşiği geçen bir sonuç üç karardan birini alır:

| Karar | Ne zaman |
|---|---|
| `confirmed` | Gereken bütün denetimler yapıldı ve geçti. Koşulsuz doğrulama yalnızca budur. |
| `confirmed_conditional` | Kalan denetim yok, ama en az biri yapılmadı ya da kabul kriterini karşılamadı. Doğrulama sayılmaz; eksik tamamlanınca aynı kilitle yeniden çalıştırılır. |
| `confirmed_unreliable` | En az bir denetim kaldı. Kanıt sayılmaz. |

Gereken denetimler:

- Yöntem denetimi dosyası (`svk audit` çıktısı, `--audit` ile verilir): karara bağlanan etkisiz
  sentetik dünyada, her aile için. Dosya verilmediyse ya da tekrar sayısı `min_audit_reps`
  altındaysa denetim yapılmamış sayılır. Denetim her aile için "sınanan tekrar" sayısını da
  yazar (ailede en az bir hipotezin yeterli veriyle gerçekten sınandığı tekrarlar). Sınanmayan
  tekrar yanlış doğrulama üretemez: oran sınanan tekrarlar üzerinden hesaplanır ve bu sayı
  `min_audit_reps` altındaysa denetim yine yapılmamış sayılır. Sentetik dünya planın ilk
  hipotezindeki olay türüyle üretilir.
- Skor verisinde ayrıca kendi veride kesit içi karıştırma (`svk audit --signals --prices`).
- Gün içi olay verisinde üç plasebo testi (iki yönlü, Holm düzeltmeli): sinyalden önceki pencere,
  aynı anda başka hisse, aynı hisse ve saatte bir önceki gün. Biri reddederse denetim kalır.
- Gün içi olay verisinde alarm teşhisi: "fiyat hareketinden türüyor" (AUC anlamlı biçimde 0,60
  üstünde) derse kalır. Yalnızca açık "bağ görülmedi" sonucu geçer. Teşhis belirsiz kaldıysa
  (`inconclusive`) ya da yapılamadıysa (`not_run`; örneğin günlük barlı olay planı, çok az alarm)
  denetim eksik sayılır ve karar en fazla `confirmed_conditional` olur. Yarış planlarında teşhis
  yalnızca bilgi olarak raporlanır.

Yanlış doğrulama sayımlarında iki soru ayrı yanıtlanır:

- **Kabul kriteri** kesin bir kuraldır: gözlenen oran ailenin alfasını aşmıyorsa karşılanmıştır.
  2.000 denemede 102 (yüzde 5,1), yüzde 5 kriterini karşılamaz.
- **İstatistiksel durum**: yüzde 95 aralığın tamamı kriterin üstündeyse denetim kalır; aralık
  kriteri içeriyorsa oran kriterden ayırt edilemiyor demektir.

Kriter karşılanmadıysa ama aralık kriteri içeriyorsa karar `confirmed_conditional` olur; aralığın
tamamı kriterin üstündeyse `confirmed_unreliable`.

Yöntem denetimi dosyası üretildiği kilitli plana (plan özeti), yöntem sürümüne ve şema sürümüne
bağlıdır; kendi veride karıştırma denetimi ayrıca sinyal, fiyat ve takvim dosyalarının özetlerine
bağlıdır. Uyumsuz dosya reddedilir ve analiz çalışmaz (çıkış kodu 1; `AUDIT_UNBOUND`,
`AUDIT_PLAN_MISMATCH`, `AUDIT_VERSION_MISMATCH`, `AUDIT_DATA_MISMATCH`). Bağlama, yanlış dosyanın
kullanılmasını önler; dosyanın elle değiştirilmesine karşı koruma değildir.

Kapı planda kapatılırsa (`"enabled": false`) hiçbir sonuç koşulsuz doğrulama alamaz. Kural planla
birlikte kilitlenir. Yarış (`versus`) ve `car` hedeflerinde plasebo testi yapılmaz.

Örnek planlar: `svk demo` komutu `plan.json` dosyasını üretir (`--case anomaly`, `score`, `race`).

## 5. Matriks'e sorulacaklar

Bunlar kesinleşmeden şema taslak kalır.

1. Alarmın iddiası nedir: yön mü, oynaklık artışı mı, ikisi de mi? Alarmın kuralı fiyat
   hareketinin kendisinden mi türüyor?
2. Zaman damgası alarmın üretildiği an mı, kullanıcıya ulaştığı an mı? Arada tipik gecikme ne kadar?
3. Bar çözünürlüğü, bar damgasının başlangıç mı bitiş mi olduğu, saat dilimi.
4. Referans endeks hangi sembolle gelecek?
5. Seans saatleri, yarım günler ve işlem durmaları için takvim kaynağı.
6. Fiyatlar düzeltilmiş mi?
7. Kurumun izin verdiği MCP istemcisi hangisi? Özetin dış bir modele gitmesine izin var mı?
