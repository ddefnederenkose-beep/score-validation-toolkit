"""Evaluate logged scores against outcomes that have since happened.

Rules that keep the result honest:

* only records logged at most ``max_lag_days`` after their as-of date count, so a back-filled dump
  cannot pass as walk-forward;
* the entry price is the first close strictly after the day the record was logged
  (``entry="next_close"``); ``"same_close"`` is only valid if every record was logged before the
  market closed;
* a record counts only when the whole horizon has already traded.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from score_validation.ic import boot, rank_ic_by_period


def _frame(records: list[dict], tz: str) -> pd.DataFrame:
    rows = [r for r in records if "event_key" in r]
    if not rows:
        return pd.DataFrame(columns=["logged_at", "asof", "ticker", "score", "value", "observed_at"])
    df = pd.DataFrame(rows)
    df["logged_at"] = pd.to_datetime(df["logged_at"], utc=True)
    df["logged_day"] = df["logged_at"].dt.tz_convert(tz).dt.tz_localize(None).dt.normalize()
    df["asof"] = pd.to_datetime(df["asof"])
    return df


def coverage(records: list[dict], tz: str = "UTC") -> pd.DataFrame:
    """Per score: observations, tickers, first/last as-of date, and the business days in between
    on which nothing was logged."""
    df = _frame(records, tz)
    out = []
    for score, g in df.groupby("score"):
        days = pd.DatetimeIndex(g["asof"].unique()).sort_values()
        span = pd.bdate_range(days[0], days[-1])
        out.append({
            "score": score, "n_obs": len(g), "n_tickers": g["ticker"].nunique(),
            "first": days[0].date(), "last": days[-1].date(),
            "days_logged": len(days), "days_missing": len(span.difference(days)),
        })
    return pd.DataFrame(out)


def matured_panel(
    records: list[dict],
    closes: pd.DataFrame,
    horizon: int,
    *,
    entry: str = "next_close",
    max_lag_days: int = 1,
    daily: str = "last",
    tz: str = "UTC",
    ticker_to_price: dict[str, str] | None = None,
) -> tuple[pd.DataFrame, dict[str, int]]:
    """Scores joined to the forward return and forward volatility over ``horizon`` trading days.

    ``closes`` is dates x price-tickers; ``ticker_to_price`` maps a logged ticker to its column
    (identity by default). Returns ``(panel, info)``; ``info`` counts what was left out and why.
    """
    if entry not in {"next_close", "same_close"}:
        raise ValueError("entry must be 'next_close' or 'same_close'")
    if daily not in {"first", "last"}:
        raise ValueError("daily must be 'first' or 'last'")
    if horizon < 1:
        raise ValueError("horizon must be >= 1")
    df = _frame(records, tz)
    info = {"records": len(df), "backfilled": 0, "no_prices": 0, "immature": 0}
    if df.empty:
        return pd.DataFrame(), info
    lag = (df["logged_day"] - df["asof"]).dt.days
    info["backfilled"] = int(((lag > max_lag_days) | (lag < 0)).sum())
    df = df[(lag >= 0) & (lag <= max_lag_days)].sort_values("logged_at")
    keep = df.groupby(["asof", "ticker", "score"]).tail(1) if daily == "last" else \
        df.groupby(["asof", "ticker", "score"]).head(1)
    df = keep.copy()

    side = "right" if entry == "next_close" else "left"
    parts = []
    for ticker, g in df.groupby("ticker"):
        col = (ticker_to_price or {}).get(ticker, ticker)
        if col not in closes.columns:
            info["no_prices"] += len(g)
            continue
        px = closes[col].dropna().sort_index()
        if px.empty:
            info["no_prices"] += len(g)
            continue
        daily_ret = px.pct_change()
        fwd_ret = px.shift(-horizon) / px - 1
        fwd_vol = daily_ret.rolling(horizon).std().shift(-horizon) if horizon >= 3 else None
        pos = px.index.searchsorted(g["logged_day"].to_numpy(), side=side)
        ok = pos < len(px)
        g = g[ok].copy()
        pos = pos[ok]
        g["entry_date"] = px.index[pos]
        g["fwd_ret"] = fwd_ret.to_numpy()[pos]
        g["fwd_vol"] = fwd_vol.to_numpy()[pos] if fwd_vol is not None else np.nan
        parts.append(g)
    if not parts:
        return pd.DataFrame(), info
    panel = pd.concat(parts)
    matured = panel["fwd_ret"].notna()
    info["immature"] = int((~matured).sum())
    panel = panel[matured].rename(columns={"asof": "date"})
    panel["horizon"] = horizon
    cols = ["date", "ticker", "score", "value", "entry_date", "fwd_ret", "fwd_vol", "horizon"]
    return panel[cols].reset_index(drop=True), info


def ic_report(
    panel: pd.DataFrame, outcomes: tuple[str, ...] = ("fwd_ret", "fwd_vol"), min_names: int = 5
) -> pd.DataFrame:
    """Rank IC per score and outcome: mean over dates, with a bootstrap interval.

    Neighbouring dates share most of their horizon, so the interval is bootstrapped on every
    ``horizon``-th date only (``n_eff`` of them) and left empty when fewer than 5 remain.
    Expected sign: for ``fwd_ret`` a useful score has IC > 0; for ``fwd_vol`` the sign depends on
    whether the score means "safe" (IC < 0) or "risky" (IC > 0).
    """
    rows = []
    if panel.empty:
        return pd.DataFrame(rows)
    for (score, horizon), g in panel.groupby(["score", "horizon"]):
        for outcome in outcomes:
            d = g.dropna(subset=["value", outcome])
            d = d.groupby("date").filter(lambda x: len(x) >= min_names)
            if d.empty:
                continue
            ic = rank_ic_by_period(d, "value", outcome, "date").dropna().sort_index()
            if ic.empty:
                continue
            thin = ic.iloc[:: int(horizon)]
            low, high = boot(thin.to_numpy()) if len(thin) >= 5 else (math.nan, math.nan)
            rows.append({
                "score": score, "outcome": outcome, "horizon": int(horizon),
                "n_dates": len(ic), "n_eff": len(thin), "n_obs": len(d),
                "mean_ic": ic.mean(), "ci_low": low, "ci_high": high,
            })
    return pd.DataFrame(rows)
