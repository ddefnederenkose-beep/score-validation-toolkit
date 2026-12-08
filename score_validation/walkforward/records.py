"""Turn exported score tables (CSV or JSON) into normalised rows.

Two layouts are accepted, with the same column names in CSV and JSON:

* wide: ``date, ticker, <score_a>, <score_b>, ...`` (one row per ticker and date);
* long: ``date, ticker, score, value`` (one row per score).

``date`` may carry a time (``2026-12-01 10:30``); the time is kept as ``observed_at`` so that
several snapshots in one day stay distinct. Empty cells, ``NaN`` and dash placeholders (``-``,
``—``, ``---``) are *missing*, never 0: they are simply not logged. Text cells (``BULLISH``) are not numbers and are reported as skipped.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

from score_validation.data.csvio import parse_number

# Placeholders a table shows for "no value": a dash of any width (hyphen, en dash, em dash,
# minus sign), repeated or not, counts as missing.
_MISSING = {"", "nan", "na", "n/a", "none", "null"}
_DASHES = set("-\u2010\u2011\u2012\u2013\u2014\u2015\u2212")
_RESERVED = {"date", "ticker", "score", "value", "observed_at", "timestamp", "time", "source"}


@dataclass(frozen=True, slots=True)
class ScoreRow:
    asof: date
    ticker: str
    score: str
    value: float
    observed_at: str = ""
    source: str = ""

    @property
    def event_key(self) -> str:
        return f"{self.score}|{self.ticker}|{self.observed_at or self.asof.isoformat()}"


def _number(raw: object, delimiter: str) -> float | None:
    """A finite float, or None for a missing cell. Raises ValueError for text, TypeError for booleans."""
    if isinstance(raw, bool):
        raise TypeError("boolean is not a score")
    if isinstance(raw, int | float):
        value = float(raw)
    else:
        text = str(raw).strip()
        if text.lower() in _MISSING or set(text) <= _DASHES:
            return None
        value = parse_number(text, delimiter)
    return value if math.isfinite(value) else None


def rows_from_dicts(
    records: list[dict], *, delimiter: str = ",", source: str = ""
) -> tuple[list[ScoreRow], list[str]]:
    """Normalise dict records. Returns ``(rows, skipped)``; ``skipped`` describes every cell
    that held text instead of a number, and every record without a usable date or ticker."""
    rows: list[ScoreRow] = []
    skipped: list[str] = []
    for n, raw in enumerate(records, start=1):
        rec = {str(k).strip().lower(): v for k, v in raw.items() if k is not None}
        stamp = str(rec.get("date", "")).strip()
        ticker = str(rec.get("ticker", "")).strip().upper()
        try:
            asof = date.fromisoformat(stamp[:10])
        except ValueError:
            skipped.append(f"record {n}: unusable date {stamp!r}")
            continue
        if not ticker:
            skipped.append(f"record {n}: no ticker")
            continue
        observed = ""
        if len(stamp) > 10:
            observed = stamp
        else:
            observed = str(rec.get("observed_at") or rec.get("timestamp") or rec.get("time") or "")
        if "score" in rec and "value" in rec:
            cells = {str(rec["score"]).strip(): rec["value"]}
        else:
            cells = {k: v for k, v in rec.items() if k not in _RESERVED}
        for name, cell in cells.items():
            try:
                value = _number(cell, delimiter)
            except (ValueError, TypeError):
                skipped.append(f"{ticker} {name}={cell!r}: not a number")
                continue
            if value is not None:
                rows.append(ScoreRow(asof, ticker, name, value, observed, source))
    return rows, skipped
