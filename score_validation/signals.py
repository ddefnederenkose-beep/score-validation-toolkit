"""Price signals and a cross-sectional percentile-rank score, as a baseline to compare scores against.

Signals (per ticker, as of the last price date)
-----------------------------------------------
- ``mom_12_1``: return from 12 months ago to 1 month ago (skipping the last month, which tends
  to reverse). The classic cross-sectional momentum signal.
- ``ret_3m``, ``ret_1m``: shorter-horizon returns.
- ``vol_3m``: annualized daily volatility over 3 months.
- ``pct_from_high``: distance below the 52-week high (0 = at the high).
- ``adv_usd_3m``: average daily traded value over 3 months, a liquidity filter. It is in USD only
  if ``closes`` are in USD (see ``score_validation.data.store.load_usd_closes``); ``volumes`` are
  share counts, so they need no conversion.

Eligibility
-----------
Tickers without prices, with stale prices, without enough history, or (when volumes are given)
without measurable or sufficient liquidity are kept but marked ``eligible = False`` with the reason
in ``excluded_because``, so it is visible what was dropped and why.

Score
-----
Each signal in ``weights`` is turned into a cross-sectional percentile rank (0..1) among eligible
tickers and combined as a weighted average **over the signals that are actually present**, with
the weights renormalised. ``signals_used`` reports how much of the weight a row's score rests on.
There are no default weights: the caller chooses them, and none here are validated.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

TRADING_DAYS = {"1m": 21, "3m": 63, "12m": 252}


@dataclass(frozen=True, slots=True)
class ScreenConfig:
    min_adv_usd: float = 20_000_000.0  # skip names that trade under $20M/day
    min_history_days: int = TRADING_DAYS["12m"] + 1
    max_stale_days: int = 5  # calendar days a price series may lag the newest one


def price_signals(closes: pd.DataFrame, volumes: pd.DataFrame | None = None) -> pd.DataFrame:
    """Price-based signals per ticker, using data up to the last row of ``closes``."""
    rows: dict[str, dict[str, object]] = {}
    m1, m3, m12 = TRADING_DAYS["1m"], TRADING_DAYS["3m"], TRADING_DAYS["12m"]
    for ticker in closes.columns:
        s = closes[ticker].dropna()
        n = len(s)
        row: dict[str, object] = {"history_days": float(n)}
        row["last_price_date"] = s.index.max().date() if n else None
        row["ret_1m"] = _ret(s, m1)
        row["ret_3m"] = _ret(s, m3)
        row["mom_12_1"] = float(s.iloc[-1 - m1] / s.iloc[-1 - m12] - 1.0) if n > m12 else np.nan
        daily = s.pct_change().dropna().iloc[-m3:]
        row["vol_3m"] = float(daily.std(ddof=1) * np.sqrt(252)) if len(daily) > 2 else np.nan
        high = s.iloc[-m12:].max() if n else np.nan
        row["pct_from_high"] = float(s.iloc[-1] / high - 1.0) if n else np.nan
        if volumes is not None and ticker in volumes.columns:
            # Volume 0 is the price source's (Yahoo's) "not reported", not "no trading"; don't let it drag ADV down.
            vol = volumes[ticker].where(volumes[ticker] > 0)
            dollar = (vol * closes[ticker]).dropna().iloc[-m3:]
            row["adv_usd_3m"] = float(dollar.mean()) if len(dollar) else np.nan
        else:
            row["adv_usd_3m"] = np.nan
        rows[ticker] = row
    return pd.DataFrame.from_dict(rows, orient="index")


def exclusion_reasons(
    frame: pd.DataFrame, liquidity_known: bool, config: ScreenConfig | None = None
) -> list[str]:
    """Why each row is not eligible ("" = eligible). ``frame`` holds ``price_signals`` columns.

    When volumes were supplied (``liquidity_known``), a name whose ADV cannot be measured is NOT
    assumed liquid: the names with the worst data are exactly the ones that would otherwise slip
    through the floor. When no volume data is supplied at all, the liquidity test does not apply.
    """
    config = config or ScreenConfig()
    newest = max((d for d in frame["last_price_date"] if isinstance(d, date)), default=None)
    reasons = []
    for _, row in frame.iterrows():
        why = []
        last = row["last_price_date"]
        if not isinstance(last, date):
            why.append("no prices")
        else:
            if newest is not None and (newest - last).days > config.max_stale_days:
                why.append(f"stale prices (last {last})")
            if not (row["history_days"] >= config.min_history_days):
                why.append("short history")
        if liquidity_known:
            if pd.isna(row["adv_usd_3m"]):
                why.append("no volume data")
            elif row["adv_usd_3m"] < config.min_adv_usd:
                why.append("illiquid")
        reasons.append(", ".join(why))
    return reasons


def percentile_score(frame: pd.DataFrame, weights: Mapping[str, float]) -> pd.DataFrame:
    """Add ``signals_used`` and ``score`` to ``frame`` (which needs an ``eligible`` column).

    Score on the signals actually present, renormalised -- NOT by imputing the median rank to
    missing data, which would hand a name with missing data a free 0.5 on that signal and
    systematically promote the names we know least about.
    """
    frame = frame.copy()
    eligible = frame["eligible"]
    score = pd.Series(0.0, index=frame.index)
    weight_used = pd.Series(0.0, index=frame.index)
    for col, weight in weights.items():
        ranks = frame.loc[eligible, col].rank(pct=True).reindex(frame.index)
        present = ranks.notna()
        score += weight * ranks.fillna(0.0)
        weight_used += weight * present
    frame["signals_used"] = weight_used.where(eligible)
    frame["score"] = (score / weight_used.replace(0.0, pd.NA)).where(eligible)
    return frame


def build_screen(
    closes: pd.DataFrame,
    volumes: pd.DataFrame | None,
    weights: Mapping[str, float],
    config: ScreenConfig | None = None,
    tickers: Iterable[str] | None = None,
) -> pd.DataFrame:
    """The ranked screen, one row per ticker, eligible first and best score first.

    ``tickers`` defaults to the columns of ``closes``; a ticker listed there with no price column
    is kept with ``excluded_because = "no prices"``. ``weights`` keys must be signal columns
    (from :func:`price_signals` or added by the caller); a missing column counts as missing data.
    """
    config = config or ScreenConfig()
    signals = price_signals(closes, volumes)
    names = list(closes.columns) if tickers is None else list(tickers)

    records = []
    for ticker in names:
        rec: dict[str, object] = {"ticker": ticker}
        if ticker in signals.index:
            rec.update(signals.loc[ticker].to_dict())
        records.append(rec)

    frame = pd.DataFrame.from_records(records)
    if frame.empty:
        return frame
    for col in ["history_days", "adv_usd_3m", *weights]:
        if col not in frame.columns:
            frame[col] = np.nan
        frame[col] = pd.to_numeric(frame[col], errors="coerce")

    if "last_price_date" not in frame.columns:
        frame["last_price_date"] = None

    liquidity_known = volumes is not None and not volumes.empty
    frame["excluded_because"] = exclusion_reasons(frame, liquidity_known, config)
    frame["eligible"] = frame["excluded_because"] == ""
    frame = percentile_score(frame, weights)

    return frame.sort_values(["eligible", "score"], ascending=[False, False]).reset_index(drop=True)


def _ret(s: pd.Series, days: int) -> float:
    if len(s) <= days:
        return np.nan
    return float(s.iloc[-1] / s.iloc[-1 - days] - 1.0)
