"""Sinyal dogrulama kiti (svk)."""

__version__ = "0.1.0a1"
SCHEMA_VERSION = "0.1-taslak"
# Cikarim ya da karar kurali degistiginde artirilir. Yontem denetimi dosyasi bu surume baglidir:
# eski yontemle uretilmis bir denetim, yeni yontemin sonucunu destekleyemez.
METHOD_VERSION = "2026-12-23.4"
# Kilit, olusturuldugu andaki yontem surumunu ve varsayilanlariyla birlikte etkin plani tasir.
# Yontem surumu sabitlenmeden once (kilit bicimi 1) olusturulmus kilitler bu surumle
# olusturulmus sayilir ve o surumun davranisiyla calisir.
LEGACY_METHOD_VERSION = "2026-12-23.2"
# Bu yazilimin, kilitteki parametrelerle ayni hesabi yeniden uretebildigi kilit yontem
# surumleri. Bir hesap degisikligi, eski davranisi koruyan bir plan parametresi olarak eklenir
# (contracts.LEGACY_DEFAULTS); bu mumkun degilse eski surum bu kumeden cikarilir ve o kilitler
# sessizce farkli hesaplanmak yerine reddedilir.
SUPPORTED_LOCK_METHODS = frozenset({LEGACY_METHOD_VERSION, METHOD_VERSION})
