"""Source: Liquidity-Arena@50250a9 tests/test_metrics.py (adapted). Paths named in comments below refer to the source repo."""

import numpy as np
import pytest

from score_validation.metrics import (
    TRADING_DAYS_PER_YEAR,
    beta,
    information_ratio,
    max_drawdown,
    performance_report,
    relative_return,
    returns_from_equity,
    sharpe_ratio,
    sortino_ratio,
    tracking_error,
)


def test_max_drawdown_simple():
    # 100 -> 120 -> 90 -> 130 : worst peak-to-trough is 120 -> 90 = 25%
    equity = np.array([100, 120, 90, 130], dtype=float)
    assert abs(max_drawdown(equity) - 0.25) < 1e-9


def test_max_drawdown_monotonic_is_zero():
    assert max_drawdown(np.array([1.0, 2.0, 3.0])) == 0.0


def test_sharpe_scales_with_annualization():
    rng = np.random.default_rng(0)
    r = rng.normal(0.001, 0.01, size=1000)
    s_daily = sharpe_ratio(r, periods_per_year=252)
    s_minute = sharpe_ratio(r, periods_per_year=525_600)
    # more periods/year -> larger annualization factor -> larger annualized Sharpe
    assert s_minute > s_daily > 0


def test_sortino_ge_sharpe_when_downside_small():
    # returns with mild, symmetric-ish noise: Sortino should not be wildly off Sharpe
    r = np.array([0.01, 0.02, -0.005, 0.015, -0.002, 0.008])
    assert sortino_ratio(r) != 0.0
    assert sharpe_ratio(r) != 0.0


def test_sortino_ignores_upside_vol():
    # Big positive spikes inflate total vol (hurting Sharpe) but not downside vol.
    spiky = np.array([0.01, 0.20, -0.005, 0.30, -0.005])  # same downside, huge upside
    assert sortino_ratio(spiky) > sharpe_ratio(spiky)


def test_returns_from_equity_roundtrip():
    equity = np.array([100.0, 110.0, 99.0])
    r = returns_from_equity(equity)
    assert np.allclose(r, [0.1, -0.1])


def test_performance_report_flat_curve():
    rep = performance_report(np.array([100.0, 100.0, 100.0]))
    assert rep.total_return == 0.0
    assert rep.max_drawdown == 0.0
    assert rep.sharpe == 0.0


def test_performance_report_survives_wipeout():
    # equity goes negative (total_return < -1): must not raise (no complex exponentiation)
    rep = performance_report(np.array([1e8, 5e7, -4e8, -4e8]))
    assert rep.annualized_return == -1.0  # total loss, annualized
    assert np.isfinite(rep.sharpe)


# --- GTC additions: benchmark-relative metrics ------------------------------------------------
def test_default_annualization_is_trading_days():
    r = np.array([0.01, -0.005, 0.007, 0.002])
    assert sharpe_ratio(r) == sharpe_ratio(r, periods_per_year=TRADING_DAYS_PER_YEAR)


def test_relative_return_is_difference_of_total_returns():
    portfolio = np.array([1_000_000.0, 1_050_000.0, 1_100_000.0])  # +10%
    benchmark = np.array([500.0, 505.0, 510.0])  # +2%
    assert relative_return(portfolio, benchmark) == pytest.approx(0.08)


def test_holding_the_benchmark_has_zero_relative_return_and_te_and_beta_one():
    bench = np.array([100.0, 101.0, 99.5, 102.0, 103.0])
    port = bench * 10_000  # same path, different scale
    assert relative_return(port, bench) == pytest.approx(0.0)
    assert tracking_error(port, bench) == pytest.approx(0.0, abs=1e-12)
    assert information_ratio(port, bench) == 0.0
    assert beta(port, bench) == pytest.approx(1.0)


def test_relative_metrics_reject_misaligned_curves():
    with pytest.raises(ValueError):
        relative_return(np.array([1.0, 2.0]), np.array([1.0, 2.0, 3.0]))
