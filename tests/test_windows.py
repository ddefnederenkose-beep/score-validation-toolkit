"""Adapted from bocconi-gtc tests/test_rolling.py (@ fafeb24d). Tests of the GTC pick/weight
rules were dropped; the cap test's 18% limit is now just the ``cap`` argument."""

import numpy as np
import pandas as pd
import pytest

from score_validation.windows import cap_and_redistribute, nth_day_after, window_plan


def test_cap_and_redistribute_sums_to_one_and_respects_the_cap():
    w = cap_and_redistribute(
        {"a": 0.60, "b": 0.20, "c": 0.10, "d": 0.05, "e": 0.03, "f": 0.02}, 0.18
    )
    assert w is not None
    assert sum(w.values()) == pytest.approx(1.0)
    assert max(w.values()) <= 0.18 + 1e-9
    assert w["a"] == pytest.approx(0.18)


def test_cap_and_redistribute_refuses_an_infeasible_cap():
    assert cap_and_redistribute({"a": 0.5, "b": 0.5}, 0.18) is None


def test_window_plan_never_lets_the_as_of_day_reach_into_the_window():
    idx = pd.bdate_range("2020-01-01", periods=400)
    closes = pd.DataFrame({"A": np.ones(len(idx))}, index=idx)
    benchmark = pd.Series(100.0, index=idx)
    plan = window_plan(closes, benchmark, step=5)
    assert plan
    for start, entry, end, as_of in plan:
        assert as_of < entry == start
        assert as_of < entry < end
        assert (closes.index <= as_of).sum() >= 253


# --- new tests (not in the source repo) --------------------------------------------------------
def test_window_plan_parameters_set_window_length_and_history():
    idx = pd.bdate_range("2020-01-01", periods=120)
    closes = pd.DataFrame({"A": np.ones(len(idx))}, index=idx)
    benchmark = pd.Series(100.0, index=idx)
    plan = window_plan(closes, benchmark, step=1, window_days=10, min_history_days=60)
    assert plan
    cal = list(idx)
    for _start, entry, end, as_of in plan:
        assert cal.index(end) - cal.index(entry) == 10
        assert (closes.index <= as_of).sum() >= 60
        assert end <= idx[-1]


def test_nth_day_after_counts_sessions_and_returns_none_past_the_end():
    idx = pd.bdate_range("2020-01-01", periods=10)
    benchmark = pd.Series(1.0, index=idx)
    assert nth_day_after(benchmark, idx[2], 3) == idx[5]
    assert nth_day_after(benchmark, idx[2], 0) == idx[2]
    assert nth_day_after(benchmark, idx[8], 5) is None
