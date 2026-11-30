"""The daily-bar type and fetch error shared by every price source.

Source: exp-markets@9047006 ``src/expmkt/data/sources/prices.py``, keeping only
``DailyBar`` and ``PriceFetchError``. The Alpha Vantage fetcher is dropped: its free tier
caps at 25 requests/day, and Yahoo (``yahoo_prices.py``) replaced it there too.

``QuoteMeta`` was moved here from the Bocconi GTC project's ``yahoo_prices.py`` (the fetcher
itself is not part of this package), so the price store does not depend on one data source.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date


class PriceFetchError(Exception):
    """The price fetch failed, was rate-limited, or returned an unparseable payload."""


@dataclass(frozen=True, slots=True)
class DailyBar:
    date: date
    close: float
    # 0.0 means "not populated", not "the value is zero": a real high/low/volume is never <= 0,
    # so callers that need these fields check for a non-positive value before trusting them.
    high: float = 0.0
    low: float = 0.0
    volume: float = 0.0


@dataclass(frozen=True, slots=True)
class QuoteMeta:
    """What the price source says about the listing behind a price series.

    ``currency`` is the currency the *prices* are quoted in, which is not always the ISO code a
    data vendor shows: London quotes in pence (``GBp``), Johannesburg in cents (``ZAc``).
    """

    currency: str
    instrument_type: str
    exchange_tz: str
