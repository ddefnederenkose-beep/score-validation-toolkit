"""Rolling evaluation windows that never see the future, plus two small helpers.

Every trading day (every ``step``-th) in the available history is a candidate window start, so
windows overlap heavily. Overlap must be handled in the statistics (e.g. block or clustered
bootstrap), not by pretending the windows are independent.

Each window uses only data up to the day before it opens: ``as_of`` is strictly before entry.
"""

from __future__ import annotations

import pandas as pd

# Defaults from the original use: a 23-trading-day (about five-week) window, and 253 rows of
# history so that a 12-month signal can be computed at the first window.
WINDOW_DAYS = 23
MIN_HISTORY_DAYS = 253


def window_plan(
    closes: pd.DataFrame,
    benchmark: pd.Series,
    step: int = 5,
    *,
    window_days: int = WINDOW_DAYS,
    min_history_days: int = MIN_HISTORY_DAYS,
) -> list[tuple[pd.Timestamp, pd.Timestamp, pd.Timestamp, pd.Timestamp]]:
    """(start, entry, end, as_of) for every ``step``-th trading day with enough history.

    The trading calendar is the benchmark's. ``as_of`` is the last close strictly before the
    entry day, so nothing from the window itself can be seen. ``end`` is ``window_days`` sessions
    after entry; a start needs at least ``min_history_days`` rows of ``closes`` up to ``as_of``.
    """
    cal = pd.DatetimeIndex(sorted(pd.to_datetime(benchmark.index)))
    plan = []
    for i in range(1, len(cal) - window_days, step):
        as_of = cal[i - 1]
        if (closes.index <= as_of).sum() < min_history_days:
            continue
        plan.append((cal[i], cal[i], cal[i + window_days], as_of))
    return plan


def cap_and_redistribute(weights: dict[str, float], cap: float) -> dict[str, float] | None:
    """Scale weights to sum to 1 with none above ``cap``.

    Names that hit the cap are fixed there. The rest are rescaled to fill what's left, and any
    that then exceed the cap are fixed too. Returns None if the cap makes the book infeasible
    (n * cap < 1).
    """
    total = sum(weights.values())
    if total <= 0 or len(weights) * cap < 1 - 1e-12:
        return None
    w = {k: v / total for k, v in weights.items()}
    fixed: set[str] = set()
    while True:
        newly = [k for k in w if k not in fixed and w[k] > cap + 1e-12]
        if not newly:
            return w
        for k in newly:
            w[k] = cap
            fixed.add(k)
        free = [k for k in w if k not in fixed]
        if not free:
            return None
        remaining = 1.0 - cap * len(fixed)
        free_total = sum(w[k] for k in free)
        for k in free:
            w[k] = remaining * (w[k] / free_total) if free_total > 0 else remaining / len(free)


def nth_day_after(benchmark: pd.Series, day: pd.Timestamp, n: int) -> pd.Timestamp | None:
    cal = pd.DatetimeIndex(sorted(pd.to_datetime(benchmark.index)))
    later = cal[cal >= day]
    return later[n] if len(later) > n else None
