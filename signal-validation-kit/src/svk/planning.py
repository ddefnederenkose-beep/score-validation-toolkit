"""Veriye bakmadan once: plan denetcisi ve veri yeterliligi hesabi.

Plan denetcisi semayi degil *tasarimi* sinar: gecerli bir plan yine de hic reddedemeyecek, gucu
dusuk ya da yanlis yoruma acik olabilir. Bulgular kilitten once okunur; kilitli plani degistirmez.

Veri yeterliligi, planin kendisiyle ve verilen boyutlarla (hisse, gun, alarm sikligi) sentetik
dunyalar uretir ve butun karar surecini calistirir. Cevap "bu etki bu kadar gunde yuzde kac
olasilikla yakalanir" bicimindedir; gercek veriye iliskin bir vaat degildir.
"""

from __future__ import annotations

import numpy as np

from .simulation import power_curve


def _f(code, level, text):
    return {"code": code, "level": level, "text": text}


def lint_plan(plan: dict) -> list[dict]:
    """Dogrulanmis plan icin bulgu listesi. level: error (bu haliyle anlamli sonuc uretemez),
    warn (sonucu zayiflatir), info (bilincli secimse sorun degil)."""
    out = []
    kind, bm = plan["signal_kind"], plan["bar_minutes"]
    hyps, inf = plan["hypotheses"], plan["inference"]
    oh, om = (int(x) for x in plan["session"]["open"].split(":"))
    ch, cm = (int(x) for x in plan["session"]["close"].split(":"))
    bars = 1 if bm == 1440 else ((ch * 60 + cm) - (oh * 60 + om)) // bm

    for fam, f in plan["families"].items():
        members = sum(len(h["horizons"]) for h in hyps if h["family"] == fam)
        if not members:
            out.append(_f("EMPTY_FAMILY", "info", f"Aile {fam} tanımlı ama hiçbir hipotez kullanmıyor."))
            continue
        need = f["alpha"] / members if f.get("adjust", "holm") == "holm" else f["alpha"]
        floor = 1.0 / (inf["n_resamples"] + 1)
        if floor > need:
            out.append(_f("CANNOT_REJECT", "error",
                          f"Aile {fam}: {members} sınama için en küçük düzeltilmiş eşik {need:.4f}, ama "
                          f"{inf['n_resamples']} yeniden örnekleme ile ulaşılabilen en küçük p {floor:.4f}. "
                          "Bu plan ne bulursa bulsun doğrulama veremez. inference.n_resamples değerini "
                          f"en az {int(np.ceil(members / f['alpha']))} yapın ya da sınama sayısını azaltın."))
        elif floor > need / 5:
            out.append(_f("COARSE_P", "warn",
                          f"Aile {fam}: yeniden örnekleme sayısı ({inf['n_resamples']}) düzeltilmiş eşiğe "
                          f"({need:.4f}) göre az; p değeri kaba adımlarla hesaplanır. Sayıyı artırın."))
        if members > 6:
            out.append(_f("MANY_TESTS", "warn",
                          f"Aile {fam} içinde {members} sınama var (her ufuk ayrı sayılır). Düzeltme her "
                          "birinin eşiğini sıkılaştırır ve gücü düşürür. Yalnızca gerçekten iddia edilen "
                          "ufukları bırakın."))
        if f["alpha"] > 0.05:
            out.append(_f("HIGH_ALPHA", "warn", f"Aile {fam}: alfa {f['alpha']} alışılmış 0,05 sınırının üstünde."))

    if not plan["gate"]["enabled"]:
        out.append(_f("GATE_OFF", "warn",
                      "Karar kapısı kapalı. Yöntem denetimi karara bağlanmaz; bu planla hiçbir sonuç "
                      "koşulsuz doğrulama alamaz, en fazla \"koşullu\" olur."))
    if not plan.get("signal_description"):
        out.append(_f("NO_DESCRIPTION", "info",
                      "signal_description boş. Raporu okuyan kişi neyin sınandığını plandan öğrenemez."))

    for h in hyps:
        hid = h["id"]
        if h["min_days"] < 20:
            out.append(_f("FEW_DAYS", "warn",
                          f"{hid}: min_days {h['min_days']}. Gün kümeli çıkarım 20 günün altında güvenilir değildir."))
        if kind == "event" and h["min_events"] < 30:
            out.append(_f("FEW_EVENTS", "warn", f"{hid}: min_events {h['min_events']}; 30'un altı kararsız sonuç verir."))
        if h["direction"] == "two_sided":
            out.append(_f("TWO_SIDED", "info",
                          f"{hid}: iki yönlü. Beklenen yön biliniyorsa tek yönlü iddia daha güçlüdür; "
                          "bilinmiyorsa bu seçim doğrudur."))
        if "min_effect" not in h and "min_effect_rel" not in h:
            out.append(_f("NO_MIN_EFFECT", "info",
                          f"{hid}: min_effect ya da min_effect_rel yok. İstatistiksel olarak anlamlı ama pratikte önemsiz bir "
                          "etki de doğrulama sayılır."))
        if bm != 1440:
            over = [k for k in h["horizons"] if k >= bars]
            if over:
                out.append(_f("HORIZON_TOO_LONG", "error",
                              f"{hid}: ufuk {over} bar, seans ise {bars} bar. Pencere tek seansın içinde "
                              "kalmak zorunda olduğundan bu ufuklarda hiçbir olay sınanamaz."))
            elif max(h["horizons"]) > bars // 2:
                out.append(_f("HORIZON_LONG", "warn",
                              f"{hid}: en uzun ufuk seansın yarısından uzun. Öğleden sonraki sinyallerin "
                              "çoğu pencere seansa sığmadığı için dışarıda kalır."))
        if kind == "event" and h["target"] != "car":
            lb = plan["control"]["lookback_days"]
            if h["min_days"] + lb > 60:
                out.append(_f("LONG_WARMUP", "info",
                              f"{hid}: kontrol pencereleri için önce {lb} gün geçmiş gerekir; min_days ile "
                              f"birlikte en az {h['min_days'] + lb} işlem günü veri olmadan sonuç çıkmaz."))
            if not h.get("versus") and plan["control"]["match"] == "time_of_day" and bm != 1440:
                out.append(_f("TRIGGER_RISK", "info",
                              f"{hid}: alarm fiyat hareketinin kendisinden türüyorsa bu ölçüm alarmı değil "
                              "hareketin devamını ölçer. Plasebo testleri bunu yakalamak için vardır; "
                              "alarm kuralı biliniyorsa yarış (versus: naive_trigger, ya da kıyas kuralı belliyse "
                              "range_rule / range_volume_rule) daha doğrudur."))
        if kind == "event" and h["target"] == "car" and h["direction"] != "two_sided":
            out.append(_f("NEEDS_DIRECTION", "info",
                          f"{hid}: yönlü getiri iddiası, sinyal dosyasında her olay için yön alanı ister."))
    if kind == "event" and any(h["target"] == "car" for h in hyps):
        if plan["abnormal_return"]["model"] == "market_adjusted":
            out.append(_f("BETA_NOT_REMOVED", "info",
                          "Anormal getiri hisse eksi endeks olarak hesaplanır; betası 1'den uzak hisselerde "
                          "piyasa hareketi sonuca sızar. market_model seçeneği bunu giderir."))
    order = {"error": 0, "warn": 1, "info": 2}
    return sorted(out, key=lambda r: order[r["level"]])


def dims_from_data(plan: dict, panel, sig) -> dict:
    """Kullanicinin verisinden sentetik dunyanin boyutlari: hisse, gun, alarm sikligi. Yalnizca
    sayilar okunur; fiyat ve sinyal degerleri dunyaya tasinmaz."""
    from .io import locate
    loc = locate(sig, panel, plan)
    ok = loc[loc["reason"] == ""]
    bench = plan.get("benchmark_symbol")
    n_sym = len([s for s in panel.symbols if s != bench])
    n_days = int(len(np.unique(ok["day"]))) if len(ok) else 0
    span = len(panel.days) if plan["bar_minutes"] != 1440 else panel.c.shape[-1]
    d = {"n_symbols": max(n_sym, 2), "n_days_data": int(span), "signal_days": n_days, "located": int(len(ok))}
    if plan["signal_kind"] == "event":
        d["event_rate"] = float(min(1.0, len(ok) / max(n_sym * max(span, 1), 1)))
    return d


def sufficiency(plan: dict, *, n_symbols: int, days: list[int], effects: list[float] | None = None,
                event_rate: float | None = None, reps: int = 100, seed: int = 303,
                target_power: float = 0.8) -> dict:
    """Etki ve gun izgarasinda guc; her etki icin hedef guce ulasan en kisa sure."""
    if plan["signal_kind"] == "event":
        if any(h["target"] == "car" for h in plan["hypotheses"] if h["horizons"]) and \
                all(h["target"] == "car" for h in plan["hypotheses"]):
            param, effects = "drift_effect", effects or [0.0001, 0.0002, 0.0004, 0.0008]
            unit = "alarm sonrası bar başına yönlü getiri"
        else:
            param, effects = "vol_effect", effects or [0.05, 0.1, 0.2, 0.3]
            unit = "alarm sonrası oynaklık artışı (0,2 = yüzde 20)"
            if any(h.get("versus") for h in plan["hypotheses"]):
                effects = [0.3, 0.6, 1.0, 1.5] if effects == [0.05, 0.1, 0.2, 0.3] else effects
        world = {"n_symbols": n_symbols, **({"event_rate": event_rate} if event_rate is not None else {})}
    else:
        param, effects = "score_ic", effects or [0.03, 0.06, 0.1, 0.15]
        unit = "skor ile sonraki getiri arasındaki sıralama korelasyonu (IC)"
        world = {"kind": "score", "n_symbols": n_symbols}
    days = sorted(set(int(d) for d in days))
    pc = power_curve(plan, world, param, list(effects), days, reps, seed)
    answers = []
    for v in effects:
        rows = [r for r in pc["rows"] if r["effect"] == v]
        hit = next((r for r in rows if r["power"] >= target_power), None)
        answers.append({"effect": v, "days_needed": hit["n_days"] if hit else None,
                        "power_at_longest": rows[-1]["power"]})
    return {"param": param, "unit": unit, "world": world, "reps": reps, "seed": seed,
            "target_power": target_power, "days": days, "rows": pc["rows"], "answers": answers}
