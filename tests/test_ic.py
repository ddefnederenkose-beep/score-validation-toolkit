"""New tests for score_validation.ic (the source script had no unit tests for these functions)."""

import numpy as np
import pandas as pd
import pytest

from score_validation.ic import boot, rank_ic, rank_ic_by_period, top_excess


def test_rank_ic_is_one_for_a_monotone_score_and_minus_one_for_the_reverse():
    s = pd.Series([1.0, 2.0, 3.0, 4.0])
    y = pd.Series([0.1, 0.5, 0.7, 2.0])  # monotone, not linear
    assert rank_ic(s, y) == pytest.approx(1.0)
    assert rank_ic(-s, y) == pytest.approx(-1.0)


def test_rank_ic_by_period_is_one_cross_section_per_period():
    d = pd.DataFrame({
        "q": ["a"] * 4 + ["b"] * 4,
        "s": [1, 2, 3, 4, 1, 2, 3, 4],
        "y": [1, 2, 3, 4, 4, 3, 2, 1],
    })
    ic = rank_ic_by_period(d, "s", "y", "q")
    assert ic["a"] == pytest.approx(1.0) and ic["b"] == pytest.approx(-1.0)


def test_top_excess_is_top_decile_mean_minus_overall_mean():
    d = pd.DataFrame({"s": np.arange(20.0), "y": np.arange(20.0)})
    # top 10% of 20 rows = 2 rows (y = 18, 19), overall mean 9.5
    assert top_excess(d, "s", "y") == pytest.approx(18.5 - 9.5)


def test_top_excess_within_groups_is_size_weighted():
    a = pd.DataFrame({"g": "a", "s": np.arange(20.0), "y": np.arange(20.0)})
    b = pd.DataFrame({"g": "b", "s": np.arange(10.0), "y": np.zeros(10)})
    d = pd.concat([a, b], ignore_index=True)
    assert top_excess(d, "s", "y", within="g") == pytest.approx((9.0 * 20 + 0.0 * 10) / 30)


def test_boot_interval_brackets_the_mean_and_ignores_nan():
    rng = np.random.default_rng(0)
    v = np.r_[rng.normal(1.0, 0.5, 400), [np.nan, np.inf]]
    lo, hi = boot(v, n=1000)
    assert lo < 1.0 < hi and hi - lo < 0.2
    assert np.allclose(boot(v, n=200), boot(v, n=200))  # default is seeded
