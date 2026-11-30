"""Adapted from bocconi-gtc tests/test_screen.py (main @ 6490ae3a). Tests that needed the GTC
universe, fundamentals or earnings dates were dropped; the rest call the generic functions."""

import numpy as np
import pandas as pd
import pytest

from score_validation.signals import ScreenConfig, build_screen, percentile_score, price_signals

N = 300
IDX = pd.bdate_range("2025-07-01", periods=N)
MOM = {"mom_12_1": 1.0}


def _path(annual_drift):
    daily = (1 + annual_drift) ** (1 / 252) - 1
    return 100 * (1 + daily) ** np.arange(N)


def _reasons(table):
    return dict(zip(table["ticker"], table["excluded_because"], strict=True))


def test_price_signals_known_values():
    closes = pd.DataFrame({"UP": _path(0.30)}, index=IDX)
    s = price_signals(closes).loc["UP"]
    assert s["mom_12_1"] > 0 and s["ret_3m"] > 0
    assert s["pct_from_high"] == 0.0
    assert s["vol_3m"] < 1e-6  # smooth path


def test_ranking_prefers_momentum():
    closes = pd.DataFrame(
        {"WIN": _path(0.60), "MID": _path(0.10), "LOSE": _path(-0.30)}, index=IDX
    )
    volumes = pd.DataFrame(1_000_000.0, index=IDX, columns=closes.columns)
    table = build_screen(closes, volumes, MOM)
    assert list(table["ticker"]) == ["WIN", "MID", "LOSE"]
    assert table["eligible"].all()


def test_short_history_and_illiquid_names_are_kept_but_ineligible():
    closes = pd.DataFrame({"OK": _path(0.1), "NEW": _path(0.5), "THIN": _path(0.5)}, index=IDX)
    closes.loc[IDX[:200], "NEW"] = np.nan
    volumes = pd.DataFrame({"OK": 1e6, "NEW": 1e6, "THIN": 10.0}, index=IDX)
    table = build_screen(closes, volumes, MOM, config=ScreenConfig(min_adv_usd=1e6))
    assert table.loc[0, "ticker"] == "OK"
    assert _reasons(table) == {"OK": "", "NEW": "short history", "THIN": "illiquid"}
    assert table["score"].isna().sum() == 2


def test_missing_and_stale_price_series_are_marked():
    closes = pd.DataFrame({"OK": _path(0.1), "OLD": _path(0.1)}, index=IDX)
    closes.loc[IDX[-10:], "OLD"] = np.nan
    table = build_screen(closes, None, MOM, tickers=["OK", "OLD", "NONE"])
    reasons = _reasons(table)
    assert reasons["OK"] == ""
    assert reasons["OLD"].startswith("stale prices")
    assert reasons["NONE"] == "no prices"


def test_zero_volume_means_unreported_not_illiquid():
    closes = pd.DataFrame({"A": _path(0.1)}, index=IDX)
    volumes = pd.DataFrame({"A": 1e6}, index=IDX)
    volumes.iloc[-30:, 0] = 0.0
    table = build_screen(closes, volumes, MOM, config=ScreenConfig(min_adv_usd=50e6))
    assert table.loc[0, "excluded_because"] == ""


def test_dollar_liquidity_floor_applies_to_every_listing():
    closes = pd.DataFrame({"T": _path(0.1), "7203.T": _path(0.1)}, index=IDX)  # already USD
    volumes = pd.DataFrame({"T": 10.0, "7203.T": 1e7}, index=IDX)
    assert _reasons(build_screen(closes, volumes, MOM)) == {"T": "illiquid", "7203.T": ""}


def test_unknown_liquidity_is_excluded_when_volumes_are_supplied():
    closes = pd.DataFrame({"GOOD": _path(0.2), "NOVOL": _path(0.2)}, index=IDX)
    volumes = pd.DataFrame({"GOOD": 1e6}, index=IDX)  # NOVOL has no volume column at all
    reasons = _reasons(build_screen(closes, volumes, MOM))
    assert reasons["GOOD"] == "" and reasons["NOVOL"] == "no volume data"
    # ...but with no volume data at all, the liquidity test simply does not apply.
    assert all(r == "" for r in build_screen(closes, None, MOM)["excluded_because"])


def test_score_uses_only_present_signals_instead_of_imputing_the_median():
    # Same weights as the original test (0.40 + 0.15 price, 0.45 on a signal one name lacks).
    frame = pd.DataFrame(
        {
            "mom_12_1": [0.1, 0.4],
            "ret_3m": [0.01, 0.05],
            "extra": [0.0, np.nan],  # COVERED has it (and ranks lowest), UNCOVERED does not
            "eligible": [True, True],
        },
        index=["COVERED", "UNCOVERED"],
    )
    table = percentile_score(frame, {"mom_12_1": 0.40, "ret_3m": 0.15, "extra": 0.45})
    assert table.loc["UNCOVERED", "signals_used"] == pytest.approx(0.55)
    assert table.loc["COVERED", "signals_used"] == pytest.approx(1.0)
    # Its score is a momentum percentile, not a momentum percentile blended with a free 0.5.
    assert table.loc["UNCOVERED", "score"] == pytest.approx(1.0)
