import pytest

from score_validation.stats.bootstrap import paired_bootstrap, placebo_scores


def test_clear_improvement_is_significant():
    weeks = [f"w{i}" for i in range(30)]
    a = {w: 0.01 * (i % 5) for i, w in enumerate(weeks)}
    b = {w: v - 0.02 for w, v in a.items()}  # B always lower (better) by 0.02
    res = paired_bootstrap(a, b, n_resamples=2_000)
    assert res.observed_difference == pytest.approx(0.02)
    assert res.b_improves and res.significant
    assert res.rank_b_win_frac == 1.0


def test_identical_variants_are_not_significant():
    scores = {f"w{i}": float(i % 7) for i in range(40)}
    res = paired_bootstrap(scores, dict(scores), n_resamples=2_000)
    assert not res.significant


def test_needs_three_shared_units():
    with pytest.raises(ValueError):
        paired_bootstrap({"a": 1.0, "b": 2.0}, {"a": 1.0, "b": 2.0})


def test_placebo_keeps_values_but_permutes_them():
    scores = {f"w{i}": float(i) for i in range(20)}
    shuffled = placebo_scores(scores)
    assert sorted(shuffled.values()) == sorted(scores.values())
    assert shuffled != scores
