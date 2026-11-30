"""Rank information coefficient (IC) and top-group excess outcome, for testing whether a score
ranks the subsequent outcome (e.g. forward return) correctly.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def rank_ic(scores: pd.Series, outcomes: pd.Series) -> float:
    """Spearman rank correlation between a score and the outcome it should predict."""
    return scores.corr(outcomes, method="spearman")


def rank_ic_by_period(d: pd.DataFrame, score: str, y: str, period: str) -> pd.Series:
    """Rank IC within each value of ``period`` (e.g. date or quarter): one cross-section each."""
    return d.groupby(period)[[score, y]].apply(lambda g: rank_ic(g[score], g[y]))


def boot(vals, n=4000, rng: np.random.Generator | None = None):
    """95% bootstrap interval (2.5th, 97.5th percentile) of the mean of ``vals``; NaN/inf dropped.

    In the source script ``rng`` was one module-level ``np.random.default_rng(23)`` shared by
    every call; pass your own generator to reproduce that, or leave it None for a fresh one
    seeded with 23 on each call.
    """
    rng = np.random.default_rng(23) if rng is None else rng
    v = np.asarray(vals, float)
    v = v[np.isfinite(v)]
    ms = [v[rng.integers(0, len(v), len(v))].mean() for _ in range(n)]
    return np.percentile(ms, [2.5, 97.5])


def top_excess(d, score, y, within=None, top_frac: float = 0.10, min_k: int = 2):
    """Mean of ``y`` among the top ``top_frac`` of rows by ``score``, minus the mean of ``y`` over
    all rows (at least ``min_k`` rows in the top group).

    With ``within`` (a column name), this is computed inside each group and averaged with group
    sizes as weights -- e.g. within volatility quintiles, so the score is not credited merely for
    picking high-volatility names.
    """

    def one(g):
        k = max(min_k, int(len(g) * top_frac))
        return g.loc[g[score].nlargest(k).index, y].mean() - g[y].mean()
    if within is None:
        return one(d)
    parts = [(one(g), len(g)) for _, g in d.groupby(within)]
    return np.average([p[0] for p in parts], weights=[p[1] for p in parts])
