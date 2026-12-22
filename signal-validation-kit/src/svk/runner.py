"""Tek calistirici. Komut satiri, MCP ve simulasyon ayni ``analyze`` islevini cagirir."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

from . import SCHEMA_VERSION, __version__
from .event import Grid, drop_overlaps, event_effects, rival_events
from .io import load_prices, load_signals, locate
from .lock import LockError, load_lock, sha256_file
from .score import cross_sections, staleness, symbol_permutation_p
from .stats import cluster_boot_diff, cluster_boot_t, holm, newey_west, rng_for, side_p



def _member(h, k, res, extra=None):
    m = {"hypothesis": h["id"], "horizon": k, "primary": k == h["primary"], "family": h["family"],
         "target": h["target"], "direction": h["direction"], **res}
    m.update(extra or {})
    return m


def analyze(plan: dict, panel, sig: pd.DataFrame, *, light: bool = False) -> dict:
    """Dogrulanmis plan, Panel ve sinyal tablosundan butun hipotez sonuclarini uretir.

    ``light`` simulasyon icindir: ayni kararlar, daha az ayrinti.
    """
    grid = Grid(panel, plan)
    loc = locate(sig, panel, plan)
    inf = plan["inference"]
    members, flow, decay = [], {}, []
    kmax = max(k for h in plan["hypotheses"] for k in h["horizons"])
    if plan["signal_kind"] == "event":
        grid.mark_events(loc, kmax)
        for h in plan["hypotheses"]:
            ev = drop_overlaps(loc[loc["event_type"] == h["event_type"]], kmax)
            rival, theta = rival_events(grid, ev, kmax) if h.get("versus") else (None, None)
            for k in h["horizons"]:
                eff = event_effects(grid, ev, h["target"], k, plan)
                ok = eff["reason"] == ""
                if rival is not None:
                    # yaris: gercek alarmlarin ortalama etkisi - basit rakip kuralin ortalama etkisi
                    reff = event_effects(grid, rival, h["target"], k, plan)
                    rok = reff["reason"] == ""
                    res = cluster_boot_diff(eff.loc[ok, "effect"], eff.loc[ok, "day"],
                                            reff.loc[rok, "effect"], reff.loc[rok, "day"],
                                            n_resamples=inf["n_resamples"], block_days=inf["block_days"],
                                            rng=rng_for(inf["seed"], f"{h['id']}|{k}"),
                                            direction=h["direction"])
                    key = lambda d: set(zip(d["s"], d["row"], d["ca"]))  # noqa: E731
                    shared = len(key(ev[ok.to_numpy()]) & key(rival[rok.to_numpy()]))
                    distinct = int(min(ok.sum(), rok.sum()) - shared)
                    same_rule = distinct < plan["control"]["rival_min_distinct"]
                    if same_rule and res["effect"] is not None:
                        # alarm ile rakip neredeyse ayni barlarda: fark birkac olaya dayanir,
                        # guvenilir bir test kurulamaz. Alarm rakibi gecmis sayilmaz.
                        res.update(p=1.0, t=None, se=None, ci=None)
                    members.append(_member(h, k, res, {
                        "unit": "getiri" if "car" in h["target"] else "bar oynakligi",
                        "excluded": dict(Counter(eff.loc[~ok, "reason"])), "n_in": len(eff),
                        "mean_controls": float(eff.loc[ok, "n_controls"].mean()) if ok.any() else None,
                        "versus": {"rule": "naive_trigger", "threshold": theta,
                                   "lookback_bars": plan["control"]["trigger_lookback_bars"],
                                   "n_rival": int(rok.sum()),
                                   "effect_alarm": float(eff.loc[ok, "effect"].mean()) if ok.any() else None,
                                   "effect_rival": float(reff.loc[rok, "effect"].mean()) if rok.any() else None,
                                   "shared": shared, "distinct": distinct, "same_rule": bool(same_rule)}}))
                    continue
                res = cluster_boot_t(eff.loc[ok, "effect"], eff.loc[ok, "day"],
                                     n_resamples=inf["n_resamples"], block_days=inf["block_days"],
                                     rng=rng_for(inf["seed"], f"{h['id']}|{k}"),
                                     direction=h["direction"])
                excl = dict(Counter(eff.loc[~ok, "reason"]))
                members.append(_member(h, k, res, {"unit": "getiri" if "car" in h["target"] else "bar oynakligi",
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
                                                   "excluded": dict(Counter(g.loc[g["status"] != "", "status"])),
                                                   "n_in": len(g)}))
    # --- kararlar: asgari ornek kapisi, sonra aile icinde Holm ----------------------------------
    hyp = {h["id"]: h for h in plan["hypotheses"]}
    for m in members:
        h = hyp[m["hypothesis"]]
        need_n = h["min_events"] if plan["signal_kind"] == "event" else 0
        if m["n_days"] < h["min_days"] or m["n"] < need_n:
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
    out = {"members": members, "any_reject": any(m["decision"].startswith("reject") for m in members)}
    if light:
        return out
    r = loc["reason"]
    flow = {"rows_valid": int(len(loc)), "located": int((r == "").sum()),
            "excluded_at_location": dict(Counter(r[r != ""]))}
    out["flow"] = flow
    if plan["signal_kind"] == "score":
        out["staleness"] = staleness(sig)
        out["decay"] = decay
    else:
        out["event_types"] = dict(Counter(loc["event_type"]))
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
    meta = {"svk_version": __version__, "schema_version": SCHEMA_VERSION,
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
    panel, pq = load_prices(prices, plan, calendar)
    sig, sq = load_signals(signals, plan)
    res = analyze(plan, panel, sig)
    res.update(status="completed", meta=meta, lock=lock, plan=plan,
               quality={"prices": pq, "signals": sq}, decision=_headline(res["members"]))
    if exploratory:
        res["decision"] = "exploratory_" + res["decision"]
    if audit is not None:
        res["audit"] = audit
    return res
