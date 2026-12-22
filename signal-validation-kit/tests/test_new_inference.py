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



def _race_plan():
    plan = copy.deepcopy(DEMO_PLANS["anomaly"])
    plan["hypotheses"][0]["versus"] = "naive_trigger"
    plan["inference"] = {"n_resamples": 199}
    return validate_plan(plan)


def test_race_alarm_that_is_the_naive_rule_does_not_win():
    """Alarm zaten basit kuralin kendisiyse rakip ayni barlari bulur ve fark dogrulanmaz. Ayni
    veride rakipsiz olcum ise yanlis yere dogrulama verir."""
    vp = _race_plan()
    world = {"alarm": "triggered", "trigger_mult": 3.5, "n_days": 60, "n_symbols": 10}
    panel, sig, _ = make_world(vp, world, 7)
    res = analyze(vp, panel, sig)
    prim = next(m for m in res["members"] if m["primary"])
    v = prim["versus"]
    assert v["shared"] >= 0.8 * prim["n"] and abs(v["n_rival"] - prim["n"]) <= 0.1 * prim["n"]
    assert v["threshold"] == pytest.approx(3.5, abs=0.2)
    assert not res["any_reject"] and v["same_rule"] and prim["p"] == 1.0 and v["distinct"] < 20
    alone = analyze(validate_plan(copy.deepcopy(DEMO_PLANS["anomaly"])), panel, sig)
    assert next(m for m in alone["members"] if m["primary"])["decision"] == "reject"


def test_race_uninformative_random_alarm_loses_and_strong_alarm_wins():
    vp = _race_plan()
    base = {"n_days": 60, "n_symbols": 10}
    lose = analyze(vp, *make_world(vp, base, 3)[:2])
    assert not lose["any_reject"] and all(m["effect"] < 0 for m in lose["members"])
    win = analyze(vp, *make_world(vp, {**base, "vol_effect": 1.5}, 3)[:2])
    m = next(x for x in win["members"] if x["primary"])
    assert m["decision"] == "reject" and m["versus"]["effect_alarm"] > m["versus"]["effect_rival"] > 0


def test_race_difference_matches_plain_means_and_identical_sets_give_zero():
    from svk.stats import cluster_boot_diff
    rng = np.random.default_rng(0)
    v1, d1 = rng.normal(1, 1, 50), rng.integers(0, 10, 50)
    v2, d2 = rng.normal(0, 1, 70), rng.integers(0, 10, 70)
    r = cluster_boot_diff(v1, d1, v2, d2, n_resamples=199, block_days=1, rng=rng, direction="positive")
    assert r["effect"] == pytest.approx(v1.mean() - v2.mean(), rel=1e-12) and r["n"] == 50
    same = cluster_boot_diff(v1, d1, v1, d1, n_resamples=199, block_days=1, rng=rng, direction="positive")
    assert same["effect"] == 0 and same["p"] == 1.0


def test_race_needs_intraday_event_plan_with_control_target():
    from svk.contracts import PlanError
    plan = copy.deepcopy(DEMO_PLANS["anomaly"])
    plan["hypotheses"][0].update(versus="naive_trigger", target="car")
    with pytest.raises(PlanError):
        validate_plan(plan)
    plan = copy.deepcopy(DEMO_PLANS["score"])
    plan["hypotheses"][0]["versus"] = "naive_trigger"
    with pytest.raises(PlanError):
        validate_plan(plan)
