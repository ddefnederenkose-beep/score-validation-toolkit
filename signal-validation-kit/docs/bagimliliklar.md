# Bağımlılıklar

Geliştirme ve testlerin çalıştığı ortam (21-28 Aralık 2026): Python 3.13.

| Paket | Denenen sürüm | Lisans (paketin kendi beyanı) | Neden gerekli | Kapsam |
|---|---|---|---|---|
| numpy | 2.5.5 | BSD-3-Clause (ikili dağıtımda gömülü bileşenler: 0BSD, MIT, Zlib, CC0-1.0) | Dizi hesapları | çekirdek |
| pandas | 3.1.2 | BSD-3-Clause | CSV okuma, saat dilimi | çekirdek |
| scipy | 1.18.1 | BSD-3-Clause | Sıralama, t dağılımı, binom aralığı | çekirdek |
| python-dateutil | 4.0.0 | BSD-3-Clause | pandas'ın bağımlılığı (tarih ayrıştırma) | çekirdek, dolaylı |
| tzdata | 2026.6 | Apache-2.0 | pandas'ın bağımlılığı (saat dilimi veritabanı) | çekirdek, dolaylı |
| mcp | 2.4.0 | MIT | MCP sunucusu (stdio) | isteğe bağlı (`[mcp]`) |
| statsmodels | 0.15.0 | BSD-3-Clause | Holm ve HAC sonuçlarını bağımsız karşılaştırma | yalnızca test |
| pytest | 9.2.0 | MIT | Testler | yalnızca test |
| hatchling | kurulumda indirilen | MIT | Paketi derleme aracı; çalışma anında kullanılmaz | yalnızca derleme |

Çekirdek kurulum (komut satırı ve HTML rapor) yalnızca ilk beş paketi kurar; birebir sürümleri
`requirements-cekirdek.txt` dosyasındadır. Çekirdekte copyleft (GPL türü) lisanslı bir Python
paketi yoktur. numpy ve scipy'nin hazır derlenmiş dağıtımları kendi içlerinde sayısal kütüphaneler
(ör. OpenBLAS) taşır; bunların lisans metinleri ilgili paket dosyalarının içindedir ve hukuk
incelemesinde oradan okunmalıdır. HTML rapor hiçbir dış JavaScript ya da yazı tipi kütüphanesi
içermez; grafikler aracın kendi ürettiği SVG'dir.

Çevrimdışı kurulum: `python tools/cevrimdisi_paket.py --out paket --platform win_amd64 --python 3.13`
komutu internete açık bir makinede hedef işletim sistemi ve Python sürümü için kurulum klasörünü
hazırlar; klasördeki `KURULUM.txt` internetsiz kurulum adımlarını verir (28 Aralık 2026'da Linux,
Python 3.13 üzerinde ağ kapalıyken denendi; Windows ve macOS paketleri üretilebiliyor ama o
sistemlerde kurulum burada denenemedi).

MCP ve dolaylı bağımlılıklar dahil birebir sürümler `requirements-lock.txt` dosyasındadır (22 Aralık 2026,
temiz kurulumdan alındı).

Lisans bilgileri paketlerin kendi beyanlarıdır; kurum içi kullanım öncesi lisans dosyaları ayrıca
doğrulanmalıdır. Çekirdek, `mcp` kurulmadan kurulur ve çalışır.

Kod başka bir depodan kopyalanmamıştır. `score-validation-toolkit` deposu yalnızca testlerde,
salt okunur karşılaştırma ölçütü olarak çağrılır (`tests/test_quantex_method.py`).
Alphalens Reloaded, ML4T Diagnostic, Easy Event Study ve Purged Cross-Validation depoları yalnızca
yöntem okuması olarak kullanıldı; hiçbiri bağımlılık değildir ve bu ortamda kurulup
çalıştırılmadı.

**Bu paketin kendi lisansı henüz yok.** Matriks'in aracı kullanabilmesi için bir lisans ya da
yazılı izin gerekir; karar proje sahibine aittir.
