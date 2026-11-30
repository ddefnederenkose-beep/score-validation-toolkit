"""Performance metrics for a daily equity portfolio, absolute and relative to a benchmark.

Source: Liquidity-Arena@50250a9 ``src/liquidity_arena/risk/metrics.py``. Changes: annualize at
252 trading days instead of crypto's 365, drop the intraday/leaderboard resampling helpers, and
add benchmark-relative quantities.

Conventions
-----------
- Absolute metrics take periodic *returns* or an *equity curve* as documented per function; use
  :func:`returns_from_equity` to convert.
- Relative metrics take two aligned daily equity (or index level) curves of equal length.
- ``rf`` is per period (default 0).
- :func:`relative_return` is a time-weighted relative return vs the benchmark. With no external
  cash flows, time-weighted return equals simple total return, so it is
  ``portfolio total return - benchmark total return`` (a difference, not a ratio). If an
  evaluation defines it differently, change it here in ONE place.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

TRADING_DAYS_PER_YEAR = 252.0


def returns_from_equity(equity: np.ndarray) -> np.ndarray:
    """Simple periodic returns from an equity curve. Drops the first point."""
    equity = np.asarray(equity, dtype=float)
    if equity.size < 2:
        return np.array([], dtype=float)
    return equity[1:] / equity[:-1] - 1.0


def annualization_factor(periods_per_year: float) -> float:
    return float(np.sqrt(periods_per_year))


def _annualize_return(total_return: float, years: float) -> float:
    """Annualize a total return, robust to wipeout (equity <= 0 → total_return <= -1) and to
    tiny spans (return ±inf instead of raising OverflowError)."""
    base = 1.0 + total_return
    if years <= 0:
        return 0.0
    if base <= 0:
        return -1.0  # total loss (or worse) → -100% annualized; avoids complex exponentiation
    try:
        return float(base ** (1.0 / years) - 1.0)
    except OverflowError:
        return float("inf") if base > 1.0 else -1.0


def sharpe_ratio(
    returns: np.ndarray, rf: float = 0.0, periods_per_year: float = TRADING_DAYS_PER_YEAR
) -> float:
    r = np.asarray(returns, dtype=float)
    if r.size < 2:
        return 0.0
    excess = r - rf
    sd = excess.std(ddof=1)
    if sd == 0:
        return 0.0
    return float(excess.mean() / sd * annualization_factor(periods_per_year))


def sortino_ratio(
    returns: np.ndarray,
    rf: float = 0.0,
    periods_per_year: float = TRADING_DAYS_PER_YEAR,
    target: float = 0.0,
) -> float:
    """Like Sharpe but penalizes only downside deviation below ``target``.

    Downside deviation uses the full sample size in the denominator (the standard
    convention), so upside periods contribute 0 but still count.
    """
    r = np.asarray(returns, dtype=float)
    if r.size < 2:
        return 0.0
    excess = r - rf
    downside = np.minimum(r - target, 0.0)
    dd = np.sqrt(np.mean(downside**2))
    if dd == 0:
        return 0.0
    return float(excess.mean() / dd * annualization_factor(periods_per_year))


def max_drawdown(equity: np.ndarray) -> float:
    """Maximum peak-to-trough drawdown of an equity curve, as a positive fraction (0.20 = 20%)."""
    equity = np.asarray(equity, dtype=float)
    if equity.size < 2:
        return 0.0
    running_peak = np.maximum.accumulate(equity)
    drawdowns = (equity - running_peak) / running_peak
    return float(-drawdowns.min())


def calmar_ratio(equity: np.ndarray, periods_per_year: float = TRADING_DAYS_PER_YEAR) -> float:
    """Annualized return divided by max drawdown."""
    equity = np.asarray(equity, dtype=float)
    if equity.size < 2:
        return 0.0
    total_return = equity[-1] / equity[0] - 1.0
    years = (equity.size - 1) / periods_per_year
    if years <= 0:
        return 0.0
    ann_return = _annualize_return(total_return, years)
    mdd = max_drawdown(equity)
    if mdd == 0:
        return 0.0
    return float(ann_return / mdd)


@dataclass(slots=True)
class PerformanceReport:
    n_periods: int
    total_return: float
    annualized_return: float
    annualized_vol: float
    sharpe: float
    sortino: float
    max_drawdown: float
    calmar: float
    win_rate: float

    def as_dict(self) -> dict[str, float]:
        return asdict(self)


def performance_report(
    equity: np.ndarray,
    rf: float = 0.0,
    periods_per_year: float = TRADING_DAYS_PER_YEAR,
) -> PerformanceReport:
    """One-shot absolute scorecard from an equity curve."""
    equity = np.asarray(equity, dtype=float)
    r = returns_from_equity(equity)
    if r.size == 0:
        return PerformanceReport(0, 0, 0, 0, 0, 0, 0, 0, 0)

    total_return = float(equity[-1] / equity[0] - 1.0)
    years = (equity.size - 1) / periods_per_year
    ann_return = _annualize_return(total_return, years)
    # vol is undefined for a single return — report 0 rather than a nan (avoids ddof warning)
    ann_vol = float(r.std(ddof=1) * annualization_factor(periods_per_year)) if r.size > 1 else 0.0

    return PerformanceReport(
        n_periods=int(r.size),
        total_return=total_return,
        annualized_return=float(ann_return),
        annualized_vol=ann_vol,
        sharpe=sharpe_ratio(r, rf, periods_per_year),
        sortino=sortino_ratio(r, rf, periods_per_year),
        max_drawdown=max_drawdown(equity),
        calmar=calmar_ratio(equity, periods_per_year),
        win_rate=float((r > 0).mean()),
    )


# --- benchmark-relative --------------------------------------------------------------------
def _aligned(portfolio: np.ndarray, benchmark: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    p = np.asarray(portfolio, dtype=float)
    b = np.asarray(benchmark, dtype=float)
    if p.shape != b.shape:
        raise ValueError(f"portfolio and benchmark curves differ in length: {p.shape} vs {b.shape}")
    return p, b


def relative_return(portfolio: np.ndarray, benchmark: np.ndarray) -> float:
    """Portfolio total return minus benchmark total return over the whole curve."""
    p, b = _aligned(portfolio, benchmark)
    if p.size < 2:
        return 0.0
    return float((p[-1] / p[0] - 1.0) - (b[-1] / b[0] - 1.0))


def tracking_error(
    portfolio: np.ndarray, benchmark: np.ndarray, periods_per_year: float = TRADING_DAYS_PER_YEAR
) -> float:
    """Annualized standard deviation of daily active returns (portfolio minus benchmark)."""
    p, b = _aligned(portfolio, benchmark)
    active = returns_from_equity(p) - returns_from_equity(b)
    if active.size < 2:
        return 0.0
    return float(active.std(ddof=1) * annualization_factor(periods_per_year))


def information_ratio(
    portfolio: np.ndarray, benchmark: np.ndarray, periods_per_year: float = TRADING_DAYS_PER_YEAR
) -> float:
    """Annualized mean active return divided by tracking error."""
    p, b = _aligned(portfolio, benchmark)
    active = returns_from_equity(p) - returns_from_equity(b)
    if active.size < 2:
        return 0.0
    sd = active.std(ddof=1)
    if sd == 0:
        return 0.0
    return float(active.mean() / sd * annualization_factor(periods_per_year))


def beta(portfolio: np.ndarray, benchmark: np.ndarray) -> float:
    """OLS beta of daily portfolio returns on daily benchmark returns."""
    p, b = _aligned(portfolio, benchmark)
    rp, rb = returns_from_equity(p), returns_from_equity(b)
    if rb.size < 2:
        return 0.0
    var = rb.var(ddof=1)
    if var == 0:
        return 0.0
    return float(np.cov(rp, rb, ddof=1)[0, 1] / var)
