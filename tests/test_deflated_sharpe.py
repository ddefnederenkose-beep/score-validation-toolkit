"""Source: Liquidity-Arena@50250a9 tests/test_deflated_sharpe.py. Paths named in comments below refer to the source repo."""

import numpy as np
import pytest

from score_validation.metrics import sharpe_ratio
from score_validation.stats.deflated_sharpe import (
    deflated_sharpe_ratio,
    expected_max_sharpe,
    per_period_sharpe,
    probabilistic_sharpe_ratio,
    psr_from_returns,
    sample_skew_kurtosis,
)


def test_expected_max_sharpe_needs_at_least_two_trials():
    assert expected_max_sharpe([]) == 0.0
    assert expected_max_sharpe([1.0]) == 0.0


def test_expected_max_sharpe_zero_variance_is_zero():
    assert expected_max_sharpe([1.0, 1.0, 1.0]) == 0.0


def test_expected_max_sharpe_grows_with_trial_count():
    rng = np.random.default_rng(0)
    sample = list(rng.normal(0, 1.0, 10))
    small = expected_max_sharpe(sample[:3])
    big = expected_max_sharpe(sample + list(rng.normal(0, 1.0, 90)))
    assert big > small  # more trials -> higher expected max by luck alone


def test_probabilistic_sharpe_ratio_bounded():
    psr = probabilistic_sharpe_ratio(2.0, 0.0, n_obs=500)
    assert 0.0 <= psr <= 1.0


def test_probabilistic_sharpe_ratio_higher_for_larger_observed_sharpe():
    low = probabilistic_sharpe_ratio(0.1, 0.0, n_obs=30)
    high = probabilistic_sharpe_ratio(0.5, 0.0, n_obs=30)
    assert high > low


def test_probabilistic_sharpe_ratio_more_observations_more_confident():
    # Same observed Sharpe, more history -> more confident it's real (PSR closer to 1
    # when the Sharpe is genuinely positive).
    short = probabilistic_sharpe_ratio(0.3, 0.0, n_obs=10)
    long = probabilistic_sharpe_ratio(0.3, 0.0, n_obs=200)
    assert long > short


def test_deflated_sharpe_ratio_decreases_with_more_trials():
    rng = np.random.default_rng(1)
    trials = list(rng.normal(0, 1.0, 50))
    best = max(trials)
    dsr_many = deflated_sharpe_ratio(best, trials, n_obs=1000)
    dsr_few = deflated_sharpe_ratio(best, trials[:3], n_obs=1000)
    assert dsr_many < dsr_few  # same "winning" Sharpe is less impressive out of more trials


def test_sample_skew_kurtosis_normal_like_returns():
    rng = np.random.default_rng(2)
    r = rng.normal(0, 0.01, 5000)
    skew, kurt = sample_skew_kurtosis(r)
    assert abs(skew) < 0.2
    assert abs(kurt - 3.0) < 0.5


def test_sample_skew_kurtosis_tiny_sample_falls_back_to_normal():
    assert sample_skew_kurtosis(np.array([0.01])) == (0.0, 3.0)


def test_psr_from_returns_uses_per_period_units():
    rng = np.random.default_rng(3)
    noise = rng.normal(0.0002, 0.01, 60)  # ~3 months of near-zero-edge daily returns
    psr = psr_from_returns(noise)
    assert 0.3 < psr < 0.9  # uncertain, as it should be
    # The trap: feeding the annualized Sharpe claims near-certainty for the same data.
    wrong = probabilistic_sharpe_ratio(sharpe_ratio(noise), 0.0, n_obs=60)
    assert wrong > psr
    assert per_period_sharpe(noise) * np.sqrt(252) == pytest.approx(sharpe_ratio(noise))
