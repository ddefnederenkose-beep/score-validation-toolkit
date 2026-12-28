"""Yontem denetimi: etkisiz dunyada yanlis pozitif orani, etkili dunyada guc.

Her tekrarda yeni bir sentetik dunya uretilir ve *butun karar sureci* calistirilir (asgari ornek
kapisi, aile icinde Holm). Yanlis pozitif = etkisiz dunyada ailede en az bir ret.
"""

from __future__ import annotations

import numpy as np

from .runner import analyze
from .stats import binom_ci
from .synth import make_world


def fpr_row(k: int, reps: int, alpha: float) -> dict:
    """Yanlis dogrulama sayisini iki ayri soruya ayirir.

    criterion: proje kabul kriteri. Gozlenen oran esigi asmiyorsa 'met', asiyorsa 'not_met'.
    Kesin bir kuraldir; 2000 denemede 102 (yuzde 5,1) yuzde 5 kriterini karsilamaz.
    statistical: istatistiksel belirsizlik. %95 araligin tamami esigin ustundeyse 'above'
    (yontem bozuk), tamami altindaysa 'below', esigi iceriyorsa 'consistent' (bu tekrar
    sayisiyla esikten ayirt edilemiyor)."""
    lo, hi = binom_ci(k, reps)
    return {"false_rejects": int(k), "rate": k / reps, "ci": [lo, hi], "alpha": alpha,
            "criterion": "met" if k / reps <= alpha else "not_met",
            "statistical": "above" if lo > alpha else ("below" if hi < alpha else "consistent")}


def world_for_plan(plan: dict, world: dict) -> dict:
    """Sentetik dunyanin olay turunu planin sinadigi turle esler. Esleme olmazsa uretilen alarmlar
    hicbir hipoteze girmez ve denetim hicbir sey sinamadan "0 yanlis dogrulama" verir."""
    if plan["signal_kind"] == "event" and "event_type" not in world:
        return {**world, "event_type": plan["hypotheses"][0]["event_type"]}
    return world


def _rep(plan, world, seed):
    panel, sig, _ = make_world(plan, world_for_plan(plan, world), seed)
    return analyze(plan, panel, sig, light=True)


def fpr_audit(plan: dict, world: dict, reps: int, seed: int) -> dict:
    """Etkisiz dunyada aile bazli yanlis pozitif orani ve %95 binom araligi."""
    fams = {f: 0 for f in plan["families"]}
    ftested = {f: 0 for f in plan["families"]}
    prim = 0
    tested = 0
    for i in range(reps):
        res = _rep(plan, world, seed * 1_000_003 + i)
        for f in fams:
            fams[f] += any(m["family"] == f and m["decision"].startswith("reject") for m in res["members"])
            ftested[f] += any(m["family"] == f and m["status"] == "tested" for m in res["members"])
        prim += any(m["primary"] and m["decision"].startswith("reject") for m in res["members"])
        tested += any(m["status"] == "tested" for m in res["members"])
    out = {"world": world, "reps": reps, "seed": seed, "tested_reps": tested, "families": {}}
    for f, k in fams.items():
        # tested_reps: ailede en az bir hipotezin gercekten sinandigi tekrar sayisi. Sinanmayan
        # tekrar yanlis dogrulama uretemez; boyle tekrarlarla dolu bir denetim kanit degildir.
        out["families"][f] = {**fpr_row(k, reps, plan["families"][f]["alpha"]), "tested_reps": ftested[f]}
    out["primary_rate"] = prim / reps
    return out


def power_curve(plan: dict, world: dict, param: str, values: list[float], days: list[int],
                reps: int, seed: int) -> dict:
    """Etki buyuklugu ve gun sayisina gore duzeltilmis ret orani (ana ufuk icin)."""
    rows = []
    for d in days:
        for v in values:
            w = {**world, param: v, "n_days": d}
            k = nt = 0
            for i in range(reps):
                res = _rep(plan, w, seed * 1_000_003 + i)
                k += any(m["primary"] and m["decision"] == "reject" for m in res["members"])
                nt += any(m["primary"] and m["status"] == "tested" for m in res["members"])
            lo, hi = binom_ci(k, reps)
            rows.append({"n_days": d, "effect": v, "power": k / reps, "ci": [lo, hi], "tested_reps": nt})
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
        out["families"][f] = fpr_row(k, reps, plan["families"][f]["alpha"])
    return out
