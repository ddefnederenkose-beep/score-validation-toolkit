"""Tek calistirici. Komut satiri, MCP ve simulasyon ayni ``analyze`` islevini cagirir."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

from . import SCHEMA_VERSION, __version__
from .event import alarm_origin, fixed_rival_events, Grid, drop_overlaps, event_effects, placebo_frames, rival_events
from .io import load_prices, load_signals, locate
from .lock import LockError, load_lock, plan_hash, sha256_file
from .score import cross_sections, staleness, symbol_permutation_p
from .stats import cluster_boot_diff, event_test, holm, newey_west, rng_for, side_p



def _member(h, k, res, extra=None):
    m = {"hypothesis": h["id"], "horizon": k, "primary": k == h["primary"], "family": h["family"],
         "target": h["target"], "direction": h["direction"], **res}
    m.update(extra or {})
    return m


PLACEBO_LABEL = {"pre": "Sinyalden önceki pencere", "symbol": "Aynı an, başka hisse",
                 "day": "Aynı hisse ve saat, bir önceki gün"}


def _event_placebos(grid, ev, h, plan) -> list[dict]:
    """Ana ufukta uc negatif kontrol. Aile ici Holm ile, cift tarafli."""
    inf, g = plan["inference"], plan["gate"]
    k = h["primary"]
    rows = []
    for name, f in placebo_frames(grid, ev, k).items():
        eff = event_effects(grid, f, h["target"], k, plan) if len(f) else None
        ok = (eff["reason"] == "") if eff is not None else None
        r = event_test(eff, ok, inf, rng_for(inf["seed"], f"placebo|{h['id']}|{name}"),
                       "two_sided") if eff is not None else {"n": 0, "p": None, "effect": None}
        rows.append({"hypothesis": h["id"], "kind": name, "horizon": k, "n": r["n"], "method": inf["event_method"],
                     "effect": r["effect"], "p": r["p"],
                     "tested": r["p"] is not None and r["n"] >= g["placebo_min_events"]})
    adj = holm([r["p"] if r["tested"] else None for r in rows])
    for r, a in zip(rows, adj):
        r["p_adj"] = a if r["tested"] else None
        r["status"] = "not_run" if not r["tested"] else ("fail" if a <= g["placebo_alpha"] else "pass")
    return rows


def _fpr_check(code, label, k, reps, alpha, min_reps, tested=None):
    """Bir yanlis dogrulama sayimini kapi satirina cevirir. Dosyadaki oran ve aralik alanlarina
    guvenilmez; sayimdan yeniden hesaplanir."""
    from .simulation import audit_row
    r = audit_row(int(k), int(reps), alpha, tested)     # komut satiri ve raporla ayni payda, ayni yorum
    den = r["denominator"]
    base = (f'{r["false_rejects"]}/{den} = %{r["rate"] * 100:.1f} (kriter %{alpha * 100:g}; %95 aralık '
            f'%{r["ci"][0] * 100:.1f} – %{r["ci"][1] * 100:.1f})' if den else "Oran hesaplanamadı.")
    if int(reps) < min_reps:
        status, why = "not_run", f"Tekrar sayısı yetersiz: en az {min_reps} gerekir. "
    elif den < max(min_reps, 1):
        # sinanmayan tekrar yanlis dogrulama uretemez: "0 yanlis dogrulama" burada kanit degildir
        status, why = "not_run", (f"Denetim dünyasında bu aile yalnızca {den} tekrarda sınanabildi "
                                  f"(en az {min_reps} gerekir); kalanlarda veri yetersiz kaldı. Sayım kanıt sayılmaz. ")
    elif r["statistical"] == "above":
        status, why = "fail", "Aralığın tamamı kriterin üstünde: yöntem bu dünyada fazla doğruluyor. "
    elif r["criterion"] == "not_met":
        status, why = "criterion_not_met", ("Kabul kriteri karşılanmadı: gözlenen oran kriterin üstünde. "
                                            "İstatistiksel olarak kriterden ayırt edilemiyor. ")
    else:
        status, why = "pass", ("Kabul kriteri karşılandı. " if r["statistical"] == "below" else
                               "Kabul kriteri karşılandı; aralık kriteri içeriyor. ")
    return {"code": code, "label": label, "status": status, "detail": why + base,
            "criterion": r["criterion"], "statistical": r["statistical"]}


def check_audit(audit: dict, plan_sha256: str, meta: dict, effective_sha256: str | None = None) -> None:
    """Yontem denetimi dosyasinin bu calistirmaya ait oldugunu dogrular; degilse InputError.

    Denetim, uretildigi kilitli plana ve yontem surumune baglidir. Kendi veride yapilan
    karistirma denetimi ayrica veri dosyalarinin ozetlerine baglidir. Baska bir planin, baska
    bir surumun ya da baska bir verinin denetimi bu sonucu destekleyemez."""
    from . import METHOD_VERSION
    from .io import InputError
    b = audit.get("binding")
    if not isinstance(b, dict):
        raise InputError("AUDIT_UNBOUND", "yontem denetimi dosyasinda baglama bilgisi yok; "
                                          "svk audit ile bu kilit icin yeniden uretin")
    if b.get("plan_sha256") != plan_sha256:
        raise InputError("AUDIT_PLAN_MISMATCH", "yontem denetimi baska bir plan icin uretilmis "
                                                f"(denetim: {b.get('plan_id')})")
    if effective_sha256 is not None and b.get("effective_sha256") != effective_sha256:
        raise InputError("AUDIT_PLAN_MISMATCH", "yontem denetimi ayni planin baska parametre ya da yontemle "
                                                "kilitlenmis hali icin uretilmis; svk audit ile yeniden uretin")
    if b.get("method_version") != METHOD_VERSION or b.get("schema_version") != SCHEMA_VERSION:
        raise InputError("AUDIT_VERSION_MISMATCH", "yontem denetimi baska bir yontem surumuyle uretilmis; "
                                                   "svk audit ile yeniden uretin")
    dp = audit.get("data_placebo")
    if dp is not None:
        d = dp.get("binding") or {}
        if (d.get("signals_sha256"), d.get("prices_sha256")) != (meta["signals_sha256"], meta["prices_sha256"]) \
                or d.get("calendar_sha256") != meta.get("calendar_sha256"):
            raise InputError("AUDIT_DATA_MISMATCH", "kendi veride karistirma denetimi baska veri dosyalariyla yapilmis")


def evaluate_gate(plan: dict, res: dict, audit: dict | None) -> dict:
    """Yontem denetimini tek bir duruma indirger.

    fail: bir denetim kaldi (karar 'confirmed_unreliable' olur).
    partial: kalan yok, ama bir denetim yapilmadi ya da kabul kriteri karsilanmadi (karar
    'confirmed_conditional' olur; kosulsuz dogrulama verilmez).
    pass: gereken butun denetimler yapildi ve gecti.

    Kural planda kilitlidir. Gecmek yontemin dogrulugunu kanitlamaz; yalnizca bilinen hata
    turlerinin gorulmedigini soyler."""
    g = plan["gate"]
    if not g["enabled"]:
        return {"status": "partial", "checks": [{
            "code": "GATE_OFF", "label": "Karar kapısı", "status": "not_run",
            "detail": "Planda kapatılmış. Yöntem denetimi karara bağlanmadığı için koşulsuz doğrulama verilmez."}]}
    checks = []
    worlds = (audit or {}).get("null_worlds", {})
    gate_worlds = (audit or {}).get("gate_worlds") or list(worlds)
    fams = plan["families"]
    seen = set()
    for name in gate_worlds:
        for fam, r in worlds.get(name, {}).get("families", {}).items():
            if fam not in fams:
                continue
            seen.add(fam)
            checks.append(_fpr_check("SYNTHETIC_NULL", f"Etkisiz sentetik dünya: {name} (aile {fam})",
                                     r["false_rejects"], worlds[name]["reps"], fams[fam]["alpha"], g["min_audit_reps"],
                                     r.get("tested_reps")))
    for fam in fams:
        if fam not in seen:
            checks.append({"code": "SYNTHETIC_NULL", "label": f"Etkisiz sentetik dünya (aile {fam})", "status": "not_run",
                           "detail": "Yöntem denetimi dosyası verilmedi." if not worlds else
                           "Denetim dosyasında bu aile için sonuç yok."})
    if plan["signal_kind"] == "score":
        dp = (audit or {}).get("data_placebo")
        got = set()
        for fam, r in (dp or {}).get("families", {}).items():
            if fam in fams:
                got.add(fam)
                checks.append(_fpr_check("DATA_SHUFFLE", f"Kendi veride kesit içi karıştırma (aile {fam})",
                                         r["false_rejects"], dp["reps"], fams[fam]["alpha"], g["min_audit_reps"],
                                         r.get("tested_reps")))
        for fam in fams:
            if fam not in got:
                checks.append({"code": "DATA_SHUFFLE", "label": f"Kendi veride kesit içi karıştırma (aile {fam})",
                               "status": "not_run", "detail": "Denetim çalıştırılmadı."})
    for r in res.get("placebo", []):
        checks.append({"code": "PLACEBO_" + r["kind"].upper(),
                       "label": f'{PLACEBO_LABEL[r["kind"]]} ({r["hypothesis"]})', "status": r["status"],
                       "detail": "Yeterli sahte olay yok." if r["status"] == "not_run" else
                       f'{r["n"]} sahte olay, düzeltilmiş p = {r["p_adj"]:.3f}'})
    # alarm teshisi: gerekli oldugu planlarda (rakipsiz, kontrollu hedef) yalnizca acik bir
    # "bag gorulmedi" sonucu gecer. Belirsiz ya da yapilamamis teshis kosulsuz dogrulamaya yetmez.
    for o in res.get("origin", []):
        if not o["gated"]:
            continue
        label = f'Alarmın kaynağı ({o["event_type"]})'
        if o["verdict"] == "not_run":
            checks.append({"code": "ALARM_ORIGIN", "label": label, "status": "not_run",
                           "detail": "Teşhis yapılamadı (günlük veri ya da 20'den az olay). Alarmın fiyat "
                                     "hareketinden türeyip türemediği bilinmiyor."})
            continue
        b = next(x for x in o["lags"] if x["lag"] == o["best_lag"])
        txt = {"price_derived": "Alarm, fiyat hareketinin kendisinden büyük ölçüde tahmin edilebiliyor; kontrol "
                                "pencereleriyle ölçülen etki alarma atfedilemez. Yarış planı (versus) gerekir.",
               "not_detected": "Alarm ile o andaki fiyat hareketi arasında belirgin bir bağ görülmedi.",
               "unclear": "Zayıf bir bağ var; alarmın fiyat hareketinden türemediği söylenemiyor."}[o["verdict"]]
        checks.append({"code": "ALARM_ORIGIN", "label": label,
                       "status": {"price_derived": "fail", "not_detected": "pass", "unclear": "inconclusive"}[o["verdict"]],
                       "detail": f'AUC = {b["auc"]:.2f}. {txt}'})
    st = {c["status"] for c in checks}
    status = "fail" if "fail" in st else ("partial" if st & {"not_run", "criterion_not_met", "inconclusive"} or not checks else "pass")
    return {"status": status, "checks": checks}


def analyze(plan: dict, panel, sig: pd.DataFrame, *, light: bool = False, placebo: bool | None = None) -> dict:
    """Dogrulanmis plan, Panel ve sinyal tablosundan butun hipotez sonuclarini uretir.

    ``light`` simulasyon icindir: ayni kararlar, daha az ayrinti.
    """
    grid = Grid(panel, plan)
    loc = locate(sig, panel, plan)
    inf = plan["inference"]
    members, flow, decay, placebos, origin, breakdowns = [], {}, [], [], {}, []
    if placebo is None:
        placebo = not light
    kmax = max(k for h in plan["hypotheses"] for k in h["horizons"])
    if plan["signal_kind"] == "event":
        grid.mark_events(loc, kmax)
        for h in plan["hypotheses"]:
            ev = drop_overlaps(loc[loc["event_type"] == h["event_type"]], kmax)
            rival, theta, rinfo = None, None, None
            if h.get("versus") == "naive_trigger":
                rival, theta = rival_events(grid, ev, kmax)
            elif h.get("versus"):
                rival, rinfo = fixed_rival_events(grid, ev, kmax, plan, h["versus"] == "range_volume_rule")
                if rinfo.get("no_volume"):
                    from .io import InputError
                    raise InputError("RIVAL_NEEDS_VOLUME", f"{h['id']}: hacim kosullu kiyas kurali icin fiyat "
                                                           "dosyasinda sifirdan buyuk hacim degerleri gerekir")
            # negatif kontroller: yalnizca kontrollu hedefte ve rakipsiz olcumde anlamlidir
            gated = h["target"] != "car" and rival is None
            if placebo and plan["gate"]["enabled"] and gated:
                placebos += _event_placebos(grid, ev, h, plan)
            if placebo:
                # alarm teshisi: yalnizca alarm ani ve oncesindeki fiyatlar; olay turu basina bir kez
                o = origin.get(h["event_type"])
                if o is None:
                    o = origin[h["event_type"]] = {
                        "event_type": h["event_type"], "gated": False,
                        **alarm_origin(grid, ev, plan, rng_for(inf["seed"], f"origin|{h['event_type']}"))}
                o["gated"] = o["gated"] or (gated and plan["gate"]["enabled"])
            for k in h["horizons"]:
                eff = event_effects(grid, ev, h["target"], k, plan)
                ok = eff["reason"] == ""
                if not light and k == h["primary"]:
                    from .health import event_breakdowns
                    breakdowns += [{"hypothesis": h["id"], "horizon": k, **b}
                                   for b in event_breakdowns(ev, eff, panel, plan)]
                if rival is not None:
                    # yaris: gercek alarmlarin ortalama etkisi - basit rakip kuralin ortalama etkisi
                    reff = event_effects(grid, rival, h["target"], k, plan)
                    rok = reff["reason"] == ""
                    res = cluster_boot_diff(eff.loc[ok, "effect"], eff.loc[ok, "day"],
                                            reff.loc[rok, "effect"], reff.loc[rok, "day"],
                                            n_resamples=inf["n_resamples"], block_days=inf["block_days"],
                                            rng=rng_for(inf["seed"], f"{h['id']}|{k}"),
                                            direction=h["direction"])
                    a_ok, r_ok = ev[ok.to_numpy()], rival[rok.to_numpy()]
                    if rinfo is None:
                        key = lambda d: set(zip(d["s"], d["row"], d["ca"]))  # noqa: E731
                        shared = len(key(a_ok) & key(r_ok))
                        near = None
                    else:
                        # sabit kuralda rakip bar birkac fiyat barini kapsar: alarm, rakip barin
                        # icinde ya da kapanisindan sonraki bir rakip bar suresi icinde caldiysa
                        # ikisi ayni hareketi isaret ediyor sayilir
                        mb = plan["rival"]["bar_minutes"] // plan["bar_minutes"]
                        rk = {}
                        for s_, r_, c_ in zip(r_ok["s"], r_ok["row"], r_ok["ca"]):
                            rk.setdefault((s_, r_), []).append(c_)
                        near = np.array([any(c - mb < ca_ <= c + mb for c in rk.get((s_, r_), ()))
                                         for s_, r_, ca_ in zip(a_ok["s"], a_ok["row"], a_ok["ca"])], bool)
                        ak = {}
                        for s_, r_, c_ in zip(a_ok["s"], a_ok["row"], a_ok["ca"]):
                            ak.setdefault((s_, r_), []).append(c_)
                        shared = int(sum(any(c - mb < ca_ <= c + mb for ca_ in ak.get((s_, r_), ()))
                                         for s_, r_, c in zip(r_ok["s"], r_ok["row"], r_ok["ca"])))
                    distinct = int(min(ok.sum(), rok.sum()) - shared)
                    mind = plan["control"]["rival_min_distinct"]
                    short = False
                    if rinfo is None:
                        same_rule = distinct < mind
                    else:
                        # sabit kuralin sinyal sayisi alarm sayisindan cok farkli olabilir. Iki kume
                        # ancak iki tarafta da ayrisan olay azsa "ayni kural" sayilir; rakip kural
                        # planda istenen asgari olay sayisina ulasmiyorsa fark sinanamaz.
                        distinct = int(max((~near).sum(), rok.sum() - shared))
                        same_rule = bool((~near).sum() < mind and rok.sum() - shared < mind)
                        short = bool(rok.sum() < h["min_events"])
                    if same_rule and res["effect"] is not None:
                        # alarm ile rakip neredeyse ayni barlarda: fark birkac olaya dayanir,
                        # guvenilir bir test kurulamaz. Alarm rakibi gecmis sayilmaz.
                        res.update(p=1.0, t=None, se=None, ci=None)
                    if short:
                        res.update(p=None, t=None, se=None, ci=None)
                    members.append(_member(h, k, res, {
                        "method": "bootstrap_diff", **({"force_status": "insufficient_data"} if short else {}),
                        "unit": "getiri" if "car" in h["target"] else "bar oynakligi",
                        "excluded": dict(Counter(eff.loc[~ok, "reason"])), "n_in": len(eff),
                        "mean_controls": float(eff.loc[ok, "n_controls"].mean()) if ok.any() else None,
                        "versus": {**({"rule": "naive_trigger", "threshold": theta,
                                      "lookback_bars": plan["control"]["trigger_lookback_bars"]} if rinfo is None
                                     else {"rule": h["versus"], **rinfo,
                                           # betimleyici: rakip kuralin calmadigi anlardaki alarmlar
                                           "n_alarm_only": int((~near).sum()),
                                           "effect_alarm_only": float(eff.loc[ok, "effect"].to_numpy()[~near].mean())
                                           if (~near).any() else None}),
                                   "n_rival": int(rok.sum()),
                                   "effect_alarm": float(eff.loc[ok, "effect"].mean()) if ok.any() else None,
                                   "effect_rival": float(reff.loc[rok, "effect"].mean()) if rok.any() else None,
                                   "shared": shared, "distinct": distinct, "same_rule": bool(same_rule),
                                   "rival_short": short}}))
                    continue
                res = event_test(eff, ok, inf, rng_for(inf["seed"], f"{h['id']}|{k}"), h["direction"])
                excl = dict(Counter(eff.loc[~ok, "reason"]))
                extra_rel = {}
                if "control" in h["target"] and ok.any() and res["effect"] is not None:
                    # goreli etki: ortalama etki / kontrol pencerelerindeki olagan duzey
                    lvl = float(eff.loc[ok, "control_level"].mean())
                    extra_rel = {"control_level": lvl, "effect_rel": res["effect"] / lvl if lvl > 0 else None}
                members.append(_member(h, k, res, {"unit": "getiri" if "car" in h["target"] else "bar oynakligi",
                                                   "method": inf["event_method"], **extra_rel,
                                                   "excluded": excl, "n_in": len(eff),
                                                   "mean_controls": float(eff.loc[ok, "n_controls"].mean()) if ok.any() and "control" in h["target"] else None}))
    else:
        for h in plan["hypotheses"]:
            sub = loc[loc["signal_id"] == h["signal_id"]] if h.get("signal_id") else loc
            sign = -1.0 if h.get("higher_is") == "bad" else 1.0
            cs = cross_sections(grid, sub, h["horizons"], plan, sign)
            col = "ic" if h["target"] == "ic" else "spread"
            if len(h["horizons"]) > 1 and not light:
                # sonumlenme: butun ufuklarin hesaplanabildigi ortak kesitlerde ortalama
                piv = cs[cs["status"] == ""].pivot(index=["row", "ce"], columns="k", values=col)
                piv = piv.reindex(columns=h["horizons"]).dropna()
                decay.append({"hypothesis": h["id"], "target": h["target"], "n_common": int(len(piv)),
                              "rows": [{"k": int(k), "mean": float(piv[k].mean()) if len(piv) else None,
                                        "n_own": int(((cs["k"] == k) & (cs["status"] == "")).sum())}
                                       for k in h["horizons"]]})
            for k in h["horizons"]:
                g = cs[cs["k"] == k]
                good = g[g["status"] == ""]
                daily = good.groupby("day")[col].mean()
                res = {"n": int(len(good)), "n_days": int(len(daily)), "effect": None, "se": None,
                       "t": None, "p": None, "ci": None}
                if len(daily):
                    lag = (k - 1 if panel.daily else 0) if inf["hac_lag"] == "horizon_minus_1" else int(inf["hac_lag"])
                    m, se = newey_west(daily.to_numpy(), lag, inf["hac_small_sample"])
                    res["effect"] = m
                    if len(daily) >= 3 and se > 0:
                        from scipy.stats import t as tdist
                        q = float(tdist.ppf(0.975, len(daily) - 1))
                        res.update(se=se, t=m / se, p=side_p(m / se, len(daily) - 1, h["direction"]),
                                   ci=[m - q * se, m + q * se])
                        if inf["score_method"] == "symbol_permutation":
                            res["p_newey_west"] = res["p"]
                            res["p"] = symbol_permutation_p(
                                cs.attrs["mats"][k], h["target"], lag, inf["hac_small_sample"],
                                inf["n_resamples"], rng_for(inf["seed"], f"{h['id']}|{k}"), h["direction"])
                    res["hac_lag"] = lag
                    res["mean_names"] = float(good["n"].mean())
                members.append(_member(h, k, res, {"unit": "IC" if col == "ic" else "getiri",
                                                   "method": inf["score_method"],
                                                   "excluded": dict(Counter(g.loc[g["status"] != "", "status"])),
                                                   "n_in": len(g)}))
    # --- kararlar: asgari ornek kapisi, sonra aile icinde Holm ----------------------------------
    hyp = {h["id"]: h for h in plan["hypotheses"]}
    for m in members:
        h = hyp[m["hypothesis"]]
        need_n = h["min_events"] if plan["signal_kind"] == "event" else 0
        if m.pop("force_status", None) or m["n_days"] < h["min_days"] or m["n"] < need_n:
            m["status"] = "insufficient_data"
            m["p_used"] = None
        elif m["p"] is None:
            m["status"] = "not_computable"
            m["p_used"] = None
        else:
            m["status"] = "tested"
            m["p_used"] = m["p"]
    for fam, f in plan["families"].items():
        idx = [i for i, m in enumerate(members) if m["family"] == fam]
        raw = [members[i]["p_used"] for i in idx]
        adj = holm(raw) if f.get("adjust", "holm") == "holm" else [1.0 if p is None else p for p in raw]
        for i, a in zip(idx, adj):
            m = members[i]
            m["p_adj"] = a if m["status"] == "tested" else None
            m["alpha"] = f["alpha"]
            if m["status"] == "tested":
                m["decision"] = "reject" if a <= f["alpha"] else "no_reject"
            else:
                m["decision"] = m["status"]
            me = hyp[m["hypothesis"]].get("min_effect")
            if m["decision"] == "reject" and me is not None and abs(m["effect"]) < me:
                m["decision"] = "reject_below_min_effect"
            mr = hyp[m["hypothesis"]].get("min_effect_rel")
            if m["decision"] == "reject" and mr is not None and (
                    m.get("effect_rel") is None or abs(m["effect_rel"]) < mr):
                m["decision"] = "reject_below_min_effect"
    out = {"members": members, "any_reject": any(m["decision"] == "reject" for m in members),
           "placebo": placebos, "origin": list(origin.values())}
    if light:
        return out
    r = loc["reason"]
    flow = {"rows_valid": int(len(loc)), "located": int((r == "").sum()),
            "excluded_at_location": dict(Counter(r[r != ""]))}
    out["flow"] = flow
    from .health import event_health, event_profile, score_health
    if plan["signal_kind"] == "score":
        out["staleness"] = staleness(sig)
        out["decay"] = decay
        out["health"] = {"scores": score_health(sig)}
    else:
        out["event_types"] = dict(Counter(loc["event_type"]))
        out["breakdowns"] = breakdowns
        out["health"] = {"events": event_health(loc, panel),
                         "profile": {et: event_profile(grid, drop_overlaps(loc[loc["event_type"] == et], kmax))
                                     for et in sorted({h["event_type"] for h in plan["hypotheses"]})}}
    return out


def _headline(members: list[dict]) -> str:
    prim = [m for m in members if m["primary"]]
    if any(m["decision"] == "reject" for m in prim):
        return "confirmed"
    if prim and all(m["decision"] == "insufficient_data" for m in prim):
        return "insufficient_data"
    if any(m["decision"] in {"not_computable", "insufficient_data"} for m in prim):
        return "partly_insufficient"
    return "not_confirmed"


def run(*, lock_path=None, plan_path=None, signals, prices, exploratory: bool = False,
        synthetic: bool = False, audit: dict | None = None, calendar=None) -> dict:
    """Dosyalardan tam calistirma. Kilit denetimi basarisizsa sonuc uretmez; ``blocked``
    durumunda bir sonuc nesnesi dondurur (rapor kirmizi uyariyla yazilir)."""
    import json

    from .contracts import validate_plan
    from . import METHOD_VERSION
    meta = {"svk_version": __version__, "schema_version": SCHEMA_VERSION, "method_version": METHOD_VERSION,
            "python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__,
            "data_label": "SENTETİK" if synthetic else "GERÇEK",
            "signals_sha256": sha256_file(signals), "prices_sha256": sha256_file(prices),
            "signals_name": Path(signals).name, "prices_name": Path(prices).name}
    if calendar:
        meta.update(calendar_name=Path(calendar).name, calendar_sha256=sha256_file(calendar))
    if exploratory:
        plan = validate_plan(json.loads(Path(plan_path).read_text(encoding="utf-8")))
        lock = {"state": "exploratory", "plan_id": plan["plan_id"]}
    else:
        try:
            plan, info = load_lock(lock_path, plan_path)
            lock = {"state": "locked", **info}
        except LockError as e:
            return {"status": "blocked", "meta": meta, "decision": "blocked",
                    "lock": {"state": "blocked", "code": e.code, "message": str(e), **e.detail}}
    if audit is not None:
        raw = json.loads(Path(plan_path).read_text(encoding="utf-8")) if exploratory else None
        check_audit(audit, plan_hash(raw) if exploratory else lock["plan_sha256"], meta,
                    plan_hash(plan) if exploratory else lock["effective_sha256"])
    panel, pq = load_prices(prices, plan, calendar)
    sig, sq = load_signals(signals, plan)
    res = analyze(plan, panel, sig)
    res.update(status="completed", meta=meta, lock=lock, plan=plan,
               quality={"prices": pq, "signals": sq}, decision=_headline(res["members"]))
    if audit is not None:
        res["audit"] = audit
    # kosulsuz 'confirmed' yalnizca gereken butun denetimler yapilip gectiginde verilir
    res["gate"] = evaluate_gate(plan, res, audit)
    if res["decision"] == "confirmed" and res["gate"]["status"] != "pass":
        res["decision"] = "confirmed_unreliable" if res["gate"]["status"] == "fail" else "confirmed_conditional"
    if exploratory:
        res["decision"] = "exploratory_" + res["decision"]
    return res
