# Bağımlılıklar

Geliştirme ve testlerin çalıştığı ortam (21 Aralık 2026): Python 3.13.18.

| Paket | Denenen sürüm | Lisans | Neden gerekli | Kapsam |
|---|---|---|---|---|
| numpy | 2.5.5 | BSD-3-Clause | Dizi hesapları | çekirdek |
| pandas | 3.1.2 | BSD-3-Clause | CSV okuma, saat dilimi | çekirdek |
| scipy | 1.18.1 | BSD-3-Clause | Sıralama, t dağılımı, binom aralığı | çekirdek |
| mcp | 2.4.0 | MIT | MCP sunucusu (stdio) | isteğe bağlı (`[mcp]`) |
| statsmodels | 0.15.0 | BSD-3-Clause | Holm ve HAC sonuçlarını bağımsız karşılaştırma | yalnızca test |
| pytest | 9.1.1 | MIT | Testler | yalnızca test |

Dolaylı bağımlılıklar dahil birebir sürümler `requirements-lock.txt` dosyasındadır (22 Aralık 2026,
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
