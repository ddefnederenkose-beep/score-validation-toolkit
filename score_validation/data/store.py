"""Read and write daily price files on disk (one CSV per ticker).

Layout of ``data/prices/``:

- ``<yahoo_ticker>.csv``: daily bars ``date,close,high,low,volume`` in the listing's own currency;
- ``<ISO>USD=X.csv``: FX rates in the same format (close = USD per unit);
- ``_quote_meta.csv``: one row per ticker with the quote currency and instrument type Yahoo
  reported.

Use :func:`load_usd_closes` for anything that compares stocks or sizes positions: it converts
every close to US dollars and refuses to guess when a currency or rate is unknown.
"""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path

import pandas as pd

from score_validation.data.bars import DailyBar, QuoteMeta
from score_validation.data.csvio import atomic_write_text
from score_validation.data.fx import fx_ticker, to_usd

DEFAULT_PRICES_DIR = Path("data/prices")
# Leading underscore: no ticker starts with one. A plain "meta.csv" collides with Meta Platforms'
# price file "META.csv" on case-insensitive filesystems (macOS, Windows).
META_FILE = "_quote_meta.csv"


def write_bars(yahoo_ticker: str, bars: tuple[DailyBar, ...], prices_dir: Path) -> Path:
    if yahoo_ticker.startswith("_") or "/" in yahoo_ticker:
        raise ValueError(f"invalid ticker for a price file name: {yahoo_ticker!r}")
    if not bars:
        raise ValueError(f"refusing to write an empty price file for {yahoo_ticker}")
    frame = pd.DataFrame([asdict(b) for b in bars])[["date", "close", "high", "low", "volume"]]
    frame["date"] = frame["date"].map(lambda d: d.isoformat())
    path = prices_dir / f"{yahoo_ticker}.csv"
    atomic_write_text(path, frame.to_csv(index=False))
    return path


def load_bars(yahoo_ticker: str, prices_dir: Path = DEFAULT_PRICES_DIR) -> pd.DataFrame:
    """One ticker's daily bars (columns close/high/low/volume), indexed by date."""
    path = prices_dir / f"{yahoo_ticker}.csv"
    if not path.exists():
        raise FileNotFoundError(f"no price file for {yahoo_ticker} at {path}; fetch and write it first")
    frame = pd.read_csv(path, parse_dates=["date"]).set_index("date").sort_index()
    return frame[~frame.index.duplicated(keep="last")]


def load_field(
    yahoo_tickers: list[str], field: str = "close", prices_dir: Path = DEFAULT_PRICES_DIR
) -> pd.DataFrame:
    """A wide frame (dates x tickers) of one field, in local currency. Tickers without a file
    are left out."""
    columns: dict[str, pd.Series] = {}
    for ticker in yahoo_tickers:
        try:
            columns[ticker] = load_bars(ticker, prices_dir)[field]
        except FileNotFoundError:
            continue
    if not columns:
        return pd.DataFrame()
    return pd.DataFrame(columns).sort_index()


# --- quote metadata --------------------------------------------------------------------------
def write_meta(meta: dict[str, QuoteMeta], prices_dir: Path) -> None:
    """Merge ``meta`` into ``_quote_meta.csv`` (existing rows for other tickers are kept)."""
    merged = load_meta(prices_dir)
    merged.update(meta)
    frame = pd.DataFrame(
        [{"yahoo_ticker": t, **asdict(m)} for t, m in sorted(merged.items())],
        columns=["yahoo_ticker", "currency", "instrument_type", "exchange_tz"],
    )
    atomic_write_text(prices_dir / META_FILE, frame.to_csv(index=False))


def load_meta(prices_dir: Path = DEFAULT_PRICES_DIR) -> dict[str, QuoteMeta]:
    path = prices_dir / META_FILE
    if not path.exists():
        return {}
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    expected = {"yahoo_ticker", "currency", "instrument_type", "exchange_tz"}
    if not expected <= set(frame.columns):
        raise ValueError(f"{path} is not a quote-metadata file (columns {list(frame.columns)})")
    return {
        r.yahoo_ticker: QuoteMeta(r.currency, r.instrument_type, r.exchange_tz)
        for r in frame.itertuples()
    }


# --- US-dollar prices ------------------------------------------------------------------------
def load_usd_closes(
    yahoo_tickers: list[str], prices_dir: Path = DEFAULT_PRICES_DIR
) -> pd.DataFrame:
    """Closes converted to USD (dates x tickers). Tickers without a price file are left out.

    Raises ``ValueError`` if a ticker has prices but no recorded quote currency (write it
    with ``write_meta``), or if the FX rate it needs was never downloaded.
    """
    local = load_field(yahoo_tickers, "close", prices_dir)
    if local.empty:
        return local
    meta = load_meta(prices_dir)
    unknown = sorted(t for t in local.columns if t not in meta)
    if unknown:
        raise ValueError(
            f"no quote currency recorded for {unknown}; write it with write_meta"
        )
    out: dict[str, pd.Series] = {}
    rate_cache: dict[str, pd.Series] = {}
    for ticker in local.columns:
        currency = meta[ticker].currency
        pair = fx_ticker(currency)
        rates = None
        if pair is not None:
            if pair not in rate_cache:
                try:
                    rate_cache[pair] = load_bars(pair, prices_dir)["close"]
                except FileNotFoundError as exc:
                    raise ValueError(
                        f"{ticker} is quoted in {currency} but {pair} was not downloaded; "
                        "fetch and write its price file first"
                    ) from exc
            rates = rate_cache[pair]
        out[ticker] = to_usd(local[ticker], currency, rates)
    return pd.DataFrame(out)
