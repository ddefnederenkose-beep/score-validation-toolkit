import math

import numpy as np
import pandas as pd
import pytest
from scipy import stats as sps

from score_validation.walkforward.study import (
    attach_outcomes,
    daily_ic,
    daily_incremental,
    evaluate_plan,
    holm,
    nw_mean_test,
    permutation_test,
    quintile_means,
    sector_neutral_ic,
    snapshot_panel,
    staleness,
)

PLAN = {
    "sample": {"first_asof": "2026-01-01", "last_asof": None, "min_observed_time": "18:10",
               "same_day_only": True, "daily": "last", "min_names": 20},
    "entry": {"primary": "same_close", "robustness": "next_close"},
    "alpha": 0.05, "sided": "two", "adjust": "holm",
    "primary": [
        {"id": "H1", "kind": "ic", "score": "good", "outcome": "fwd_ret", "horizon": 1, "expected_sign": 1},
        {"id": "H2", "kind": "ic", "score": "noise", "outcome": "fwd_ret", "horizon": 1, "expected_sign": 1},
        {"id": "H3", "kind": "incremental", "score": "risk", "outcome": "fwd_vol", "horizon": 5,
         "control": "past_vol", "model": "loglin", "expected_sign": -1},
    ],
    "secondary": [],
}


def rec(asof, observed, ticker, score, value, logged_at=None):
    r = {"event_key": f"{score}|{ticker}|{observed}", "asof": asof, "observed_at": observed,
         "ticker": ticker, "score": score, "value": value}
    if logged_at:
        r["logged_at"] = logged_at
    return r


# --- sample rules -----------------------------------------------------------------------------
def test_snapshot_rules_drop_intraday_overnight_and_late_reads():
    recs = [
        rec("2026-12-01", "2026-12-01 16:09", "A", "x", 1.0),   # intraday: out
        rec("2026-12-02", "2026-12-02 00:32", "A", "x", 2.0),   # before the session: out
        rec("2026-12-02", "2026-12-02 18:22", "A", "x", 3.0),   # counts
        rec("2026-12-03", "2026-12-03 18:20", "A", "x", 4.0),
        rec("2026-12-03", "2026-12-03 21:34", "A", "x", 5.0),   # later the same evening: wins
        rec("2026-12-04", "2026-12-05 11:58", "A", "x", 6.0),   # read the next day: out
    ]
    plan = {**PLAN, "sample": {**PLAN["sample"], "first_asof": "2026-12-01", "min_names": 1}}
    snap = snapshot_panel(recs, plan)
    assert snap["date"].dt.strftime("%Y-%m-%d").tolist() == ["2026-12-02", "2026-12-03"]
    assert snap["x"].tolist() == [3.0, 5.0]


def test_plan_exceptions_admit_only_the_named_snapshot():
    recs = [
        rec("2026-12-23", "2026-12-23 23:09", "A", "x", 1.0, "2026-12-23T20:10:00+00:00"),
        rec("2026-12-24", "2026-12-25 02:56", "A", "x", 2.0, "2026-12-28T20:40:00+00:00"),
        rec("2026-12-25", "2026-12-26 04:42", "A", "x", 3.0, "2026-12-28T20:40:00+00:00"),
        rec("2026-12-25", "2026-12-26 09:00", "A", "x", 9.0, "2026-12-28T20:40:00+00:00"),  # not named
    ]
    base = {**PLAN, "timezone": "Europe/Istanbul",
            "sample": {**PLAN["sample"], "first_asof": "2026-12-01", "min_names": 1}}
    assert snapshot_panel(recs, base)["x"].tolist() == [1.0]
    ex = [{"asof": "2026-12-24", "observed_at": "2026-12-25 02:56", "reason": "late read"},
          {"asof": "2026-12-25", "observed_at": "2026-12-26 04:42", "reason": "phone screenshots"}]
    amended = {**base, "sample": {**base["sample"], "exceptions": ex}}
    snap = snapshot_panel(recs, amended)
    assert snap["date"].dt.strftime("%Y-%m-%d").tolist() == ["2026-12-23", "2026-12-24", "2026-12-25"]
    assert snap["x"].tolist() == [1.0, 2.0, 3.0]
    other = {**amended, "sample": {**amended["sample"], "tickers": ["B"]}}
    assert snapshot_panel(recs, other).empty
    with pytest.raises(ValueError):
        snapshot_panel(recs, {**base, "sample": {**base["sample"],
                                                 "exceptions": [{"asof": "2026-12-24", "observed_at": "x"}]}})


def test_snapshot_written_to_the_ledger_a_day_late_does_not_count():
    """A database source stamps the time a score was produced; fetching it the next morning
    must not make it walk-forward."""
    plan = {**PLAN, "timezone": "Europe/Istanbul",
            "sample": {**PLAN["sample"], "first_asof": "2026-12-01", "min_names": 1}}
    recs = [
        rec("2026-12-04", "2026-12-04 18:20", "A", "x", 1.0, "2026-12-04T15:25:00+00:00"),
        rec("2026-12-05", "2026-12-05 18:20", "A", "x", 2.0, "2026-12-06T05:40:00+00:00"),
    ]
    snap = snapshot_panel(recs, plan)
    assert snap["x"].tolist() == [1.0]
    late_ok = {**plan, "sample": {**plan["sample"], "max_log_lag_days": 1}}
    assert snapshot_panel(recs, late_ok)["x"].tolist() == [1.0, 2.0]


# --- inference --------------------------------------------------------------------------------
def test_nw_lag0_matches_one_sample_t_test():
    x = np.random.default_rng(1).normal(0.1, 1, 50)
    mt = nw_mean_test(x, 0)
    ref = sps.ttest_1samp(x, 0)
    assert mt.t == pytest.approx(ref.statistic, rel=1e-9)
    assert mt.p_two == pytest.approx(ref.pvalue, rel=1e-9)


def test_nw_widens_for_autocorrelated_series():
    rng = np.random.default_rng(2)
    e = rng.normal(size=400)
    x = np.convolve(e, np.ones(5) / 5, mode="valid")    # MA(4): overlapping like a 5-day horizon
    assert nw_mean_test(x, 4).se > 1.5 * nw_mean_test(x, 0).se


def test_holm():
    assert holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])
    out = holm([0.2, math.nan, 0.01])
    assert out[0] == pytest.approx(0.2) and math.isnan(out[1]) and out[2] == pytest.approx(0.02)


def test_one_sided_p():
    mt = nw_mean_test(np.random.default_rng(3).normal(0.3, 1, 40), 0)
    assert mt.p("one", 1) == pytest.approx(mt.p_two / 2)
    assert mt.p("one", -1) == pytest.approx(1 - mt.p_two / 2)


# --- outcomes ---------------------------------------------------------------------------------
def test_attach_outcomes_values_and_entry_rules():
    idx = pd.bdate_range("2026-01-01", periods=300)
    px = pd.DataFrame({"A": 100 * 1.01 ** np.arange(300)}, index=idx)
    saturday = idx[279] + pd.offsets.Week(weekday=5)
    snap = pd.DataFrame({"date": [idx[280], saturday], "ticker": ["A", "A"], "s": [1, 2]})
    same = attach_outcomes(snap, px, horizons=(1, 5), entry="same_close")
    assert len(same) == 1 and same["entry_date"].iloc[0] == idx[280]
    assert same["fwd_ret_1"].iloc[0] == pytest.approx(0.01)
    assert same["fwd_ret_5"].iloc[0] == pytest.approx(1.01 ** 5 - 1)
    assert same["fwd_vol_5"].iloc[0] == pytest.approx(0.0, abs=1e-12)
    assert same["ret_short"].iloc[0] == pytest.approx(1.01 ** 20 - 1)
    assert same["mom"].iloc[0] == pytest.approx(1.01 ** (252 - 21) - 1)
    nxt = attach_outcomes(snap.iloc[[0]], px, horizons=(1,), entry="next_close")
    assert nxt["entry_date"].iloc[0] == idx[281]
    late = attach_outcomes(pd.DataFrame({"date": [idx[-1]], "ticker": ["A"]}), px, horizons=(1,))
    assert math.isnan(late["fwd_ret_1"].iloc[0])  # not matured yet


# --- end to end on synthetic data -------------------------------------------------------------
def synthetic(n_names=30, n_days=330, n_scored=70, seed=7):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2025-06-02", periods=n_days)
    vol = rng.uniform(0.01, 0.04, n_names)
    vol_t = vol * np.exp(rng.normal(0, 0.25, (n_days, n_names)))     # time-varying volatility
    rets = rng.normal(0, 1, (n_days, n_names)) * vol_t
    px = pd.DataFrame(100 * np.exp(np.cumsum(rets, axis=0)), index=idx,
                      columns=[f"T{i}" for i in range(n_names)])
    recs = []
    for d in idx[-n_scored - 25:-25]:
        p = idx.get_loc(d)
        nxt = rets[p + 1]
        future_vol = vol_t[p + 1:p + 6].mean(axis=0)
        good = nxt / vol_t[p + 1] + rng.normal(0, 2.0, n_names)          # weak true signal
        noise = rng.normal(size=n_names)
        risk = -(np.log(future_vol) + rng.normal(0, 0.15, n_names))      # knows future vol
        day = d.strftime("%Y-%m-%d")
        for i in range(n_names):
            for name, v in (("good", good[i]), ("noise", noise[i]), ("risk", risk[i])):
                recs.append(rec(day, f"{day} 18:20", f"T{i}", name, float(v)))
    return px, recs


def test_planted_signal_found_and_noise_not():
    px, recs = synthetic()
    plan = {**PLAN, "sample": {**PLAN["sample"], "first_asof": "2025-01-01"}}
    snap = snapshot_panel(recs, plan)
    panel = attach_outcomes(snap, px, horizons=(1, 5))
    res = evaluate_plan(plan, {"primary": panel}).set_index("id")
    assert res.loc["H1", "estimate"] > 0.1 and res.loc["H1", "p_holm"] < 0.01
    assert res.loc["H1", "verdict"].startswith("result: significant, expected")
    assert res.loc["H2", "p_holm"] > 0.05
    assert res.loc["H3", "estimate"] < 0 and res.loc["H3", "p_holm"] < 0.01


def test_incremental_is_undefined_for_a_copy_and_null_for_a_noisy_copy():
    rng = np.random.default_rng(5)
    rows = []
    for d in pd.bdate_range("2026-01-01", periods=80):
        pv = rng.uniform(0.01, 0.04, 30)
        rows.append(pd.DataFrame({"date": d, "ticker": [f"T{i}" for i in range(30)],
                                  "past_vol": pv, "copy": -pv,
                                  "noisy": -pv * np.exp(rng.normal(0, 0.3, 30)),
                                  "fwd_vol_5": pv * np.exp(rng.normal(0, 0.3, 30))}))
    panel = pd.concat(rows)
    assert daily_incremental(panel, "copy", "fwd_vol_5", "past_vol", 20, model="rank").empty
    s = daily_incremental(panel, "noisy", "fwd_vol_5", "past_vol", 20, model="loglin")
    assert len(s) == 80 and nw_mean_test(s.to_numpy(), 4).p_two > 0.05


@pytest.mark.parametrize("model,max_reject", [("loglin", 0.15), ("rank", 1.0)])
def test_null_size_of_incremental_models(model, max_reject):
    """A score that only re-measures the control must not look informative. The plain rank model
    fails this (documented), the log-linear model holds the nominal level."""
    rejects, means = [], []
    for seed in range(20):
        rng = np.random.default_rng(100 + seed)
        rows = []
        for d in pd.bdate_range("2026-01-01", periods=60):
            pv = rng.uniform(0.01, 0.04, 30)
            rows.append(pd.DataFrame({"date": d, "ticker": range(30), "past_vol": pv,
                                      "noisy": -pv * np.exp(rng.normal(0, 0.3, 30)),
                                      "fwd_vol_5": pv * np.exp(rng.normal(0, 0.3, 30))}))
        s = daily_incremental(pd.concat(rows), "noisy", "fwd_vol_5", "past_vol", 20, model=model)
        rejects.append(nw_mean_test(s.to_numpy(), 4).p_two < 0.05)
        means.append(s.mean())
    assert np.mean(rejects) <= max_reject
    if model == "loglin":
        assert abs(np.mean(means)) < 0.01
    else:
        assert np.mean(means) < -0.03          # the bias the docstring warns about


def test_smoke_label_and_too_few_dates():
    px, recs = synthetic(n_scored=6)
    plan = {**PLAN, "sample": {**PLAN["sample"], "first_asof": "2025-01-01"}}
    panel = attach_outcomes(snapshot_panel(recs, plan), px, horizons=(1, 5))
    res = evaluate_plan(plan, {"primary": panel}).set_index("id")
    assert res.loc["H1", "verdict"].startswith("smoke test")


# --- exploratory helpers ----------------------------------------------------------------------
def test_quintiles_monotone_for_perfect_score():
    rows = []
    for d in pd.bdate_range("2026-01-01", periods=5):
        y = np.arange(30, dtype=float)
        rows.append(pd.DataFrame({"date": d, "ticker": range(30), "s": y, "y": y}))
    q = quintile_means(pd.concat(rows), "s", "y")
    assert q["mean"].is_monotonic_increasing and len(q) == 5


def test_sector_neutral_ic_removes_pure_sector_effect():
    rows = []
    for d in pd.bdate_range("2026-01-01", periods=5):
        sector = np.repeat(["a", "b", "c"], 10)
        level = np.repeat([0.0, 1.0, 2.0], 10)
        rng = np.random.default_rng(int(d.day))
        rows.append(pd.DataFrame({"date": d, "ticker": [f"T{i}" for i in range(30)],
                                  "s": level + rng.normal(0, 0.01, 30),
                                  "y": level + rng.normal(0, 0.01, 30), "sec": sector}))
    panel = pd.concat(rows)
    sectors = dict(zip(panel["ticker"], panel["sec"]))
    raw = panel.groupby("date")[["s", "y"]].apply(lambda g: g["s"].corr(g["y"], method="spearman"))
    neutral = sector_neutral_ic(panel, "s", "y", sectors, 20)
    assert raw.mean() > 0.8 and abs(neutral.mean()) < 0.3


def test_staleness_finds_tied_group_and_unchanged_values():
    snap = pd.DataFrame({
        "date": pd.to_datetime(["2026-12-01"] * 4 + ["2026-12-02"] * 4),
        "ticker": list("ABCD") * 2,
        "technical": [11.8, 11.8, 11.8, 40.0, 11.8, 12.0, 30.0, 40.0],
    })
    st = staleness(snap, ["technical"])
    first, second = st.iloc[0], st.iloc[1]
    assert first["largest_tie"] == 3 and first["tie_value"] == 11.8 and first["share_tied"] == 0.75
    assert second["share_unchanged"] == 0.5


# --- command line -----------------------------------------------------------------------------
def test_evaluate_command_writes_report(tmp_path):
    import json as _json
    from datetime import UTC, datetime

    from score_validation.data.bars import DailyBar
    from score_validation.data.store import write_bars
    from score_validation.walkforward import Collector, ScoreRow
    from score_validation.walkforward.cli import main

    class ListSource:
        name = "list"

        def __init__(self, rows):
            self._rows = rows

        def rows(self):
            return self._rows, []

    px, recs = synthetic(n_scored=30)
    prices = tmp_path / "prices"
    prices.mkdir()
    for col in px.columns:
        write_bars(col + ".X", tuple(DailyBar(d.date(), float(v)) for d, v in px[col].items()), prices)
    rows = [ScoreRow(pd.Timestamp(r["asof"]).date(), r["ticker"], r["score"], r["value"],
                     observed_at=r["observed_at"]) for r in recs]
    log = tmp_path / "log"
    Collector(log).run([ListSource(rows)], now=datetime(2027, 1, 1, tzinfo=UTC))
    # Everything is logged at once here, long after the as-of dates, so allow any lag.
    plan = {**PLAN, "sample": {**PLAN["sample"], "first_asof": "2025-01-01",
                               "max_log_lag_days": 100000}}
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(_json.dumps({**plan, "id": "test"}))
    out = tmp_path / "out"
    code = main(["--log-dir", str(log), "--prices", str(prices), "--yahoo-suffix", ".X",
                 "evaluate", "--plan", str(plan_path), "--out", str(out)])
    assert code == 0
    text = (out / "report.md").read_text()
    assert "Pre-registered hypotheses" in text and "| primary | H1 |" in text
    res = pd.read_csv(out / "hypotheses.csv").set_index("id")
    assert res.loc["H1", "n_dates"] == 30 and res.loc["H1", "estimate"] > 0
    # The report says what it was computed from, so it can be reproduced later.
    import hashlib
    assert f"price coverage: {px.shape[1]}/{px.shape[1]} names have a bar on" in text
    assert hashlib.sha256(plan_path.read_bytes()).hexdigest() in text
    assert recs and "## Provenance" in text and "ledger head:" in text


def test_price_coverage_names_the_symbols_that_lag_behind():
    from score_validation.walkforward.pipeline import price_coverage

    idx = pd.to_datetime(["2026-12-07", "2026-12-08"])
    closes = pd.DataFrame({"A.X": [1.0, 1.1], "B.X": [2.0, np.nan]}, index=idx)
    line = price_coverage(closes, ["A.X", "B.X", "C.X"])
    assert line.startswith("price coverage: 1/3 names have a bar on 2026-12-08")
    assert "B.X (2026-12-07)" in line and "C.X (no file)" in line


# --- permutation inference --------------------------------------------------------------------
def test_permutation_statistic_matches_the_t_test_statistic_and_finds_signal():
    px, recs = synthetic(n_scored=40)
    plan = {**PLAN, "sample": {**PLAN["sample"], "first_asof": "2025-01-01"}}
    panel = attach_outcomes(snapshot_panel(recs, plan), px, horizons=(1, 5))
    h3 = plan["primary"][2]
    t_obs, p = permutation_test(panel, h3, 20, 4, n_perm=199, seed=1)
    ref = nw_mean_test(daily_incremental(panel, "risk", "fwd_vol_5", "past_vol", 20,
                                         model="loglin").to_numpy(), 4)
    assert t_obs == pytest.approx(ref.t, rel=1e-9)
    assert p == pytest.approx(1 / 200)                 # strongest possible with 199 draws
    h1 = plan["primary"][0]
    t1, _ = permutation_test(panel, h1, 20, 0, n_perm=19, seed=1)
    assert t1 == pytest.approx(nw_mean_test(daily_ic(panel, "good", "fwd_ret_1", 20).to_numpy(), 0).t)
    _, p_noise = permutation_test(panel, {**h3, "score": "noise"}, 20, 4, n_perm=199, seed=1)
    assert p_noise > 0.05


def test_plan_can_ask_for_permutation_inference_and_abs_return_outcome():
    px, recs = synthetic(n_scored=30)
    plan = {**PLAN, "permutations": 99, "seed": 3,
            "sample": {**PLAN["sample"], "first_asof": "2025-01-01"},
            "primary": [{**PLAN["primary"][2], "inference": "ticker_permutation"}],
            "secondary": [{"id": "A", "kind": "incremental", "score": "risk", "outcome": "fwd_abs",
                           "horizon": 1, "control": "past_vol", "model": "rank_poly3",
                           "inference": "ticker_permutation", "expected_sign": -1}]}
    panel = attach_outcomes(snapshot_panel(recs, plan), px, horizons=(1, 5))
    assert (panel["fwd_abs_1"].dropna() >= 0).all()
    res = evaluate_plan(plan, {"primary": panel}).set_index("id")
    assert res.loc["H3", "inference"] == "ticker_permutation" and res.loc["H3", "p"] <= 0.05
    assert res.loc["A", "n_dates"] == 30 and 0 < res.loc["A", "p"] <= 1


# --- range-based (Parkinson / ATR) measures ---------------------------------------------------
def test_range_measures_match_hand_computation():
    idx = pd.bdate_range("2026-01-01", periods=60)
    close = pd.DataFrame({"A": 100.0 + np.arange(60)}, index=idx)
    spread = 0.02 + 0.001 * np.arange(60)                      # high/low = exp(spread)
    high = close * np.exp(spread[:, None] / 2)
    low = close * np.exp(-spread[:, None] / 2)
    snap = pd.DataFrame({"date": [idx[40]], "ticker": ["A"]})
    out = attach_outcomes(snap, close, horizons=(1, 5), highs=high, lows=low, past_pvol=20, atr=14)
    pk = spread ** 2 / (4 * math.log(2))
    assert out["fwd_pvol_5"].iloc[0] == pytest.approx(math.sqrt(pk[41:46].mean()))
    assert out["fwd_pvol_1"].iloc[0] == pytest.approx(math.sqrt(pk[41]))
    assert out["past_pvol"].iloc[0] == pytest.approx(math.sqrt(pk[21:41].mean()))
    h, lo, c = high["A"].to_numpy(), low["A"].to_numpy(), close["A"].to_numpy()
    tr = [max(h[i] - lo[i], abs(h[i] - c[i - 1]), abs(lo[i] - c[i - 1])) for i in range(27, 41)]
    assert out["atr_pct"].iloc[0] == pytest.approx(np.mean(tr) / c[40])
    # no highs/lows given: columns are simply absent; a bad bar makes the value missing
    assert "fwd_pvol_5" not in attach_outcomes(snap, close, horizons=(5,)).columns
    bad = low.copy()
    bad.iloc[43, 0] = 0.0
    assert math.isnan(attach_outcomes(snap, close, horizons=(5,), highs=high, lows=bad)["fwd_pvol_5"].iloc[0])


def test_plan_with_parkinson_outcome_is_evaluated_end_to_end():
    from score_validation.walkforward.pipeline import plan_uses_ranges

    px, recs = synthetic(n_scored=30)
    rng = np.random.default_rng(0)
    rng_spread = np.abs(np.log(px).diff().fillna(0.01)) + rng.uniform(0.005, 0.02, px.shape)
    highs, lows = px * np.exp(rng_spread / 2), px * np.exp(-rng_spread / 2)
    plan = {**PLAN, "permutations": 49, "seed": 1,
            "sample": {**PLAN["sample"], "first_asof": "2025-01-01"},
            "primary": [{"id": "P", "kind": "incremental", "score": "risk", "outcome": "fwd_pvol",
                         "horizon": 5, "control": "past_pvol", "model": "loglin",
                         "inference": "ticker_permutation", "expected_sign": -1}],
            "secondary": [{"id": "Q", "kind": "incremental", "score": "risk", "outcome": "fwd_pvol",
                           "horizon": 5, "control": "atr_pct", "model": "loglin",
                           "inference": "ticker_permutation", "expected_sign": -1}]}
    assert plan_uses_ranges(plan) and not plan_uses_ranges(PLAN)
    panel = attach_outcomes(snapshot_panel(recs, plan), px, horizons=(1, 5), highs=highs, lows=lows)
    res = evaluate_plan(plan, {"primary": panel}).set_index("id")
    assert res.loc["P", "n_dates"] == 30 and res.loc["Q", "n_dates"] == 30
    assert 0 < res.loc["P", "p"] <= 1 and 0 < res.loc["Q", "p"] <= 1
