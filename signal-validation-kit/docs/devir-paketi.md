# Devir paketi

Bu belge, aracı ilk kez kuracak kişinin tek başına izleyebileceği sırayı ve başlamadan önce
kurumdan alınması gereken yanıtları toplar. Araç hiçbir sisteme bağlanmaz; tek bağlantı noktası
dosyalardır.

## 1. Kurulum ve ilk deneme (yaklaşık 10 dakika)

Gerekli: Python 3.12 ya da üstü. İnternet yalnızca paket kurulumu için gerekir. İnternete kapalı
makine için `python tools/cevrimdisi_paket.py --out paket --platform <hedef> --python <sürüm>`
komutu, bağlantısı olan bir makinede kurulum klasörünü hazırlar; klasördeki `KURULUM.txt` ağ
olmadan kurulum adımlarını verir. Matriks alarmına özel planlar, prova ve çalıştırma sırası
`docs/matriks-uygulama.md` içindedir.

```
python -m venv .venv
.venv/bin/pip install -r requirements-lock.txt
.venv/bin/pip install --no-deps .
.venv/bin/svk --version
.venv/bin/svk demo --case anomaly --out deneme/
```

Beklenen: son satırda `karar: confirmed_conditional` ve `deneme/report.html`. "Koşullu" çıkması
doğrudur: bu komut yöntem denetimini çalıştırmaz ve denetim eksikken koşulsuz doğrulama verilmez
(`--audit-reps 200` eklenirse denetim de yapılır). Raporu ağ bağlantısı kapalıyken
açın; eksiksiz görünmelidir. `--case score` ve `--case race` diğer iki örneği üretir (ikincisinin
beklenen kararı `not_confirmed`).

Kurulum bu sırayla temiz bir ortamda denendi (22 Aralık 2026, Linux, Python 3.13; 23 Aralık 2026,
macOS, Python 3.13). Çevrimdışı kurulum 28 Aralık 2026'da Linux'ta ağ kapalıyken denendi. Windows
üzerinde henüz denenmedi; komutlardaki `.venv/bin/` Windows'ta `.venv\Scripts\` olur.

## 2. Kendi sinyalinizle ilk çalışma

1. `docs/girdi-formati.md` dosyasına göre bir fiyat dosyası ve bir sinyal dosyası hazırlayın.
2. Veriye bakmadan planı yazın: hangi sinyal, hangi ölçü, hangi ufuklar, hangisi ana ufuk, en az
   kaç gün ve olay. `deneme/plan.json` başlangıç örneğidir.
3. `svk lock` ile kilitleyin, kilit ve defter dosyasını sürüm geçmişinize ekleyin.
4. `svk audit` ile yöntemi sınayın, `svk run` ile raporu üretin.

Komutların tamamı `README.tr.md` içindedir.

## 3. Raporda ilk bakılacak üç yer

- En üstteki tek cümlelik karar ve veri etiketi.
- "Veri kalitesi" bölümündeki dışlanan kayıt sayıları. Kayıtların büyük kısmı dışlandıysa önce
  zaman damgası ve saat dilimi kontrol edilmelidir.
- "Yöntem denetimi" bölümü. Etkisiz dünyada yanlış doğrulama oranı eşiğin belirgin üstündeyse o
  hipotezin sonucu kanıt sayılmamalıdır.

## 4. Başlamadan önce yanıtlanması gereken sorular

28 Aralık 2026'da 1-7 ve 9. sorular yanıtlandı; yanıtların araca nasıl işlendiği
`docs/matriks-uygulama.md` bölüm 1'dedir. Açık kalanlar: veri boyutu (8), lisans (10), işlem
maliyeti, alarm ve skor ayarlarının değiştiği kesin tarihler, işletim sistemi ve Python sürümü.

Öncelik sırasıyla. İlk iki soru yanıtlanmadan alarm tarafındaki sonuçlar yorumlanamaz.

1. **Alarmın kuralı fiyat hareketinin kendisinden mi türüyor?** Türüyorsa ona en yakın basit kural
   nedir (hangi büyüklük, kaç barlık geçmişe göre, hangi eşik)? Ölçüm: böyle bir alarm, sonrasına
   hiçbir etki gömülmese de düz ölçümde her seferinde doğrulanıyor. Araç alarmı basit bir kuralla
   yarıştırabiliyor, ama rakip kural gerçek kurala yakın değilse sonuç yine yanıltıcı oluyor.
2. **Alarmın iddiası nedir:** yön mü, oynaklık artışı mı, ikisi de mi? Kaç dakika içinde?
3. Zaman damgası alarmın üretildiği an mı, kullanıcıya ulaştığı an mı? Arada tipik gecikme ne kadar?
4. Bar çözünürlüğü; bar damgası barın başlangıcı mı bitişi mi; saat dilimi.
5. Referans endeks hangi sembolle gelecek?
6. Seans saatleri, yarım günler ve işlem durmaları için takvim kaynağı var mı?
7. Fiyatlar bölünme ve temettü için düzeltilmiş mi?
8. Kaç günlük geçmiş verilebilir? Ölçüm: alarm tarafında 20 günle hiçbir şey sınanamıyor, 40 günde
   yüzde 20'lik bir oynaklık etkisi yakalanabiliyor, yüzde 10'luk etki için daha fazlası gerekiyor.
9. Kurumun izin verdiği MCP istemcisi hangisi? Sonuç özetinin dış bir modele gitmesine izin var mı?
10. Aracın kurum içinde kullanılabilmesi için hangi lisans ya da yazılı izin biçimi gerekir?

## 5. Bilinen açıklar

`docs/kabul-tablosu.md` neyin sınandığını, neyin beklediğini satır satır verir. Özetle: bütün
kanıtlar sentetik veridendir; gerçek veriyle tekrar ve kurum ortamında kurulum yapılmamıştır.
