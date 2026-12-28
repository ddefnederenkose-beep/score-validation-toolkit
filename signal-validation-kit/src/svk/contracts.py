"""Plan (hipotez dosyasi) sozlesmesi: izinli alanlar, izinli degerler, dogrulama.

Plan yalnizca veri tasir. Icinden kod calistirilmaz; her secenek asagidaki sabit listelerden
secilir. Bilinmeyen alan hata sayilir, boylece yazim hatasi sessizce varsayilana dusmez.
"""

from __future__ import annotations

from . import SCHEMA_VERSION


class PlanError(ValueError):
    """Plan semaya uymuyor."""


EVENT_TARGETS = {"car", "abs_car_vs_control", "parkinson_delta_vs_control"}
SCORE_TARGETS = {"ic", "quantile_spread"}
DIRECTIONS = {"positive", "negative", "two_sided"}
ENTRY_RULES = {"next_full_bar", "same_close"}
CONTROL_MATCH = {"time_of_day", "pre_vol", "pre_vol_and_trigger_bar", "naive_trigger"}
ADJUST = {"holm", "none"}
# yaris (versus) icin rakip kurallar. naive_trigger: esigi alarm sayisina gore ayarlanan aralik
# orani. range_rule / range_volume_rule: plandaki ``rival`` bolumunde yazili sabit esikli kural.
RIVAL_RULES = {"naive_trigger", "range_rule", "range_volume_rule"}

_TOP = {
    "schema_version", "plan_id", "owner", "timezone", "signal_kind", "bar_minutes", "session",
    "benchmark_symbol", "entry", "universe", "data_cutoff", "hypotheses", "families",
    "inference", "control", "overlap", "score", "simulation", "notes", "status",
    "signal_name", "signal_description", "abnormal_return", "gate", "report", "rival",
}
_HYP = {
    "id", "event_type", "signal_id", "target", "horizons", "primary", "direction", "family",
    "min_days", "min_events", "min_effect", "min_effect_rel", "higher_is", "text", "versus",
}

DEFAULTS = {
    "entry": {"rule": "next_full_bar", "delay_seconds": 0},
    "inference": {"method": "day_cluster_bootstrap_t", "n_resamples": 999, "block_days": 1,
                  "seed": 1, "hac_lag": "horizon_minus_1", "hac_small_sample": True,
                  "score_method": "symbol_permutation",
                  "event_method": "control_attribution"},
    "control": {"match": "time_of_day", "lookback_days": 20, "min_controls": 5, "n_nearest": 5,
                "slot_window": 12, "caliper": 0.25, "trigger_lookback_bars": 6,
                "rival_min_distinct": 20},
    "overlap": {"rule": "first"},
    "gate": {"enabled": True, "placebo_alpha": 0.05, "placebo_min_events": 20, "min_audit_reps": 200},
    "abnormal_return": {"model": "market_adjusted", "estimation_days": 20, "estimation_min_days": 10},
    "score": {"min_names": 5, "n_groups": 5},
    "simulation": {"pilot_reps": 200, "final_reps": 2000, "pilot_seed": 101, "final_seed": 202},
    # yalnizca betimleyici dokumler; hicbir karari etkilemez
    "report": {"open_minutes": 30, "period_breaks": []},
    # sabit esikli kiyas kurali (versus: range_rule / range_volume_rule): rakip barin araligi
    # (yuksek - dusuk), onceki lookback_bars barin ortalamasinin range_mult katini asarsa; hacimli
    # kuralda ayrica barin hacmi onceki ortalamanin volume_mult katini asarsa
    "rival": {"bar_minutes": 5, "lookback_bars": 12, "range_mult": 3.0, "volume_mult": 3.0,
              # alarmin kendi penceresi icinde (sinyal barindan sonra, en uzun ufuk bitene kadar) calan
              # kiyas sinyali yarisa girmez: alarmin etkisi varsa o sinyal alarmin etkisini olcer
              "skip_after_alarm": True},
}


def _hm_(s: str) -> int:
    hh, mm = (int(x) for x in str(s).split(":"))
    return hh * 60 + mm


def _req(d: dict, key: str, where: str):
    if key not in d:
        raise PlanError(f"{where}: zorunlu alan eksik: {key}")
    return d[key]


# Sonradan eklenen plan alanlari icin, alan yokken gecerli olan davranisi veren deger. Kilitli
# bir planda alan eksikse (kilit, alan eklenmeden once olusturulmussa) guncel varsayilan degil
# bu deger kullanilir; boylece yazilim guncellenince eski kilidin hesabi degismez.
LEGACY_DEFAULTS = {
    ("inference", "event_method"): "bootstrap_t",      # 2026-12-23.3 ile eklendi
}


def validate_plan(plan: dict, *, legacy: bool = False) -> dict:
    """Plani dogrular ve varsayilanlari doldurulmus bir kopyasini dondurur."""
    if not isinstance(plan, dict):
        raise PlanError("plan bir JSON nesnesi olmali")
    extra = set(plan) - _TOP
    if extra:
        raise PlanError(f"plan: bilinmeyen alan(lar): {sorted(extra)}")
    if _req(plan, "schema_version", "plan") != SCHEMA_VERSION:
        raise PlanError(f"schema_version {SCHEMA_VERSION} olmali")
    p = dict(plan)
    for k in ("plan_id", "owner", "timezone"):
        if not isinstance(_req(p, k, "plan"), str) or not p[k]:
            raise PlanError(f"plan.{k} bos olmayan metin olmali")
    kind = _req(p, "signal_kind", "plan")
    if kind not in {"event", "score"}:
        raise PlanError("signal_kind 'event' ya da 'score' olmali")
    bm = _req(p, "bar_minutes", "plan")
    if not isinstance(bm, int) or bm <= 0 or bm > 1440:
        raise PlanError("bar_minutes 1..1440 arasi tam sayi olmali (gunluk = 1440)")
    ses = _req(p, "session", "plan")
    for k in ("open", "close"):
        hh, mm = (int(x) for x in str(_req(ses, k, "session")).split(":"))
        if not (0 <= hh < 24 and 0 <= mm < 60):
            raise PlanError(f"session.{k} SS:DD olmali")
    for k, dflt in DEFAULTS.items():
        merged = dict(dflt)
        if legacy:
            merged.update({key: v for (sec, key), v in LEGACY_DEFAULTS.items() if sec == k})
        given = p.get(k) or {}
        bad = set(given) - set(dflt)
        if bad:
            raise PlanError(f"plan.{k}: bilinmeyen alan(lar): {sorted(bad)}")
        merged.update(given)
        p[k] = merged
    if p["inference"]["score_method"] not in {"symbol_permutation", "newey_west"}:
        raise PlanError("inference.score_method: symbol_permutation ya da newey_west olmali")
    if p["inference"]["event_method"] not in {"control_attribution", "bootstrap_t"}:
        raise PlanError("inference.event_method: control_attribution ya da bootstrap_t olmali")
    if p["entry"]["rule"] not in ENTRY_RULES:
        raise PlanError(f"entry.rule su degerlerden biri olmali: {sorted(ENTRY_RULES)}")
    if p["entry"]["rule"] == "same_close" and bm != 1440:
        raise PlanError("same_close yalnizca gunluk barlarda kullanilir")
    rv = p["rival"]
    for key in ("bar_minutes", "lookback_bars"):
        if isinstance(rv[key], bool) or not isinstance(rv[key], int) or rv[key] <= 0:
            raise PlanError(f"rival.{key} pozitif tam sayi olmali")
    for key in ("range_mult", "volume_mult"):
        if isinstance(rv[key], bool) or not isinstance(rv[key], (int, float)) or rv[key] <= 0:
            raise PlanError(f"rival.{key} pozitif bir sayi olmali")
    if not isinstance(rv["skip_after_alarm"], bool):
        raise PlanError("rival.skip_after_alarm true ya da false olmali")
    rp = p["report"]
    if isinstance(rp["open_minutes"], bool) or not isinstance(rp["open_minutes"], int) or rp["open_minutes"] < 0:
        raise PlanError("report.open_minutes sifir ya da pozitif tam sayi (dakika) olmali")
    if not isinstance(rp["period_breaks"], list):
        raise PlanError("report.period_breaks tarih listesi olmali")
    import datetime as _dt
    try:
        brk = [_dt.date.fromisoformat(x) for x in rp["period_breaks"]]
    except (TypeError, ValueError) as e:
        raise PlanError("report.period_breaks: tarihler YYYY-AA-GG bicimde olmali") from e
    if brk != sorted(set(brk)):
        raise PlanError("report.period_breaks: tarihler artan sirada ve yinelenmeden yazilmali")
    if p["control"]["n_nearest"] < p["control"]["min_controls"]:
        raise PlanError("control.n_nearest, min_controls degerinden kucuk olamaz")
    if p["abnormal_return"]["model"] not in {"market_adjusted", "market_model"}:
        raise PlanError("abnormal_return.model 'market_adjusted' ya da 'market_model' olmali")
    if p["control"]["match"] not in CONTROL_MATCH:
        raise PlanError(f"control.match su degerlerden biri olmali: {sorted(CONTROL_MATCH)}")
    fams = _req(p, "families", "plan")
    for name, f in fams.items():
        a = _req(f, "alpha", f"families.{name}")
        if not (0 < a < 1):
            raise PlanError("alpha 0 ile 1 arasinda olmali")
        if f.get("adjust", "holm") not in ADJUST:
            raise PlanError("adjust 'holm' ya da 'none' olmali")
    hyps = _req(p, "hypotheses", "plan")
    if not hyps:
        raise PlanError("en az bir hipotez gerekli")
    seen = set()
    out = []
    for h in hyps:
        bad = set(h) - _HYP
        if bad:
            raise PlanError(f"hipotez: bilinmeyen alan(lar): {sorted(bad)}")
        h = dict(h)
        hid = _req(h, "id", "hipotez")
        if hid in seen:
            raise PlanError(f"hipotez kimligi yineleniyor: {hid}")
        seen.add(hid)
        tgt = _req(h, "target", hid)
        allowed = EVENT_TARGETS if kind == "event" else SCORE_TARGETS
        if tgt not in allowed:
            raise PlanError(f"{hid}: target su degerlerden biri olmali: {sorted(allowed)}")
        if kind == "event":
            _req(h, "event_type", hid)
        if "versus" in h:
            if h["versus"] not in RIVAL_RULES:
                raise PlanError(f"{hid}: versus su degerlerden biri olmali: {sorted(RIVAL_RULES)}")
            if kind != "event" or tgt == "car" or p["bar_minutes"] == 1440:
                raise PlanError(f"{hid}: versus yalnizca gun ici olay verisinde, kontrollu hedeflerle kullanilir")
        mr = h.get("min_effect_rel")
        if "min_effect_rel" in h and (isinstance(mr, bool) or not isinstance(mr, (int, float)) or mr <= 0):
            raise PlanError(f"{hid}: min_effect_rel pozitif bir sayi olmali (0.2 = yuzde 20)")
        if "min_effect_rel" in h and (kind != "event" or "control" not in tgt or "versus" in h):
            raise PlanError(f"{hid}: min_effect_rel yalnizca kontrollu olay hedeflerinde (abs_car_vs_control, "
                            "parkinson_delta_vs_control) ve rakipsiz olcumde kullanilir")
        hz = _req(h, "horizons", hid)
        if not hz or any((not isinstance(x, int)) or x <= 0 for x in hz):
            raise PlanError(f"{hid}: horizons pozitif tam sayi (bar adedi) listesi olmali")
        if _req(h, "primary", hid) not in hz:
            raise PlanError(f"{hid}: primary, horizons icinde olmali")
        if _req(h, "direction", hid) not in DIRECTIONS:
            raise PlanError(f"{hid}: direction su degerlerden biri olmali: {sorted(DIRECTIONS)}")
        if _req(h, "family", hid) not in fams:
            raise PlanError(f"{hid}: family tanimli degil")
        h.setdefault("min_days", 20)
        h.setdefault("min_events", 30)
        out.append(h)
    p["hypotheses"] = out
    if any(h.get("versus") in {"range_rule", "range_volume_rule"} for h in out):
        ses_len = _hm_(p["session"]["close"]) - _hm_(p["session"]["open"])
        if rv["bar_minutes"] % bm or ses_len % rv["bar_minutes"]:
            raise PlanError("rival.bar_minutes, bar_minutes degerinin tam kati olmali ve seansi tam bolmeli")
    needs_bench = kind == "event" and any(h["target"] in {"car", "abs_car_vs_control"} for h in out)
    if needs_bench and not p.get("benchmark_symbol"):
        raise PlanError("car hedefleri icin benchmark_symbol zorunlu")
    return p
