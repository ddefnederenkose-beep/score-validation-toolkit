"""Sinyal dogrulama kiti (svk)."""

__version__ = "0.1.0a1"
SCHEMA_VERSION = "0.1-taslak"
# Cikarim ya da karar kurali degistiginde artirilir. Yontem denetimi dosyasi bu surume baglidir:
# eski yontemle uretilmis bir denetim, yeni yontemin sonucunu destekleyemez.
METHOD_VERSION = "2026-12-28.1"
# Kilit (bicim 2), olusturuldugu andaki yontem surumunu ve varsayilanlariyla birlikte etkin plani
# tasir. Asagidaki kume, bu yazilimin kilitteki parametrelerle ayni hesabi yeniden uretebildigi
# kilit yontem surumleridir. Bir hesap degisikligi, eski davranisi koruyan bir plan parametresi
# olarak eklenir (contracts.LEGACY_DEFAULTS); bu mumkun degilse eski surum bu kumeden cikarilir
# ve o kilitler sessizce farkli hesaplanmak yerine reddedilir.
#
# Bicim 1 kilitler (23 Aralik oncesi) yontem surumu tasimaz. Hangi yazilim surumuyle
# kullanildiklari kilitten anlasilamaz; sonucu etkileyen bir varsayilan o donemde degistiyse
# varsayim yapilmaz, acik beyan istenir (lock.FORMAT1_CHOICES).
# 2026-12-28.1: olagan duzeye gore asgari etki (min_effect_rel), sabit esikli kiyas kurallari
# (range_rule, range_volume_rule), yarim gun takvimi ve betimleyici dokumler eklendi. Hepsi yeni plan
# alanlari ya da yeni girdilerdir; 2026-12-23.4 ile kilitlenmis bir planin hesabi degismedi
# (altin deger testleri ayni). Denetim dosyalari yine de guncel surume baglidir ve yeniden uretilir.
SUPPORTED_LOCK_METHODS = frozenset({METHOD_VERSION, "2026-12-23.4"})
