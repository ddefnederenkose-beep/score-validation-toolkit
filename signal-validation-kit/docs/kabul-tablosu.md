# Kabul tablosu

Durum: 22 Aralık 2026, sürüm 0.1.0a1. Ortam: Python 3.13.18, numpy 2.5.5, pandas 3.1.2,
scipy 1.18.1. Hızlı test paketi: `python -m pytest` → 53 geçti (son çalıştırma bu sürümle).

"Geçti" yalnızca çalıştırma kaydı olan maddelere yazıldı. Bütün kanıtlar sentetik veridendir.

## Matriks'in altı koşulu

| # | Koşul | Beklenen | Ölçülen | Kanıt | Durum |
|---|---|---|---|---|---|
| 01a | Bilinen etkiyi bulur | Gömülü %30 oynaklık artışında ana ufuk doğrulanır; güç eğrisi verilir | 60 günde %20 etkide güç %99, %10 etkide %61 (100 tekrar); 40 günde %20 etkide %95,5 (200 tekrar) | `tests/test_independent.py::test_known_effect_found_and_seeded_runs_repeat`, `examples/ornek-rapor-anomali-sentetik.html`, `docs/kanit/sim-anomali-log.txt` | **Geçti** |
| 01b | Etkisiz veride yanlış pozitif eşiği aşmaz (olay, rastgele alarm) | ≤ %5 | 102/2.000 = %5,1; aralık %4,2–%6,2 | `docs/kanit/sim-anomali-log.txt` | **Belirsiz** (plan kuralına göre kaldı; aralık eşiği içeriyor) |
| 01c | Aynısı, fiyat hareketiyle tetiklenen alarm | ≤ %5 | Aynı saat kontrolüyle 300/300 = %100. Basit tetik kontrolüyle 312/1.000 = %31,2; aralık %28,3–%34,2 | `docs/kanit/sim-anomali-log.txt`, `docs/kanit/sim-basit-tetik-1000.json` | **Kaldı** (küçüldü, çözülmedi; bkz. plan-degerlendirmesi 1) |
| 01c-2 | Aynısı, alarm basit kuralla yarıştırıldığında (`versus: naive_trigger`) | ≤ %5 | Rakip kural alarmın kuralıyla aynıyken 0/1.000; aralık %0–%0,4. Rakip yanlış kurulursa (3 ya da 12 barlık ortalama) 282/300 ve 128/300 | `docs/kanit/sim-yaris.json`, `tests/test_new_inference.py::test_race_*` | **Koşullu geçti**: alarmın kuralına yakın rakip gerekir (bkz. plan-degerlendirmesi 1) |
| 01d | Aynısı, sürekli skor | ≤ %5 | Hisse permütasyonuyla 59/2.000 = %2,95; aralık %2,3–%3,8. (Newey-West ile %6,15 idi) | `docs/kanit/sim-skor-permutasyon-2000.json`, `tests/test_new_inference.py` | **Geçti** |
| 02 | Quantex sonuçlarını yeniden üretir | Uygun tarihler birebir, IC farkı < 10⁻¹⁰ | Sentetik veride mevcut çalışma koduyla gün sayısı birebir, IC farkı < 10⁻¹⁰, t değeri eşit | `tests/test_quantex_method.py` | **Bekliyor**: yöntem eşliği gösterildi; gerçek veriyle tekrar yetkili ortam ve açılma tarihi gerektirir |
| 03 | Değişen planı gösterir | Komut satırı hata, HTML uyarı, MCP engellendi | Çıkış kodu 2, kırmızı uyarı ve değişen alan tablosu, MCP `blocked` | `tests/test_lock_report.py::test_cli_blocks_changed_plan_and_writes_warning_report`, `tests/test_mcp.py::test_broken_lock_is_blocked_not_run` | **Geçti** |
| 04 | Geç sinyali yakalar ve raporda belirtir | Satır analiz dışı, gerekçe ve sayı görünür | Günlük `same_close` kuralında 1 kayıt dışlandı ve raporda sayıldı; bekleyen pencere ayrı kodla sayılıyor | `tests/test_time_rules.py::test_daily_same_close_flags_signal_after_close`, `::test_pending_is_not_a_gap_and_gap_is_not_pending` | **Geçti** (kapsam sorusu açık, bkz. plan-degerlendirmesi 7) |
| 05 | Rapor tek dosya, çevrimdışı açılır | Harici istek yok | Tarayıcıda ağ kapalıyken açıldı, 0 harici istek; betik, bağlantı ve yerel yol yok; Türkçe karakterler yerinde | `tests/test_lock_report.py::test_report_is_single_offline_file` | **Geçti**; yazdırma görünümü elle kontrol edilmedi |
| 06 | Kurum devri | Matriks'ten biri temiz ortamda kılavuzla kurar | Yapılmadı | – | **Bekliyor** (Matriks gerekir) |

## Yedi analiz

| Analiz | Bağımsız doğrulama | Durum |
|---|---|---|
| 1 Veri kalitesi ve sızıntı | Yinelenen, geçersiz OHLC, saat dilimsiz, ızgara dışı sayımları sabit örnekle (`test_quality_counts`) | Geçti |
| 2 IC, sönümlenme, dilim farkı | Elle örnek (IC 0,80; fark 1 puan); pandas ve scipy ile ayrı hesap yolu, fark < 10⁻¹⁰ | Geçti. Ortak örneklemli sönümlenme grafiği **yok** |
| 3 Olay çalışması AR ve CAR | Elle örnek (+1,5 ve −0,8 puan, CAR +0,7) | Geçti. Olay türüne göre ayrım hipotez bazında var |
| 4 Parkinson öncesi ve sonrası | Formül elle; bir örnek dosyada bütün olaylar için düz döngüyle ayrı hesap, olay sayısı ve ortalama eşit | Geçti |
| 5 Güç eğrisi | Simülasyon çıktısı raporda | Geçti |
| 6 Sahte sinyal denetimi | Rastgele ve tetiklenen alarm, bilgisiz skor | Çalışıyor; sonuçlar yukarıda 01b–01d. Kesit içi karıştırma **yok** (yerine yeni üretilmiş bilgisiz sinyal) |
| 7 Çoklu test | statsmodels ile Holm eşit; hesaplanamayan üye aile boyutunu azaltmıyor | Geçti |

## Ek MCP koşulu

| Kontrol | Sonuç | Kanıt | Durum |
|---|---|---|---|
| Gerçek stdio istemcisi ile komut satırı aynı karar, örnek sayısı ve sayısal alanları verir | Eşit | `tests/test_mcp.py::test_stdio_client_matches_cli` | Geçti |
| Başka çalışmanın kimliği, izin dışı klasör, yol ya da komut içeren kimlik reddedilir | 6 durum reddedildi | `::test_refusals` | Geçti |
| Bozuk kilit çalıştırılmaz | `blocked` | `::test_broken_lock_is_blocked_not_run` | Geçti |
| Tekrarlanan istek üzerine yazmaz | `reused: true` | `::test_stdio_client_matches_cli` | Geçti |
| Plan ya da kilit yazan araç yok | 7 araç, hepsi okuma ya da çalıştırma | `::test_server_has_no_tool_that_writes_plans_or_locks` | Geçti |
| Yanıtlarda ham satır, yol, HTML yok | Yok | `::test_stdio_client_matches_cli` | Geçti |
| Günlüklerde ham veri yok | Hata mesajına veri satırı konup çalıştırma düşürüldü; günlükte, durum dosyasında ve özette satır yok | `::test_failure_log_and_status_carry_no_raw_data` | Geçti |
| Boyut sınırı | Sınırı aşan dosya `FILE_TOO_LARGE` ile reddedildi | `::test_file_size_limit_refuses` | Geçti; süre sınırı **yok** |
| İkinci MCP istemcisi, Claude masaüstü ile deneme | Yapılmadı | – | Bekliyor |

## 22 Aralık'ta kapanan maddeler

| Madde | Kanıt | Durum |
|---|---|---|
| Kılavuzun temiz ortamda baştan denenmesi | Deponun temiz kopyası, yeni sanal ortam, `pip install ".[mcp]"`; üç örnek, kilit, çalıştırma (çıkış 0), değişen plan (çıkış 2) ve MCP istemcisi çalıştı | Geçti (bu ortamda; Matriks ortamında değil) |
| Sabit sürüm dosyası | `requirements-lock.txt` (temiz kurulumdan alınan 33 paket) | Var |
| MCP süre sınırı | `tests/test_mcp.py::test_time_limit_stops_the_run` | Geçti |
| Ortak örneklemli sönümlenme | `tests/test_independent.py::test_decay_uses_common_sample_and_matches_pandas` | Geçti |
| Kesit içi karıştırma (kendi veride) | `tests/test_new_inference.py::test_shuffle_audit_runs_on_given_data_and_refuses_events`; örnek skor verisinde 8/200 = %4 | Geçti |
| Saatlik skor | `::test_hourly_scores_use_next_hour_bar_and_stop_at_session_end` (elle IC dahil) | Geçti |
| Piyasa modeli | `::test_market_model_matches_statsmodels_and_removes_beta_exposure` | Geçti |
| İşlem takvimi dosyası | `tests/test_time_rules.py::test_calendar_keeps_missing_day_as_gap_and_drops_off_calendar_bars` | Geçti; yarım gün seans saati **yok** |

## 23 Aralık: karar kapısı ve sade özet

| Madde | Kanıt | Durum |
|---|---|---|
| Yöntem denetimi karara bağlı | `tests/test_new_inference.py::test_gate_does_not_block_a_sound_alarm_with_a_real_effect`, `tests/test_lock_report.py::test_unreliable_method_is_not_reported_as_confirmed` | Geçti |
| Plasebo testleri (önceki pencere, başka hisse, önceki gün) | `::test_placebo_frames_are_shifted_copies_that_avoid_real_events`, `::test_placebo_before_signal_exposes_price_triggered_alarm_and_gate_blocks_confirmation` | Geçti |
| Tetiklenen alarmda yanlış doğrulama | `docs/kanit/sim-karar-kapisi.json`: 40 günde 999/1.000 yerine 14/1.000; 80 günde 0/1.000; oynaklığın oynak olduğu dünyada 39/1.000 | Büyük ölçüde kapandı; yüzde 5 altında |
| Sağlam alarmın yanlışlıkla elenmesi | Aynı dosya: gerçek etkili rastgele alarmda 42/1.000 (40 gün), 50/1.000 (80 gün) | Bedel: yüzde 4 ile 5 |
| Raporun sade özeti | Üç satırlık durum tablosu, "bu rapor neyi söylemez" kutusu, terimler sözlüğü; örnek `examples/ornek-rapor-tetiklenen-alarm-sentetik.html` | Var |

Sınır: sinyalden önceki pencere plasebosu, alarmın zaman damgası gecikmeliyse gerçek bir etkiyi
de yakalar. Bu yüzden alarmın nasıl ve ne zaman damgalandığı sorusu açık kalmaya devam ediyor.

## 23 Aralık: plan denetçisi ve veri yeterliliği

| Madde | Kanıt | Durum |
|---|---|---|
| Plan denetçisi (`svk lint`) | `tests/test_planning.py::test_plan_that_can_never_reject_is_an_error_and_is_not_locked`, `::test_lint_flags_design_weaknesses`, `::test_demo_plans_have_no_errors_or_warnings` | Geçti |
| Hatalı plan kilitlenmez | Aynı ilk test: `svk lock` çıkış 1, kilit dosyası yok; `--allow-errors` ile geçer | Geçti |
| Veri yeterliliği (`svk sufficiency`) | `::test_sufficiency_separates_no_effect_from_large_effect`, `::test_dims_from_data_reads_only_counts` | Geçti; yalnızca sentetik dünyada ölçer |
| MCP: sonucu açıkla | `tests/test_mcp.py::test_explain_result_gives_fixed_plain_text_without_data` (gerçek stdio istemcisi) | Geçti |
| MCP: veri yeterliliği | `::test_check_sufficiency_runs_in_background_and_caches` | Geçti |

Sınır: veri yeterliliği, sentetik dünyanın oynaklık yapısı gerçek veriye benzediği ölçüde
doğrudur ve karar kapısının yaklaşık yüzde 5'lik eleme payını içermez.

## 23 Aralık: alarm teşhisi

| Madde | Kanıt | Durum |
|---|---|---|
| Alarm fiyat hareketinden mi türüyor (AUC) | `tests/test_new_inference.py::test_alarm_origin_separates_price_triggered_from_random_alarms`; `docs/kanit/sim-alarm-teshisi.json`: tetiklenen alarm 1.500 / 1.500 yakalandı, bağımsız alarmda yanlış teşhis 0 / 2.400 | Geçti |
| Teşhis karara bağlı (rakipsiz ölçümde) | Aynı dosya: tetiklenen alarmda yanlış doğrulama 14 / 1.000 yerine 0 / 1.000; sağlam alarmın elenmesi 42 / 1.000, değişmedi | Kapandı (sentetik dünyada) |
| Koşullu test | Kurulmadı: fiyat tetikli alarmın benzeri alarmsız bar yok, eşleştirme tanımsız. Geçerli tasarım yarış (`versus`) | Bilinçli olarak yok |

Sınır: kısmen fiyata bağlı alarm (AUC 0,6 ile 0,9 arası) sınanmadı; sentetik üretici yalnızca iki
ucu üretiyor. Teşhis yalnızca fiyat aralığına bakar.

## 23 Aralık: sinyal sağlığı (betimleyici)

| Madde | Kanıt | Durum |
|---|---|---|
| Skor sağlığı: kapsama, donmuş kesit, sıralama kırılması | `tests/test_planning.py::test_score_health_marks_the_day_a_formula_change_reorders_symbols`; 100 sentetik dünyada gömülen kırılma günü 100 / 100 işaretlendi, dokunulmamış 100 dünyada (6.000 gün) toplam 12 gün işaretlendi | Var; karara girmez |
| Alarm sıklığı ve olay zamanı profili | `::test_event_profile_shows_move_before_a_triggered_alarm_and_after_a_real_effect` | Var; karara girmez |

Bu bölüm hipotez testi değildir. İşaretlenen gün bir bulgu değil, bakılacak yerdir; eşik
(ortancadan 5 sağlam sapma) yalnızca sentetik skorlarda denendi.

## 23 Aralık: bağımsız inceleme bulguları

Üç bulgu önce mevcut kodda yeniden üretildi (üçü de doğruydu), sonra düzeltildi.

| Bulgu | Düzeltmeden önce | Düzeltme | Kanıt |
|---|---|---|---|
| Yöntem denetimi eksikken `confirmed` | Denetimsiz örnek `confirmed` verdi (kapı "eksik") | Eşiği geçen sonuç, gereken bütün denetimler yapılıp geçmedikçe `confirmed_conditional`; kapı planda kapalıysa da öyle | `tests/test_review_findings.py::test_finding1_*` (3 test) |
| Anomali denetimi skor analizinde kabul ediliyor | Çıkış 0, sentetik denetim "geçti" sayıldı | Denetim plan özetine, yöntem ve şema sürümüne, veri denetimi veri özetlerine bağlı; uyumsuz dosya çıkış 1 ile reddedilir | `::test_finding2_*` (2 test), `::test_mcp_rejects_a_mismatched_audit_instead_of_running` |
| Yüzde 5,1, yüzde 5 kriterine rağmen "geçti" | 102/2.000 kapıda `pass` | Kabul kriteri (oran ≤ kriter) ve istatistiksel durum (aralık) ayrı alan, ayrı sütun; kriter karşılanmadıysa karar koşullu, aralığın tamamı üstteyse güvenilmez | `::test_finding3_*` (2 test) |
| HTML, komut satırı, MCP tutarlılığı | Sınanmıyordu | Dört durumda (koşulsuz, koşullu, güvenilmez, doğrulanmadı) aynı karar; HTML'de makinece okunur `svk-decision` etiketi | `::test_html_cli_and_mcp_report_the_same_decision` |

Bu incelemenin açık bıraktığı madde (anomali planında yanlış doğrulama 102/2.000 = yüzde 5,1,
kriter yüzde 5) aşağıdaki bölümde kapatıldı. Kabul kriteri değiştirilmedi.

## 23 Aralık: daha tutucu olay çıkarımı ve alarm teşhisi kuralı

**Neden.** Etkisiz dünyada etki tahmini yansızdı, ama t istatistiğinin standart sapması 1 yerine
1,05 ile 1,07 arasındaydı. Sebep: etki, olay değeri eksi kontrol pencerelerinin ortalamasıdır ve
yakın günlerdeki olaylar aynı kontrol günlerini paylaşır. Yalnız olay gününe göre kümelemek bu
ortak gürültüyü görmez. Eski bootstrap-t ayrıca kalın kuyruklu veride adayların en gevşeğiydi.

**Denenen ve alınmayanlar** (40 gün, 5.000 tekrar, aile düzeyinde oran): blok bootstrap 3 gün
yüzde 7,1, 5 gün yüzde 9,6; HAC yüzde 9,5 ve 13,7 (kötüleştirdi). Düz küme t, wild bootstrap,
işaret çevirme ve jackknife aile düzeyinde yüzde 4,6 ile 4,8 verdi ama tek testte yüzde 5,6 ile
5,8'de kaldı. İki yönlü kümeleme ile bootstrap'in büyüğü gereğinden tutucuydu (yüzde 3,0 ile 3,8
tek test).

**Alınan yöntem** (`inference.event_method: control_attribution`, varsayılan): her kontrol
penceresinin sapması kendi gününe yazılır, standart hata bu gün toplamlarından hesaplanır; p
değeri t dağılımı ile işaret çevirmeli wild küme bootstrap-t sonucunun büyüğüdür. Tahmin
değişmez. Eski yöntem `bootstrap_t` olarak seçilebilir. Yöntem sürümü `2026-12-23.3` oldu; eski
sürümle üretilmiş denetim dosyaları reddedilir.

**Ölçüm.** 16 etkisiz senaryo: kitin üreticisinin 10 varyantı ve ayrı yazılmış ikinci bir
üreticinin (GARCH, kalın kuyruk, U biçimli mevsimsellik, açılış boşlukları; rastgele, kümelenmiş
ve açılışta yoğunlaşan alarmlar) 6 varyantı. Senaryo başına 2.500 ile 7.500 tekrar. Güç için 9
senaryoda iki etki büyüklüğü, 1.000'er tekrar.

| Ölçü | Eski yöntem | Yeni yöntem |
|---|---|---|
| Yanlış pozitif, aile düzeyi (3 ufuk, Holm), 16 senaryo | yüzde 3,0 ile 7,1 | yüzde 1,3 ile 3,8 |
| Yanlış pozitif, ana ufukta tek test, 16 senaryo | yüzde 5,0 ile 7,8 | yüzde 3,3 ile 4,9 |
| Kriteri (yüzde 5) aşan senaryo sayısı, aile / tek test | 12 / 16 | 0 / 0 |
| Güç, yüzde 10 etki, 40 gün (kitin üreticisi) | yüzde 51,8 | yüzde 44,8 |
| Güç, yüzde 10 etki, 60 gün | yüzde 71,8 | yüzde 65,6 |
| Güç, yüzde 10 etki, 120 gün | yüzde 95,1 | yüzde 94,0 |
| Güç, yüzde 20 etki, 40 gün | yüzde 95,4 | yüzde 94,6 |
| Güç, yüzde 20 etki, bağımsız üretici 40 gün | yüzde 58,0 | yüzde 46,7 |
| Güç, yüzde 20 etki, bağımsız üretici 80 gün | yüzde 87,3 | yüzde 82,9 |
| Güç, yüzde 20 etki, oynaklığı çok değişken dünya | yüzde 53,6 | yüzde 38,7 |

Güç kaybı aile düzeyinde 0 ile 15 puan, tek testte 0 ile 7 puan. En büyük kayıplar eski
yöntemin en çok fazladan reddettiği dünyalardadır (oynaklığı çok değişken dünyada eski yanlış
pozitif yüzde 7,1 idi); kaybın bir kısmı gerçek güç değil, o fazlalıktır. Etki büyüdükçe ve gün
sayısı arttıkça fark kapanır. `svk sufficiency` yeni yöntemi kullandığı için gereken gün sayısı
tahminleri buna göre biraz artar.

| Koşul | Sonuç | Kanıt |
|---|---|---|
| Anomali planının nihai denetimi (2.000 tekrar) | 61/2.000 = yüzde 3,0 (aralık yüzde 2,3 ile 3,9); önce 102/2.000. **Kriter karşılandı** | `docs/kanit/sim-cikarim-yontemi.json` |
| Anomali örneği artık koşulsuz doğrulanabiliyor | Nihai denetimle `confirmed`; denetimsiz `confirmed_conditional` | `examples/ornek-rapor-anomali-sentetik.html` |
| Karar kapısı yeni yöntemle (1.000'er tekrar, 40 gün) | Tetiklenen etkisiz alarm kapıyı 0/1.000 geçti; sağlam alarm 957/1.000 doğrulandı (önce 958); etkisiz rastgele alarm 12/1.000 doğrulandı (önce 23) | aynı dosya |
| Kitten bağımsız üçüncü dünya (testin içinde, ortak gün şoklu) | 600 etkisiz denemede oran yüzde 5'in üstünde değil; etkili dünyada güç eski yöntemden düşük değil | `tests/test_event_inference.py` (6 test) |
| Alarm teşhisi belirsiz ya da yapılamamışken koşulsuz doğrulama | Önce kapı `pass` veriyordu (yeniden üretildi). Şimdi yalnız açık "bağ görülmedi" geçer; belirsiz (`inconclusive`) ya da yapılamamış (`not_run`) teşhiste karar en fazla `confirmed_conditional` | `tests/test_review_findings.py::test_finding4_*` (2 test) |

Sınırlar: (1) Ölçümler sentetik dünyalardadır; gerçek veride kümelenme farklıysa oranlar
değişebilir, bu yüzden her plan için `svk audit` yine gerekir. (2) Yeni testte üçüncü bağımsız
dünyada eski yöntem gevşek değil, tutucu çıktı (yüzde 2,7 ile 3,7); yeni yöntem orada yüzde 3,5
ile 5,0 arasında kaldı ve daha güçlüydü. Yani düzeltme tek yönlü bir sıkılaştırma değil, standart
hatanın doğru hesabıdır. (3) Yarış farkı ve alarm teşhisi eski bootstrap ile kalır (ölçülen
oranlar 0/1.000 ve 0/2.400). (4) Günlük barlı olay planlarında alarm teşhisi çalışmadığı için
karar en fazla koşulludur. (5) 01a satırındaki güç sayıları eski yöntemle ölçülmüştür; güncel
değerler bu bölümdeki tablodadır.

## 23 Aralık: kilitte yöntem sabitleme ve raporda kullanılan yöntem

İki bulgu önce yeniden üretildi, ikisi de doğruydu.

| Bulgu | Düzeltmeden önce | Düzeltme | Kanıt |
|---|---|---|---|
| Kilit varsayılanları ve yöntem sürümünü sabitlemiyor | 23 Aralık sabahı oluşturulmuş bir kilit, aynı gün yazılım güncellenince sessizce yeni çıkarım yöntemiyle hesaplandı | Yeni kilit etkin planı (varsayılanlarla) ve yöntem sürümünü taşır, defter ikisini de kaydeder. Eski kilitlere dokunulmaz (yöntemleri için aşağıdaki üçüncü bulguya bakın). Desteklenmeyen sürüm reddedilir. Denetim dosyası etkin plan özetine de bağlıdır | `tests/test_lock_pinning.py` |
| Yarış raporunda yanlış yöntem açıklaması | Yarış hipotezi fark testiyle sınanırken rapor "kontrol katkılı" yazıyordu | Rapor satırı sonuç kayıtlarından yazılır: hipotez başına, plasebo ve alarm teşhisi için ayrı | `tests/test_lock_pinning.py::test_report_names_*` (3 durum), `::test_mixed_plan_*` |

Üçüncü bulgu (aynı akşam): ilk düzeltme, biçim 1 kilitlerin hepsini `bootstrap_t` sayıyordu.
7e565b2 sürümüyle kullanılmış bir kilit o sürümde `control_attribution` ile hesaplanmıştı; aynı
kilit ve veride 12 barlık düzeltilmiş p değeri 0,008'den 0,003'e değişiyordu. Yeniden üretildi,
bulgu doğruydu: kilit yöntem sürümünü taşımadığı için hangisinin doğru olduğu kilitten
belirlenemez, varsayım yanlıştı.

| Koşul | Sonuç | Kanıt |
|---|---|---|
| Yöntemi belirlenemeyen eski kilit varsayımla çalışmaz | Analiz ve denetim çıkış 2 ile durur (`LOCK_METHOD_AMBIGUOUS`), sayı üretilmez, kilit dosyası değişmez | `tests/test_lock_pinning.py::test_old_format_lock_without_recorded_method_is_not_run_on_an_assumption` |
| Beyan edilen yöntem o sürümün sonucunu verir | `control_attribution` beyanıyla düzeltilmiş p 0,003 / 0,003 / 0,008 (7e565b2 çıktısı); `bootstrap_t` beyanıyla 0,003 / 0,003 / 0,003 (ea7997e çıktısı) | `::test_declared_method_reproduces_the_results_of_the_version_that_used_it` (2 durum) |
| Beyan kilide ve deftere bağlı, bir kez yapılır | Değiştirilmiş ya da başka kilide ait beyan reddedilir; ikinci beyan reddedilir | `::test_declaration_is_bound_*`, `::test_declaration_is_refused_*` |
| Skor planları | Aynı belirsizlik orada da vardı (21 Aralık'ta Newey-West'ten permütasyona geçiş); aynı kural uygulanır | `::test_old_format_score_lock_is_also_undetermined` |
| Belirsizlik yoksa beyan istenmez | Yöntemi planda yazan ya da yalnız yarış hipotezi içeren eski kilit doğrudan çalışır | `::test_old_format_lock_runs_without_declaration_when_nothing_is_undetermined` |

Sınırlar: (1) Beyan, beyan edenin bildirimidir; kilitten doğrulanamaz ve rapor bunu yazar.
(2) Sabitleme yalnız plan parametrelerini ve çıkarım yöntemini kapsar. Karar kapısının kuralları
(koşullu ve güvenilmez kararlar) koddur; eski bir kilit bugünün daha sıkı karar kurallarıyla
etiketlenir, p değerleri ise değişmez. (3) Bundan sonraki her yöntem değişikliği, eski davranışı
koruyan bir plan parametresi olarak eklenmelidir; kural kodda yorum ve testle belgelidir, ama
uyulması geliştiriciye bağlıdır. (4) `examples/ornek-kilit.lock` yeni biçimde yeniden üretildi;
21 Aralık tarihli eski örnek kilit değiştirilmeden `tests/fixtures/` altında test verisi olarak
duruyor.

Dördüncü bulgu (MCP önbelleği): `run_validation` önbellek anahtarı yalnız kilit dosyasının özetini
taşıyordu. Beyan kilit dosyasını değiştirmediği için, beyandan önceki "engellendi" sonucu beyandan
sonra da, beyanla alınmış "tamamlandı" sonucu beyan silinip değiştikten sonra da yeniden
dönüyordu. İki yönde yeniden üretildi. Düzeltme: her çağrıda kilit, kayıt defteri ve beyan
yeniden doğrulanır ve doğrulamanın sonucu (etkin plan özeti, beyan, ya da hata kodu) ile veri
kümesinin sentetik bilgisi önbellek anahtarına girer. Veri yeterliliği aracının anahtarına da
etkin plan özeti eklendi. Yeni özellik eklenmedi. Kanıt: `tests/test_mcp.py::test_cache_*`
(6 durum; düzeltmeden önceki kodda altısı da kalır).

## 28 Aralık 2026: Matriks yanıtlarına göre eklenenler

Test paketi: `python -m pytest` → 161 geçti (111 eski test değişmeden, 50 yeni:
`tests/test_matriks.py`). Yöntem sürümü `2026-12-28.1`; `2026-12-23.4` ile kilitlenmiş planların
hesabı değişmedi (altın değer testleri aynı), denetim dosyaları yeniden üretilir.

| Eklenen | Bağımsız doğrulama | Durum |
|---|---|---|
| 1 dakikalık bar, UTC ve saniye altı damga | UTC damgalı dosya, bellekteki dünyayla birebir aynı sonucu verir; 07:02:30Z alarmı İstanbul 10:03 barına girer | **Geçti** |
| 30 dakika içindeki alarmlar tek olay | Elle kurulan alarm dizisinde beklenen alarmlar tutulur | **Geçti** |
| Olağan düzeye göre asgari etki (`min_effect_rel`) | Oran, döngüyle yazılmış bağımsız hesapla eşit; gömülü %40 artış yüzde 30 ile 50 arasında bir oran olarak geri bulunur; sınırın altındaki anlamlı sonuç doğrulanmaz | **Geçti** |
| Yarım gün takvimi | Erken kapanıştan sonraki barlar atılır, pencere kapanışı aşamaz, yarım gün kontrol penceresi olmaz; hatalı saat reddedilir | **Geçti** |
| Betimleyici dökümler | pandas `groupby` ile eşit; her olay tam bir gruba düşer; kararları değiştirmez | **Geçti** |
| Sabit eşikli kıyas kuralları | Döngüyle yazılmış bağımsız kural, sinyalleri birebir verir (iki kural, farklı parametreler, eksik bar, yarım gün, alarm penceresi kuralı açık ve kapalı) | **Geçti** |
| Kıyas yarışında yanlış kazanç | Etkisiz altı dünyada en fazla 1/500 | **Geçti** |
| Kıyas yarışının gücü | Kıyas 1: oynaklık +%100'de %81, +%75'te %25. Kıyas 2: +%150'de %20 | **Sınırlı**: yarış ancak büyük etkide kazanılır (bkz. matriks-uygulama 4) |
| Yarışın anlamı | Aynı oranın daha seçici hali olan, fiyat dışı bilgisi olmayan alarm Kıyas 1'i 234/500 geçer | **Bilinen sınır**: yarışı kazanmak fiyat dışı bilgiyi kanıtlamaz |
| Yön sınaması, fiyattan türeyen alarmda | 42/1.000 ve 39/1.000 | **Geçti** |
| Çevrimdışı kurulum | Ağ kapalıyken temiz ortamda kuruldu, örnek çalıştı (Linux, Python 3.13) | **Geçti**; Windows'ta denenmedi |
| Baştan sona prova | `examples/matriks/ornek_uret.py` dört planı kilitler, denetler, çalıştırır | **Geçti** |

Bu çalışmada araçta bulunan ve düzeltilen hata: yöntem denetimi sentetik dünyayı her zaman
`anomaly` olay türüyle üretiyordu. Planın olay türü farklıysa (burada `composite`) üretilen
alarmlar hiçbir hipoteze girmiyor, denetim hiçbir şey sınamadan "0 yanlış doğrulama, kriter
karşılandı" diyordu. Aynı durum veri yeterliliği hesabını da etkiliyordu. Düzeltme: dünya planın
olay türüyle üretilir; ayrıca her aile için "sınanan tekrar" sayılır ve bu sayı
`gate.min_audit_reps` altındaysa denetim yapılmamış kabul edilir. Kanıt:
`tests/test_matriks.py::test_audit_world_uses_plan_event_type_and_counts_tested`. Örnek planlar
`anomaly` türünü kullandığı için önceki örnek sonuçlar etkilenmedi.

Aynı gün dış incelemede bulunan üç tutarsızlık (üçü de kaynak koddan doğrulandı ve düzeltildi):

1. Yanlış doğrulama oranı komut satırı ve JSON'da toplam tekrar, karar kapısında sınanan tekrar
   üzerinden hesaplanıyordu. Artık tek bir işlev (`simulation.audit_row`) dört yerde de kullanılır;
   payda her yerde sınanan tekrar sayısıdır.
2. Hiçbir tekrarın sınanmadığı denetimi karar kapısı engelliyor, ama HTML tablosu ve komut satırı
   "%0, kriter karşılandı" gösterebiliyordu. Artık oran yazılmaz, durum "Sınanmadı"dır.
3. Denetim sayımı `reject_below_min_effect` kararını da yanlış doğrulama sayıyordu; ana analiz bunu
   doğrulama saymaz. Sayım artık ana analizle aynı kuralı kullanır (`simulation.is_confirmation`).

Kanıt: `tests/test_matriks.py::test_audit_rate_is_the_same_everywhere`,
`::test_empty_audit_never_looks_passed`, `::test_below_min_effect_is_not_counted_as_false_confirmation`
(beşi de düzeltmeden önceki kodda kalır). Test paketi 166 geçti.

## Henüz yapılmayanlar

Gerçek Quantex verisiyle tekrar (madde 02), kurum devri (madde 06), paketin lisansı, Windows'ta
kurulum denemesi, gerçek alarm verisiyle çalıştırma (kurum tarafında), işlem maliyeti ve ayar
değişikliği tarihlerinin planlara yazılması.
