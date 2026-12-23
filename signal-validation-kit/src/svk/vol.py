"""Parkinson oynakligi."""

from __future__ import annotations

import numpy as np

K = 4.0 * np.log(2.0)


def parkinson_var(high, low):
    """Bar bazli Parkinson varyansi: ln(yuksek/dusuk)^2 / (4 ln 2). Gecersiz fiyat NaN verir."""
    high, low = np.asarray(high, float), np.asarray(low, float)
    with np.errstate(invalid="ignore", divide="ignore"):
        v = np.log(high / low) ** 2 / K
    return np.where((high > 0) & (low > 0), v, np.nan)


def window_vol(v):
    """Pencere oynakligi: bar varyanslarinin ortalamasinin karekoku."""
    return float(np.sqrt(np.mean(v)))
