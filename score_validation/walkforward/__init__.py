"""Walk-forward logging of scores, and evaluation of the scores that have matured.

A score is logged the day it is produced; its outcome (forward return, forward volatility) is
measured later from prices. Because each record is hash-chained and stamped with the time it was
logged, the result cannot be back-fitted: records that were logged long after their as-of date
(a back-filled dump) are excluded by default.

Nothing here knows where scores come from. A ``ScoreSource`` hands over rows; ``InboxSource``
reads CSV/JSON files dropped in a folder. Add another source (a database export, an API client)
by implementing ``rows()``.
"""

from score_validation.walkforward.collector import (
    Collector,
    CollectResult,
    InboxSource,
    ScoreSource,
)
from score_validation.walkforward.evaluate import coverage, ic_report, matured_panel
from score_validation.walkforward.prices import YahooFetcher, refresh_prices
from score_validation.walkforward.records import ScoreRow, rows_from_dicts

__all__ = [
    "CollectResult", "Collector", "InboxSource", "ScoreRow", "ScoreSource", "YahooFetcher",
    "coverage", "ic_report", "matured_panel", "refresh_prices", "rows_from_dicts",
]
