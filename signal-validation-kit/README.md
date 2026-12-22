# Sinyal doğrulama kiti (svk)

Bir sinyal dosyası, bir fiyat dosyası ve önceden kilitlenmiş bir hipotez planı alır; tek dosyalık,
internet bağlantısı olmadan açılan bir HTML rapor üretir. Aynı hesap isteğe bağlı olarak yerel bir
MCP bağlantısı üzerinden bir asistan tarafından da çağrılabilir.

**Durum: 0.1.0a1, taslak.** Girdi şeması `0.1-taslak` sürümündedir ve kurum onayı almamıştır.
Depodaki bütün örnekler sentetiktir. Neyin kanıtlandığı, neyin beklediği
[docs/kabul-tablosu.md](docs/kabul-tablosu.md) dosyasındadır.

Araç hiçbir sisteme bağlanmaz, ağ çağrısı yapmaz. Tek bağlantı noktası dosya formatıdır:
[docs/girdi-formati.md](docs/girdi-formati.md).

## Kurulum

Python 3.12 ya da üstü gerekir.

```
python -m venv .venv
.venv/bin/pip install .            # yalnızca komut satırı
.venv/bin/pip install ".[mcp]"     # MCP bağlantısıyla birlikte
```

Kullanılan sürümler ve lisanslar: [docs/bagimliliklar.md](docs/bagimliliklar.md).

## Beş dakikada ilk rapor

```
svk demo --case anomaly --out demo/
```

Bu komut `demo/` klasörüne sentetik bir alarm dosyası, fiyatlar, örnek plan ve kilidini yazar,
analizi çalıştırır ve `demo/report.html` dosyasını üretir. `--case race` fiyat hareketiyle tetiklenen bir alarmı basit bir kuralla yarıştıran örneği, `--case score` sürekli skor örneğini
üretir. `--audit-reps 200` eklenirse yöntem denetimi (yanlış pozitif oranı ve güç eğrisi) de
rapora girer; birkaç dakika sürer.

## Kendi verinizle

1. **Planı yazın.** Veriye bakmadan. Alanlar için `docs/girdi-formati.md`, örnek için
   `demo/plan.json`.
2. **Kilitleyin.**
   ```
   svk lock --plan plan.json --out locks/ --approver "ad"
   ```
   `locks/<plan_id>.lock` ve `locks/ledger.jsonl` dosyalarını veriyi açmadan önce kurumun sürüm
   geçmişine ekleyin. Bir özet tek başına planın veriden önce yazıldığını kanıtlamaz; bunu
   kanıtlayan, kilidin sürüm geçmişindeki tarihidir.
3. **Yöntemi denetleyin** (isteğe bağlı, önerilir).
   ```
   svk audit --lock locks/plan.lock --out audit.json          # pilot
   svk audit --lock locks/plan.lock --out audit.json --final  # nihai tekrar sayısı
   ```
4. **Çalıştırın.**
   ```
   svk run --lock locks/plan.lock --signals events.csv --prices bars.csv \
           --audit audit.json --out report.html
   ```

| Çıkış kodu | Anlamı |
|---|---|
| 0 | Tamamlandı. |
| 1 | Plan ya da girdi hatası. |
| 2 | Kilit denetimi başarısız. Sonuç hesaplanmaz; kırmızı uyarılı rapor yine yazılır. |

Plan kilitlendikten sonra değiştiyse `--plan yeni.json` ile çalıştırmak hangi alanların
değiştiğini raporda gösterir. Değişiklik bilinçliyse yeni bir `plan_id` ile yeniden kilitleyin;
eski kilit ve kaydı silinmez. Kilitsiz deneme için `--plan plan.json --exploratory` kullanılır;
rapor "KEŞİF" olarak etiketlenir.

## Raporu okuma

Üstten alta: veri etiketi (sentetik ya da gerçek), kilit durumu ve tek cümlelik karar; kilitli
planın özeti; veri kalitesi ve dışlanan kayıtların gerekçeleri; her hipotez için örnek, etki,
aralık, ham ve düzeltilmiş p değeri; yöntem denetimi; yöntem sınırları; tekrar üretim bilgisi.

- **Yetersiz veri** olumsuz sonuç değildir: planın asgari gün ya da olay sayısı karşılanmamıştır.
- **Doğrulandı**, aile içinde Holm düzeltmesinden sonra eşiğin altında demektir. Nedensellik
  göstermez.
- Rapora ham satır, yerel dosya yolu ya da olay kimliği yazılmaz.

## MCP bağlantısı

Yerel bir süreçtir (stdio). Ağ portu açmaz. Örnek ayar: [examples/local.json](examples/local.json).

```
svk mcp --config local.json
```

| Araç | İşlev |
|---|---|
| `server_info` | Sürüm ve kayıtlı kimlikler. |
| `validate_inputs` | Kilidi, şemayı ve zaman tutarlılığını denetler; kod ve sayım döndürür. |
| `run_validation` | Çalıştırmayı başlatır, `run_id` döndürür. Aynı girdide tamamlanmış işi bulur. |
| `get_run_status` | `queued`, `running`, `completed`, `blocked`, `error`. |
| `get_report_summary` | Karar, örnek sayıları, uyarı kodları, yerel rapor kimliği. |

Asistan yalnızca ayar dosyasında kayıtlı veri kümesi ve kilit kimliklerini kullanabilir. Dosya
yolu, URL ya da komut kabul edilmez. Plan yazamaz, kilit oluşturamaz, ufuk değiştiremez.

**Veri sınırı:** yerel çalışmak, asistanın gördüğü özetin kurum içinde kaldığını garanti etmez.
Özet (karar, sayımlar, etki büyüklüğü) istemcinin bağlı olduğu modele gider. Kurum izin vermediyse
dış model istemcisinde yalnızca sentetik örnek kullanın; kurum verisi için komut satırını seçin.

İstemci ayarı (örnek):

```json
{"mcpServers": {"svk": {"command": "/tam/yol/.venv/bin/svk", "args": ["mcp", "--config", "/tam/yol/local.json"]}}}
```

## Testler

```
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest              # hızlı paket
.venv/bin/python -m pytest -m slow      # simülasyon
```

## Bilinen sınırlar

- Anormal getiri piyasaya göre düzeltilmiş modeldir (beta 1). Piyasa modeli yok.
- İşlem takvimi fiyat dosyasındaki günlerden çıkarılır.
- Fiyat hareketinin kendisinden türeyen alarmlarda oynaklık hedefi alarmın ek bilgisini ayıramaz.
  Ayrıntı ve ölçüm: [docs/plan-degerlendirmesi.md](docs/plan-degerlendirmesi.md).
