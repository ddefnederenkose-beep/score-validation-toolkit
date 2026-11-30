"""Source: Liquidity-Arena@50250a9 src/liquidity_arena/deflated_sharpe.py. Paths named in comments below refer to the source repo.

Deflated Sharpe Ratio (Bailey & Lopez de Prado, 2014) — discounts a reported
Sharpe by how many strategy/parameter variants were tried before it, and by the
non-normality of the return stream. Answers "is this actually good, or did I just
try enough things to find a lucky one?"

Two pieces combine:

1. :func:`expected_max_sharpe` (SR0) — the Sharpe you'd expect to see as the *best*
   of ``N`` trials by pure luck, given how much trial Sharpes vary. More trials or
   more variance among them → a higher bar to clear.
2. :func:`probabilistic_sharpe_ratio` (PSR) — P(true Sharpe > benchmark), adjusted
   for the sample's skew/kurtosis and length, per Bailey & Lopez de Prado (2012).

:func:`deflated_sharpe_ratio` (DSR) is the PSR of the best observed Sharpe evaluated
against SR0 instead of against 0 — i.e. "is this Sharpe still good after accounting
for how many things I tried?" Only uses the standard library (``statistics.NormalDist``)
plus numpy, which are already project dependencies.

**Units note.** Every Sharpe passed here must be *per period*, measured at the same
frequency as ``n_obs`` (e.g. daily mean / daily stdev with ``n_obs`` = number of days). Do NOT
pass the annualized Sharpe from ``score_validation.metrics.sharpe_ratio``: an annualized daily Sharpe is
~16x larger and makes PSR/DSR report near-certainty for noise. Use
:func:`per_period_sharpe` and :func:`psr_from_returns` to avoid the mix-up.
"""

from __future__ import annotations

import math
from statistics import NormalDist

import numpy as np

_NORM = NormalDist()
_EULER_MASCHERONI = 0.5772156649015329


def expected_max_sharpe(trial_sharpes: list[float]) -> float:
    """SR0 — the expected maximum Sharpe among ``N`` independent trials by pure
    luck, given the variance of Sharpe across those trials. Needs >= 2 trials with
    nonzero variance; returns 0.0 otherwise (no selection-bias correction to apply)."""
    n = len(trial_sharpes)
    if n < 2:
        return 0.0
    sigma = float(np.std(trial_sharpes, ddof=1))
    if sigma == 0.0:
        return 0.0
    z1 = _NORM.inv_cdf(1.0 - 1.0 / n)
    z2 = _NORM.inv_cdf(1.0 - 1.0 / (n * math.e))
    return sigma * ((1 - _EULER_MASCHERONI) * z1 + _EULER_MASCHERONI * z2)


def sample_skew_kurtosis(returns: np.ndarray) -> tuple[float, float]:
    """(skew, kurtosis) of periodic returns — kurtosis is non-excess (normal ≈ 3.0).
    Falls back to the normal-distribution values (0.0, 3.0) for tiny/degenerate
    samples, which makes :func:`probabilistic_sharpe_ratio` reduce to its
    normal-approximation form."""
    r = np.asarray(returns, dtype=float)
    if r.size < 3:
        return 0.0, 3.0
    sd = r.std(ddof=1)
    if sd == 0:
        return 0.0, 3.0
    z = (r - r.mean()) / sd
    return float(np.mean(z**3)), float(np.mean(z**4))


def probabilistic_sharpe_ratio(
    observed_sharpe: float,
    benchmark_sharpe: float,
    n_obs: int,
    skew: float = 0.0,
    kurtosis: float = 3.0,
) -> float:
    """PSR — P(true Sharpe > ``benchmark_sharpe``) given ``observed_sharpe`` over
    ``n_obs`` periods. ``kurtosis`` is non-excess (normal distribution = 3.0)."""
    if n_obs < 2:
        return 0.0
    sr = observed_sharpe
    numerator = (sr - benchmark_sharpe) * math.sqrt(n_obs - 1)
    denom = math.sqrt(max(1e-12, 1 - skew * sr + (kurtosis - 1) / 4 * sr**2))
    return float(_NORM.cdf(numerator / denom))


def deflated_sharpe_ratio(
    observed_sharpe: float,
    trial_sharpes: list[float],
    n_obs: int,
    skew: float = 0.0,
    kurtosis: float = 3.0,
) -> float:
    """DSR — PSR of ``observed_sharpe`` (should be the max of ``trial_sharpes``)
    against the expected-max-by-luck benchmark implied by ``trial_sharpes``. In
    [0, 1]; read it as "probability this Sharpe reflects real edge, not selection
    bias from trying ``len(trial_sharpes)`` variants."
    """
    sr0 = expected_max_sharpe(trial_sharpes)
    return probabilistic_sharpe_ratio(observed_sharpe, sr0, n_obs, skew, kurtosis)


def per_period_sharpe(returns: np.ndarray) -> float:
    """Mean / sample stdev of periodic returns, NOT annualized (added to the source version)."""
    r = np.asarray(returns, dtype=float)
    if r.size < 2:
        return 0.0
    sd = r.std(ddof=1)
    return 0.0 if sd == 0 else float(r.mean() / sd)


def psr_from_returns(returns: np.ndarray, benchmark_sharpe: float = 0.0) -> float:
    """PSR computed straight from periodic returns, with units handled (added to the source version).

    ``benchmark_sharpe`` is per period too.
    """
    r = np.asarray(returns, dtype=float)
    skew, kurt = sample_skew_kurtosis(r)
    return probabilistic_sharpe_ratio(
        per_period_sharpe(r), benchmark_sharpe, int(r.size), skew, kurt
    )
