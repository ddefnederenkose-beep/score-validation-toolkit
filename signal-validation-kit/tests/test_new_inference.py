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


def test_shuffle_audit_runs_on_given_data_and_refuses_events():
    from svk.simulation import shuffle_audit
    plan = copy.deepcopy(DEMO_PLANS["score"])
    plan["inference"] = {"n_resamples": 99}
    vp = validate_plan(plan)
    panel, sig, _ = make_world(vp, {"kind": "score", "n_symbols": 12, "n_days": 30, "score_ic": 0.3}, 2)
    assert analyze(vp, panel, sig)["any_reject"]                 # gercek skor bilgili
    a = shuffle_audit(vp, panel, sig, 20, 5)
    f = a["families"]["A"]
    assert a["reps"] == 20 and f["false_rejects"] <= 4           # karistirinca bilgi kalmaz
    assert shuffle_audit(vp, panel, sig, 20, 5) == a             # ayni tohum, ayni sonuc
    ev = validate_plan(copy.deepcopy(DEMO_PLANS["anomaly"]))
    with pytest.raises(ValueError):
        shuffle_audit(ev, panel, sig, 1, 1)


def test_hourly_scores_use_next_hour_bar_and_stop_at_session_end():
    """Saatlik skor: giris, skorun damgalandigi saatten sonraki ilk tam saatlik bardir; ufuk
    seans kapanisini asarsa kesit SESSION_END olarak sayilir, ertesi gune tasinmaz."""
    plan = copy.deepcopy(DEMO_PLANS["score"])
    plan.update(bar_minutes=60, plan_id="saatlik-v1")
    plan["hypotheses"] = [{"id": "H1", "signal_id": "demo", "target": "ic", "horizons": [1, 3],
                           "primary": 1, "direction": "positive", "family": "A", "min_days": 20}]
    plan["inference"] = {"n_resamples": 199}
    vp = validate_plan(plan)
    panel, sig, _ = make_world(vp, {"kind": "score", "n_symbols": 15, "n_days": 30, "score_ic": 0.2}, 3)
    assert panel.bars_per_day == 8 and not panel.daily
    loc = locate(sig, panel, vp)
    first = loc[loc["symbol"] == "S01"].sort_values("ts").iloc[0]
    assert first["ts"].hour == 10 and first["ts"].minute == 59 and first["ce"] == 1   # 11:00 bari
    res = analyze(vp, panel, sig)
    m1, m3 = (next(m for m in res["members"] if m["horizon"] == k) for k in (1, 3))
    # gunde 8 damga: sonuncusu kapanista (giris yok), 7 kesit 1 barlik, 5 kesit 3 barlik ufka sigar
    assert m1["n"] == 30 * 7 and m3["n"] == 30 * 5 and m1["n_days"] == 30
    assert m3["excluded"].get("SESSION_END") == 30 * 2
    assert m1["decision"] == "reject" and m1["effect"] > 0.1
    # elle: ilk gun, ilk kesit, 1 bar; giris 11:00 barinin acilisi, cikis ayni barin kapanisi
    S = 15
    v0 = sig[sig["ts"] == first["ts"]].set_index("symbol")["value"].reindex(panel.symbols[:S]).to_numpy()
    ret = panel.c[:S, 0, 1] / panel.o[:S, 0, 1] - 1
    from svk.event import Grid as G
    from svk.score import cross_sections
    cs = cross_sections(G(panel, vp), loc, [1], vp)
    assert cs.iloc[0]["ic"] == pytest.approx(spearmanr(v0, ret).statistic, rel=1e-10)


def test_market_model_matches_statsmodels_and_removes_beta_exposure():
    """Piyasa modeli: alfa ve beta yalnizca onceki gunlerin bar getirilerinden; CAR, statsmodels
    OLS ile ayri hesaplanan degere esit. Beta 1 varsayimi yuksek betali hissede endeks hareketini
    anormal getiri sayar, piyasa modeli saymaz."""
    sm = pytest.importorskip("statsmodels.api")
    plan = copy.deepcopy(DEMO_PLANS["anomaly"])
    plan["hypotheses"][0].update(target="car")
    plan["abnormal_return"] = {"model": "market_model", "estimation_days": 10, "estimation_min_days": 10}
    vp = validate_plan(plan)
    panel, sig, _ = make_world(vp, {"n_days": 30, "n_symbols": 4}, 11)
    g = Grid(panel, vp)
    bi = panel.sidx["INDEX"]
    s, row, ce, k = 1, 20, 40, 6
    cc = panel.c[:, :, 1:] / panel.c[:, :, :-1] - 1
    x, y = cc[bi, row - 10:row].ravel(), cc[s, row - 10:row].ravel()
    fit = sm.OLS(y, sm.add_constant(x)).fit()
    a, b = fit.params
    assert g.alpha[s, row] == pytest.approx(a, rel=1e-8) and g.beta[s, row] == pytest.approx(b, rel=1e-8)
    r_s = np.r_[panel.c[s, row, ce] / panel.o[s, row, ce] - 1, cc[s, row, ce:ce + k - 1]]
    r_m = np.r_[panel.c[bi, row, ce] / panel.o[bi, row, ce] - 1, cc[bi, row, ce:ce + k - 1]]
    got = g.car(s, np.array([row]), np.array([ce]), k)[0]
    assert got == pytest.approx((r_s - a - b * r_m).sum(), rel=1e-8, abs=1e-14)
    assert np.isnan(g.beta[s, :10]).all() and g.no_estimate(s, 5, ce)       # gecmis yetersiz
    # hisse = 2 x endeks: piyasa modeli sifir, beta 1 varsayimi endeks getirisi kadar "anormal"
    import dataclasses
    twice = dataclasses.replace(panel)
    for name in ("o", "h", "l", "c"):
        arr = getattr(panel, name).copy()
        arr[s] = 100 * (getattr(panel, name)[bi] / 1000) ** 2
        setattr(twice, name, arr)
    gm = Grid(twice, vp)
    ga = Grid(twice, validate_plan(copy.deepcopy(DEMO_PLANS["anomaly"])))
    car_m = gm.car(s, np.array([row]), np.array([ce]), k)[0]
    car_a = ga.car(s, np.array([row]), np.array([ce]), k)[0]
    # fiyatin karesi basit getiride tam 2 kat degildir (r kare terimi); kalan fark o kadardir
    assert abs(car_m) < 1e-5 and abs(car_a) > 20 * abs(car_m)


def _gate_plan():
    plan = copy.deepcopy(DEMO_PLANS["anomaly"])
    plan["inference"] = {"n_resamples": 199}
    return validate_plan(plan)


def test_placebo_before_signal_exposes_price_triggered_alarm_and_gate_blocks_confirmation():
    """Fiyat hareketiyle tetiklenen, bilgi tasimayan alarm duz olcumde dogrulanir; sinyalden
    onceki pencere plasebosu bunu yakalar ve karar 'dogrulandi' olmaz."""
    from svk.runner import _headline, evaluate_gate
    vp = _gate_plan()
    res = analyze(vp, *make_world(vp, {"alarm": "triggered", "trigger_mult": 3.5, "n_days": 40}, 5)[:2])
    assert _headline(res["members"]) == "confirmed"                  # tuzak: duz olcum dogruluyor
    pre = next(r for r in res["placebo"] if r["kind"] == "pre")
    assert pre["status"] == "fail" and pre["effect"] > 0
    gate = evaluate_gate(vp, res, None)
    assert gate["status"] == "fail"
    assert any(c["code"] == "PLACEBO_PRE" and c["status"] == "fail" for c in gate["checks"])


def test_gate_does_not_block_a_sound_alarm_with_a_real_effect():
    from svk.runner import _headline, evaluate_gate
    vp = _gate_plan()
    res = analyze(vp, *make_world(vp, {"vol_effect": 0.3, "n_days": 40}, 7)[:2])
    assert _headline(res["members"]) == "confirmed"
    assert {r["kind"] for r in res["placebo"]} == {"pre", "symbol", "day"}
    assert all(r["status"] == "pass" for r in res["placebo"])
    assert evaluate_gate(vp, res, None)["status"] == "partial"       # sentetik denetim verilmedi
    ok_audit = {"null_worlds": {"w": {"reps": 100, "families": {"A": {"false_rejects": 5, "ci": [0.02, 0.11], "alpha": 0.05}}}}}
    assert evaluate_gate(vp, res, ok_audit)["status"] == "pass"
    bad_audit = {"null_worlds": {"w": {"reps": 100, "families": {"A": {"false_rejects": 30, "ci": [0.21, 0.40], "alpha": 0.05}}}}}
    assert evaluate_gate(vp, res, bad_audit)["status"] == "fail"
    # karara baglanmayan dunya (bilgi amacli) kalsa da kapi kalmaz
    info = {"gate_worlds": ["w"], "null_worlds": {**ok_audit["null_worlds"], "bilgi": bad_audit["null_worlds"]["w"]}}
    assert evaluate_gate(vp, res, info)["status"] == "pass"


def test_placebo_frames_are_shifted_copies_that_avoid_real_events():
    from svk.event import placebo_frames
    vp = _gate_plan()
    panel, sig, _ = make_world(vp, {"n_days": 12, "n_symbols": 4}, 3)
    g = Grid(panel, vp)
    loc = locate(sig, panel, vp)
    g.mark_events(loc, 12)
    k = 6
    fr = placebo_frames(g, loc, k)
    ev = loc[loc["reason"] == ""]
    pre = fr["pre"]
    src = ev.loc[pre.index]
    assert (pre["ca"] == src["ca"] - k).all() and (pre["ce"] == src["ce"] - k).all() and (pre["ca"] >= k).all()
    real = set(zip(ev["s"], ev["row"], ev["ca"]))
    for name in ("symbol", "day"):
        f = fr[name]
        assert len(f) and not (set(zip(f["s"], f["row"], f["ca"])) & real)
        assert g.clean(f["s"].to_numpy(), f["row"].to_numpy(), f["ca"].to_numpy(), f["ce"].to_numpy(), k).all()
    assert (fr["day"]["row"] == ev.loc[fr["day"].index, "row"] - 1).all()
    assert (fr["symbol"]["s"] != ev.loc[fr["symbol"].index, "s"]).all()


def test_alarm_origin_separates_price_triggered_from_random_alarms():
    """Teshis: tetiklenen alarmda AUC 1'e yakin ve karar kapisi kalir; rastgele alarmda AUC 0,5
    civarinda ve kapi etkilenmez. Teshis alarm sonrasi fiyatlara bakmaz."""
    from svk.runner import evaluate_gate
    vp = _gate_plan()
    trig = analyze(vp, *make_world(vp, {"alarm": "triggered", "trigger_mult": 3.5, "n_days": 40}, 5)[:2])
    o = trig["origin"][0]
    assert o["verdict"] == "price_derived" and o["best_lag"] == 0 and o["gated"]
    lag0 = next(x for x in o["lags"] if x["lag"] == 0)
    assert lag0["auc"] > 0.95 and lag0["comparable_share"] < 0.2 and lag0["top5_share"] > 0.9
    assert any(c["code"] == "ALARM_ORIGIN" and c["status"] == "fail" for c in evaluate_gate(vp, trig, None)["checks"])

    world = {"vol_effect": 1.0, "n_days": 40}           # alarm sonrasi buyuk etki: teshisi oynatmamali
    panel, sig, _ = make_world(vp, world, 7)
    rnd = analyze(vp, panel, sig)
    o = rnd["origin"][0]
    assert o["verdict"] in {"not_detected", "unclear"} and all(abs(x["auc"] - 0.5) < 0.1 for x in o["lags"])
    assert not any(c["code"] == "ALARM_ORIGIN" and c["status"] == "fail" for c in evaluate_gate(vp, rnd, None)["checks"])

    # yaris planinda teshis bilgi amaclidir, kapiya girmez
    race = validate_plan({**copy.deepcopy(DEMO_PLANS["race"]), "inference": {"n_resamples": 199}})
    rr = analyze(race, *make_world(race, {"alarm": "triggered", "trigger_mult": 3.5, "n_days": 40}, 5)[:2])
    assert rr["origin"][0]["verdict"] == "price_derived" and not rr["origin"][0]["gated"]
    assert not any(c["code"] == "ALARM_ORIGIN" for c in evaluate_gate(race, rr, None)["checks"])
