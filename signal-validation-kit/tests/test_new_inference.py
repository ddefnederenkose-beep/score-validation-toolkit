"""Skor icin hisse permutasyonu ve alarm icin basit tetik kontrolu."""

import copy

import numpy as np
import pytest
from scipy.stats import spearmanr

from svk.cli import DEMO_PLANS
from svk.contracts import validate_plan
from svk.event import Grid
from svk.io import locate
from svk.runner import analyze
from svk.stats import newey_west, rng_for
from svk.synth import make_world


def test_symbol_permutation_matches_brute_force():
    """Ayni karistirmalarla, scipy spearmanr ve duz dongulerle hesaplanan p degeri aynidir."""
    plan = copy.deepcopy(DEMO_PLANS["score"])
    plan["inference"] = {"n_resamples": 99, "seed": 5}
    plan["hypotheses"] = [h for h in plan["hypotheses"] if h["id"] == "H1"]
    vp = validate_plan(plan)
    panel, sig, _ = make_world(vp, {"kind": "score", "n_symbols": 12, "n_days": 30, "score_ic": 0.1}, 8)
    res = analyze(vp, panel, sig)
    S = 12
    val = sig.pivot(index="ts", columns="symbol", values="value").to_numpy()          # (gun, hisse)
    o, c = panel.o[:S, 0, :].T, panel.c[:S, 0, :].T                                    # (gun, hisse)
    for k in (1, 5):
        D = val.shape[0] - k                           # son k gunun hedefi henuz olusmadi
        fwd = c[k:k + D] / o[1:1 + D] - 1              # t gunu skoru: giris t+1 acilisi, cikis t+k kapanisi

        def tstat(perm):
            ics = [spearmanr(val[d, perm], fwd[d]).statistic for d in range(D)]
            m, se = newey_west(np.array(ics), k - 1)
            return m / se

        rng = rng_for(5, f"H1|{k}")
        t_obs = tstat(np.arange(S))
        ts = np.array([tstat(rng.permutation(S)) for _ in range(99)])
        m = next(x for x in res["members"] if x["horizon"] == k)
        assert m["t"] == pytest.approx(t_obs, rel=1e-9)
        assert m["p"] == pytest.approx((1 + (ts >= t_obs).sum()) / 100, abs=1e-12)


def test_newey_west_method_still_available():
    plan = copy.deepcopy(DEMO_PLANS["score"])
    plan["inference"] = {"score_method": "newey_west"}
    vp = validate_plan(plan)
    res = analyze(vp, *make_world(vp, {"kind": "score", "n_symbols": 20, "n_days": 30}, 1)[:2])
    assert all("p_newey_west" not in m for m in res["members"])


def test_naive_trigger_controls_are_similar_moves_without_alarm():
    plan = copy.deepcopy(DEMO_PLANS["anomaly"])
    plan["control"] = {"match": "naive_trigger"}
    vp = validate_plan(plan)
    panel, sig, _ = make_world(vp, {"alarm": "triggered", "trigger_mult": 3.5, "n_days": 30}, 4)
    grid = Grid(panel, vp)
    loc = locate(sig, panel, vp)
    grid.mark_events(loc, 12)
    # tetik orani elle: barin log araligi / onceki 6 barin ortalamasi
    e = loc.iloc[len(loc) // 2]
    s, row, ca = int(e["s"]), int(e["row"]), int(e["ca"])
    rng_ = np.log(panel.h[s, row] / panel.l[s, row])
    assert grid.ratio[s, row, ca] == pytest.approx(rng_[ca] / rng_[ca - 6:ca].mean(), rel=1e-12)
    assert grid.ratio[s, row, ca] > 3.5                         # alarm bu kuralla caldi
    assert np.isnan(grid.ratio[s, row, :6]).all()               # seans basinda onceki 6 bar yok


def test_naive_trigger_not_available_on_daily_bars():
    plan = copy.deepcopy(DEMO_PLANS["anomaly"])
    plan.update(bar_minutes=1440, control={"match": "naive_trigger"})
    vp = validate_plan(plan)
    panel, sig, _ = make_world(vp, {"kind": "score", "n_symbols": 5, "n_days": 40}, 1)
    ev = sig.drop_duplicates("symbol").assign(event_type="anomaly", direction=np.nan, id="x")
    res = analyze(vp, panel, ev)
    assert all(m["n"] == 0 and m["decision"] == "insufficient_data" for m in res["members"])
