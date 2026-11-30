"""Source: agenthon-t2@6b6baad harness/bootstrap.py. Paths named in comments below refer to the source repo.

Use here: compare two variants (e.g. two scoring or selection rules) scored on the same units (e.g.
the same backtest weeks). Scores here are *lower-better*, so pass negated returns
(``{week: -relative_return}``) and read ``b_improves`` as "B earned reliably more".

Paired bootstrap CI on the mean composite difference between two agent variants.

Ported in spirit from the Explaining Markets project's ``scoring/bootstrap.py``. Paired is the
whole point: both variants are scored on the *same* units, so every resample draws one set of
units and takes both variants' scores on exactly those units; the statistic is the
distribution of ``mean(A) - mean(B)``.

Two things this version does that the naive one must not skip:

* **Score on the normalized, clipped composite** (``eval_core._norm_composite``), never the raw
  one — the raw composite's scale varies 10^5x across cards and one unit dominates the mean.
* **Resample whole as-of-date clusters**, not individual units: the official leaderboard CI
  does this because cards written against the same date share one market shock and are not
  independent draws. Pass ``clusters={unit: asof}``.

Composite is lower-better. ``observed_difference = mean(A) - mean(B)``, so a **positive**
difference means B scored lower — B is the better variant. ``b_improves`` is true when the
whole 95% interval sits above zero (B reliably below A); ``b_worse`` when it sits below zero.
"""

from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PairedBootstrap:
    n_units: int
    n_clusters: int
    n_resamples: int
    mean_a: float
    mean_b: float
    observed_difference: float  # mean_a - mean_b ; positive => B better (lower composite)
    ci_low: float
    ci_high: float
    alpha: float
    p_b_not_better: float  # share of resamples with (mean_a - mean_b) <= 0
    rank_b_win_frac: float  # fraction of units where B's score is strictly below A's

    @property
    def b_improves(self) -> bool:
        return self.ci_low > 0.0

    @property
    def b_worse(self) -> bool:
        return self.ci_high < 0.0

    @property
    def significant(self) -> bool:
        return self.b_improves or self.b_worse


def paired_bootstrap(
    scores_a: dict[str, float],
    scores_b: dict[str, float],
    *,
    clusters: dict[str, str] | None = None,
    n_resamples: int = 10_000,
    alpha: float = 0.05,
    seed: int = 20260831,
) -> PairedBootstrap:
    units = sorted(set(scores_a) & set(scores_b))
    if len(units) < 3:
        raise ValueError(f"need >=3 shared units, got {len(units)}")
    a = {u: float(scores_a[u]) for u in units}
    b = {u: float(scores_b[u]) for u in units}
    n = len(units)
    mean_a = sum(a.values()) / n
    mean_b = sum(b.values()) / n
    rank_b_win = sum(1 for u in units if b[u] < a[u]) / n

    cl = clusters or {u: u for u in units}
    groups: dict[str, list[str]] = defaultdict(list)
    for u in units:
        groups[cl.get(u, u)].append(u)
    keys = list(groups)

    rng = random.Random(seed)
    diffs: list[float] = []
    for _ in range(n_resamples):
        pick = [u for _ in keys for u in groups[rng.choice(keys)]]
        m = len(pick)
        diffs.append(sum(a[u] for u in pick) / m - sum(b[u] for u in pick) / m)
    diffs.sort()
    lo = diffs[int((alpha / 2.0) * (len(diffs) - 1))]
    hi = diffs[int((1.0 - alpha / 2.0) * (len(diffs) - 1))]
    return PairedBootstrap(
        n_units=n,
        n_clusters=len(keys),
        n_resamples=n_resamples,
        mean_a=mean_a,
        mean_b=mean_b,
        observed_difference=mean_a - mean_b,
        ci_low=lo,
        ci_high=hi,
        alpha=alpha,
        p_b_not_better=sum(1 for d in diffs if d <= 0.0) / len(diffs),
        rank_b_win_frac=rank_b_win,
    )


def placebo_scores(scores: dict[str, float], *, seed: int = 12345) -> dict[str, float]:
    """``scores`` with the values permuted across units — same marginal, no unit-level signal.
    Independent seed from the bootstrap on purpose."""
    units = list(scores)
    vals = list(scores.values())
    random.Random(seed).shuffle(vals)
    return dict(zip(units, vals, strict=True))
