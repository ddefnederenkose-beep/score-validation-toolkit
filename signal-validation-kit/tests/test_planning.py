"""Plan denetcisi ve veri yeterliligi."""

import copy
import json

import pytest

from svk.cli import DEMO_PLANS, main
from svk.contracts import validate_plan
from svk.planning import dims_from_data, lint_plan, sufficiency
from svk.synth import make_world


def _codes(plan, level=None):
    return {f["code"] for f in lint_plan(validate_plan(plan)) if level in (None, f["level"])}


def test_demo_plans_have_no_errors_or_warnings():
    for plan in DEMO_PLANS.values():
        assert not {f["code"] for f in lint_plan(validate_plan(plan)) if f["level"] != "info"}


def test_plan_that_can_never_reject_is_an_error_and_is_not_locked(tmp_path, capsys):
    """99 yeniden ornekleme ile en kucuk p 0,01'dir; alti sinamali ailede Holm esigi 0,0083.
    Boyle bir plan ne bulursa bulsun dogrulama veremez."""
    plan = copy.deepcopy(DEMO_PLANS["anomaly"])
    plan["hypotheses"][0]["horizons"] = [1, 2, 3, 4, 5, 6]
    plan["inference"] = {"n_resamples": 99}
    assert "CANNOT_REJECT" in _codes(plan, "error")
    plan["inference"] = {"n_resamples": 999}
    assert "CANNOT_REJECT" not in _codes(plan)
    plan["inference"] = {"n_resamples": 99}
    pj = tmp_path / "p.json"
    pj.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    assert main(["lint", "--plan", str(pj)]) == 1
    assert main(["lock", "--plan", str(pj), "--out", str(tmp_path / "locks")]) == 1
    assert not (tmp_path / "locks").exists() or not list((tmp_path / "locks").glob("*.lock"))
    assert main(["lock", "--plan", str(pj), "--out", str(tmp_path / "locks"), "--allow-errors"]) == 0
    assert "CANNOT_REJECT" in capsys.readouterr().out


def test_lint_flags_design_weaknesses():
    plan = copy.deepcopy(DEMO_PLANS["anomaly"])
    h = plan["hypotheses"][0]
    bars = 96                                   # 10:00-18:00, 5 dakikalik bar
    h["horizons"], h["primary"] = [6, bars], 6
    assert "HORIZON_TOO_LONG" in _codes(plan, "error")
    h["horizons"] = [6, 60]
    assert "HORIZON_LONG" in _codes(plan, "warn")
    h["horizons"] = [6]
    h["min_days"], h["min_events"] = 5, 10
    plan["gate"] = {"enabled": False}
    plan["families"][h["family"]]["alpha"] = 0.1
    assert {"FEW_DAYS", "FEW_EVENTS", "GATE_OFF", "HIGH_ALPHA"} <= _codes(plan, "warn")
    plan["hypotheses"][0]["horizons"] = list(range(1, 9))
    assert "MANY_TESTS" in _codes(plan, "warn")


def test_sufficiency_separates_no_effect_from_large_effect():
    vp = validate_plan({**copy.deepcopy(DEMO_PLANS["anomaly"]), "inference": {"n_resamples": 199}})
    out = sufficiency(vp, n_symbols=8, days=[40], effects=[0.0, 0.6], reps=25, seed=5)
    zero, big = out["answers"]
    assert zero["days_needed"] is None and zero["power_at_longest"] <= 0.25
    assert big["days_needed"] == 40 and big["power_at_longest"] >= 0.9
    assert out["param"] == "vol_effect" and len(out["rows"]) == 2


def test_dims_from_data_reads_only_counts():
    vp = validate_plan(DEMO_PLANS["anomaly"])
    panel, sig, _ = make_world(vp, {"n_days": 12, "n_symbols": 5}, 3)
    d = dims_from_data(vp, panel, sig)
    assert d["n_symbols"] == 5 and d["n_days_data"] == 12 and 0 < d["event_rate"] <= 1
    assert set(d) == {"n_symbols", "n_days_data", "signal_days", "located", "event_rate"}


def test_sufficiency_cli_needs_dimensions(tmp_path, capsys):
    pj = tmp_path / "p.json"
    pj.write_text(json.dumps(DEMO_PLANS["score"], ensure_ascii=False), encoding="utf-8")
    assert main(["sufficiency", "--plan", str(pj), "--out", str(tmp_path / "s.json")]) == 1
    assert "[NO_DIMENSIONS]" in capsys.readouterr().err


def test_score_health_marks_the_day_a_formula_change_reorders_symbols():
    """Sagliksiz gun isareti: 30. gunden itibaren skorlar hisseler arasinda yeniden dagitilirsa
    (formul degisikligi benzeri) o gun siralama kirilmasi olarak isaretlenir; dokunulmamis veride
    o gun isaretlenmez. Bolum betimleyicidir, karari degistirmez."""
    import numpy as np

    from svk.health import score_health
    vp = validate_plan(DEMO_PLANS["score"])
    _, sig, _ = make_world(vp, {"kind": "score", "n_symbols": 30, "n_days": 60}, 4)
    clean = score_health(sig)[0]
    days = sorted(sig["ts"].dt.date.unique())
    cut = days[30]
    assert not any(f["day"] == str(cut) for f in clean["flags"])
    assert clean["median_names"] == 30 and 0.5 < clean["median_rank_corr"] < 1
    syms = sorted(sig["symbol"].unique())
    perm = dict(zip(syms, np.random.default_rng(1).permutation(syms)))
    late = sig["ts"].dt.date >= cut
    look = sig.set_index(["ts", "symbol"])["value"]
    moved = sig.copy()
    moved.loc[late, "value"] = look.reindex(list(zip(sig.loc[late, "ts"], sig.loc[late, "symbol"].map(perm)))).to_numpy()
    flags = score_health(moved)[0]["flags"]
    assert any(f["code"] == "RANK_BREAK" and f["day"] == str(cut) for f in flags)
    # donmus kesit ve kapsama dususu
    frozen = sig.copy()
    d5, d6 = days[5], days[6]
    prev = frozen[frozen["ts"].dt.date == d5].set_index("symbol")["value"]
    m6 = frozen["ts"].dt.date == d6
    frozen.loc[m6, "value"] = frozen.loc[m6, "symbol"].map(prev).to_numpy()
    thin = frozen[~((frozen["ts"].dt.date == days[10]) & frozen["symbol"].isin(syms[:10]))]
    codes = {(f["day"], f["code"]) for f in score_health(thin)[0]["flags"]}
    assert (str(d6), "FROZEN") in codes and (str(days[10]), "COVERAGE_DROP") in codes


def test_event_profile_shows_move_before_a_triggered_alarm_and_after_a_real_effect():
    from svk.runner import analyze
    vp = validate_plan({**copy.deepcopy(DEMO_PLANS["anomaly"]), "inference": {"n_resamples": 199}})
    trig = analyze(vp, *make_world(vp, {"alarm": "triggered", "trigger_mult": 3.5}, 5)[:2])
    prof = {r["offset"]: r["mean"] for r in trig["health"]["profile"]["anomaly"]}
    assert prof[-1] > 2 and max(prof[j] for j in range(-12, -1)) < 1.3     # hareket alarm barinda
    eff = analyze(vp, *make_world(vp, {"vol_effect": 1.0}, 5)[:2])
    prof = {r["offset"]: r["mean"] for r in eff["health"]["profile"]["anomaly"]}
    assert abs(prof[-1] - 1) < 0.25 and min(prof[j] for j in range(1, 5)) > 1.5   # hareket alarmdan sonra
    ev = eff["health"]["events"]
    assert ev["median_per_day"] > 0 and sum(ev["per_day"]) == eff["flow"]["located"] and ev["flags"] == []
