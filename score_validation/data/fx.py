"""Convert local-currency prices to US dollars.

Comparing listings needs one currency, so returns, liquidity and position sizes are put in USD.
Yahoo quotes each listing in its own currency, sometimes in minor units:

| Yahoo code | Meaning | Converted as |
|---|---|---|
| ``GBp`` / ``GBX`` | pence | GBP / 100 |
| ``ZAc`` / ``ZAX`` | South African cents | ZAR / 100 |
| ``ILA`` | Israeli agorot | ILS / 100 |
| ``KWF`` | Kuwaiti fils | KWD / **1000** |

FX rates come from Yahoo's ``<CCY>USD=X`` series (USD per one unit of the currency), daily.
A stock's close on a given date is converted with the latest rate on or before that date, and a
rate older than ``MAX_FX_GAP_DAYS`` is treated as missing rather than silently reused.
"""

from __future__ import annotations

import pandas as pd

MINOR_UNITS: dict[str, tuple[str, float]] = {
    # Kuwait quotes in fils: 1,000 to the dinar, not 100. Yahoo reports the currency as "KWF",
    # and asking it for a "KWFUSD=X" rate 404s — the pair only exists as KWD.
    "KWF": ("KWD", 1000.0),
    "GBp": ("GBP", 100.0),
    "GBX": ("GBP", 100.0),
    "ZAc": ("ZAR", 100.0),
    "ZAX": ("ZAR", 100.0),
    "ILA": ("ILS", 100.0),
}
MAX_FX_GAP_DAYS = 5


def major_currency(quote_currency: str) -> tuple[str, float]:
    """(ISO currency, divisor) for a Yahoo quote currency. ``GBp`` -> (``GBP``, 100)."""
    if quote_currency in MINOR_UNITS:
        return MINOR_UNITS[quote_currency]
    return quote_currency.upper(), 1.0


def fx_ticker(quote_currency: str) -> str | None:
    """The Yahoo ticker of the USD rate needed for a quote currency, or None for USD."""
    iso, _ = major_currency(quote_currency)
    return None if iso == "USD" else f"{iso}USD=X"


def to_usd(local: pd.Series, quote_currency: str, usd_per_unit: pd.Series | None) -> pd.Series:
    """``local`` prices converted to USD. ``usd_per_unit`` is the ``<ISO>USD=X`` close series.

    Dates with no rate within ``MAX_FX_GAP_DAYS`` come back as NaN, never as an unconverted price.
    """
    iso, divisor = major_currency(quote_currency)
    if iso == "USD":
        return local / divisor
    if usd_per_unit is None or usd_per_unit.dropna().empty:
        raise ValueError(f"no {iso}USD rate available to convert {quote_currency} prices")
    rates = usd_per_unit.dropna().sort_index()
    rates = rates[rates > 0]
    aligned = pd.merge_asof(
        pd.DataFrame({"date": local.index, "local": local.to_numpy()}).sort_values("date"),
        pd.DataFrame({"date": rates.index, "rate": rates.to_numpy(), "rate_date": rates.index}),
        on="date",
        direction="backward",
    )
    too_old = (aligned["date"] - aligned["rate_date"]).dt.days > MAX_FX_GAP_DAYS
    aligned.loc[too_old, "rate"] = float("nan")
    out = aligned["local"] / divisor * aligned["rate"]
    return pd.Series(out.to_numpy(), index=local.index, name=local.name)
