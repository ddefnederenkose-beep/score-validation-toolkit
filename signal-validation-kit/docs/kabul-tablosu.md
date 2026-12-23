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

Sonuç ve açık madde: anomali örneğinin planında rastgele alarm dünyasının yanlış doğrulama oranı
nihai denetimde 102/2.000 = yüzde 5,1 (aralık yüzde 4,2 ile 6,2) ölçüldü. İstatistiksel olarak
yüzde 5'ten ayırt edilemiyor, ama kabul kriterini karşılamıyor. Bu yüzden olay (alarm) planlarında
eşiği geçen sonuç şu an en fazla `confirmed_conditional` olabiliyor. Koşulsuz doğrulama için ya
çıkarım biraz daha tutucu hale getirilmeli ya da kabul kriteri belirsizliği hesaba katacak
biçimde yeniden tanımlanmalı; ikisi de yöntem kararıdır ve henüz verilmedi. Skor planlarında
oranlar kriterin altında (3/200 ve 8/200).

## Henüz yapılmayanlar

Gerçek Quantex verisiyle tekrar (madde 02), kurum devri (madde 06), Claude masaüstü ile MCP
denemesi, yarım gün seans saatleri, paketin lisansı, alarm kuralına göre kurulmuş rakip (01c-2).
