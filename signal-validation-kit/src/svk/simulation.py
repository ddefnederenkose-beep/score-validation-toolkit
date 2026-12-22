"""Yontem denetimi: etkisiz dunyada yanlis pozitif orani, etkili dunyada guc.

Her tekrarda yeni bir sentetik dunya uretilir ve *butun karar sureci* calistirilir (asgari ornek
kapisi, aile icinde Holm). Yanlis pozitif = etkisiz dunyada ailede en az bir ret.
"""

from __future__ import annotations

import numpy as np

from .runner import analyze
from .stats import binom_ci
from .synth import make_world


def _rep(plan, world, seed):
    panel, sig, _ = make_world(plan, world, seed)
    return analyze(plan, panel, sig, light=True)


def fpr_audit(plan: dict, world: dict, reps: int, seed: int) -> dict:
    """Etkisiz dunyada aile bazli yanlis pozitif orani ve %95 binom araligi."""
    fams = {f: 0 for f in plan["families"]}
    prim = 0
    tested = 0
    for i in range(reps):
        res = _rep(plan, world, seed * 1_000_003 + i)
        for f in fams:
            fams[f] += any(m["family"] == f and m["decision"].startswith("reject") for m in res["members"])
        prim += any(m["primary"] and m["decision"].startswith("reject") for m in res["members"])
        tested += any(m["status"] == "tested" for m in res["members"])
    out = {"world": world, "reps": reps, "seed": seed, "tested_reps": tested, "families": {}}
    for f, k in fams.items():
        lo, hi = binom_ci(k, reps)
        alpha = plan["families"][f]["alpha"]
        out["families"][f] = {"false_rejects": k, "rate": k / reps, "ci": [lo, hi], "alpha": alpha,
                              "verdict": "fail" if k / reps > alpha else ("pass_uncertain" if hi > alpha else "pass")}
    out["primary_rate"] = prim / reps
    return out


def power_curve(plan: dict, world: dict, param: str, values: list[float], days: list[int],
                reps: int, seed: int) -> dict:
    """Etki buyuklugu ve gun sayisina gore duzeltilmis ret orani (ana ufuk icin)."""
    rows = []
    for d in days:
        for v in values:
            w = {**world, param: v, "n_days": d}
            k = 0
            for i in range(reps):
                res = _rep(plan, w, seed * 1_000_003 + i)
                k += any(m["primary"] and m["decision"] == "reject" for m in res["members"])
            lo, hi = binom_ci(k, reps)
            rows.append({"n_days": d, "effect": v, "power": k / reps, "ci": [lo, hi]})
    return {"param": param, "reps": reps, "seed": seed, "rows": rows}


def shuffle_audit(plan: dict, panel, sig, reps: int, seed: int) -> dict:
    """Kesit ici karistirma: kullanicinin kendi verisinde, her kesitte skorlar hisseler arasinda
    rastgele dagitilir ve butun karar sureci yeniden calistirilir. Getiriler ve takvim gercek
    kalir, skor ile hisse arasindaki bag kopar. Karistirma her kesitte bagimsizdir; skorun
    zaman icindeki kaliciligini korumaz.

    Gercek sonuclara bakmaz ve onlari aciklamaz; yalnizca yontemin bu veri yapisinda bilgisiz bir
    skoru ne siklikla dogruladigini sayar.
    """
    if plan["signal_kind"] != "score":
        raise ValueError("kesit ici karistirma yalnizca skor verisinde tanimlidir")
    rng = np.random.default_rng(seed)
    fams = {f: 0 for f in plan["families"]}
    groups = list(sig.groupby("ts").indices.values())
    base = sig["value"].to_numpy()
    for _ in range(reps):
        v = base.copy()
        for idx in groups:
            v[idx] = rng.permutation(v[idx])
        res = analyze(plan, panel, sig.assign(value=v), light=True)
        for f in fams:
            fams[f] += any(m["family"] == f and m["decision"].startswith("reject") for m in res["members"])
    out = {"reps": reps, "seed": seed, "families": {}}
    for f, k in fams.items():
        lo, hi = binom_ci(k, reps)
        alpha = plan["families"][f]["alpha"]
        out["families"][f] = {"false_rejects": k, "rate": k / reps, "ci": [lo, hi], "alpha": alpha,
                              "verdict": "fail" if k / reps > alpha else ("pass_uncertain" if hi > alpha else "pass")}
    return out
