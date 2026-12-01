"""Keep daily prices up to date for the tickers that have logged scores."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Protocol

from score_validation.data.bars import DailyBar, PriceFetchError
from score_validation.data.retry import with_retries
from score_validation.data.store import DEFAULT_PRICES_DIR, load_bars, write_bars


class PriceFetcher(Protocol):
    def fetch(self, ticker: str, start: date, end: date) -> tuple[DailyBar, ...]: ...


class YahooFetcher:
    """Daily bars from Yahoo Finance through the optional ``yfinance`` package
    (``pip install yfinance``). Closes are adjusted for splits and dividends, which is what a
    forward return needs."""

    def fetch(self, ticker: str, start: date, end: date) -> tuple[DailyBar, ...]:
        try:
            import yfinance as yf
        except ImportError as exc:
            raise PriceFetchError("yfinance is not installed (pip install yfinance)") from exc
        try:
            frame = yf.Ticker(ticker).history(
                start=start.isoformat(), end=(end + timedelta(days=1)).isoformat(), auto_adjust=True
            )
        except Exception as exc:  # network and parsing errors are retried by the caller
            raise PriceFetchError(f"{ticker}: {exc}") from exc
        if frame is None or frame.empty:
            raise PriceFetchError(f"{ticker}: no bars between {start} and {end}")
        return tuple(
            DailyBar(
                idx.date(), float(r["Close"]), float(r.get("High", 0) or 0),
                float(r.get("Low", 0) or 0), float(r.get("Volume", 0) or 0),
            )
            for idx, r in frame.iterrows()
            if r["Close"] == r["Close"] and r["Close"] > 0
        )


def refresh_prices(
    fetcher: PriceFetcher,
    tickers: list[str],
    prices_dir: Path = DEFAULT_PRICES_DIR,
    *,
    today: date | None = None,
    first_fetch_days: int = 60,
    overlap_days: int = 7,
    sleep=None,
) -> dict[str, str]:
    """Fetch new bars for each ticker and merge them into its price file. Returns ``{ticker:
    problem}`` for the tickers that failed; one failure never stops the others.

    The last ``overlap_days`` are fetched again so a late correction replaces the old bar.
    """
    today = today or date.today()
    problems: dict[str, str] = {}
    prices_dir.mkdir(parents=True, exist_ok=True)
    for ticker in tickers:
        existing: dict[date, DailyBar] = {}
        try:
            old = load_bars(ticker, prices_dir)
            for d, r in old.iterrows():
                existing[d.date()] = DailyBar(
                    d.date(), float(r["close"]), float(r.get("high", 0)),
                    float(r.get("low", 0)), float(r.get("volume", 0)),
                )
            start = max(existing) - timedelta(days=overlap_days)
        except FileNotFoundError:
            start = today - timedelta(days=first_fetch_days)
        kwargs = {} if sleep is None else {"sleep": sleep}
        try:
            fresh = with_retries(lambda t=ticker, s=start: fetcher.fetch(t, s, today), **kwargs)
        except PriceFetchError as exc:
            problems[ticker] = str(exc)
            continue
        existing.update({b.date: b for b in fresh})
        write_bars(ticker, tuple(existing[d] for d in sorted(existing)), prices_dir)
    return problems
