"""Surekli skorlar: kesit bazli Spearman IC, ufuklara gore sonumlenme, dilim farki, bayatlik."""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import rankdata

from .event import Grid


def spearman_ic(score, target) -> float:
    """Esit degerlere ortalama sira verilen Spearman korelasyonu. Sabit dizide NaN."""
    a, b = rankdata(score), rankdata(target)
    if np.ptp(a) == 0 or np.ptp(b) == 0:
        return float("nan")
    return float(np.corrcoef(a, b)[0, 1])


def quantile_spread(score, target, n_groups: int) -> float:
    """En yuksek dilim ortalamasi eksi en dusuk dilim ortalamasi. Esit skorlar ayni dilimde
    kalir; dilimlerden biri bos kalirsa NaN."""
    r = rankdata(score)
    g = np.clip(np.ceil(r / len(r) * n_groups), 1, n_groups)
    top, bot = np.asarray(target)[g == n_groups], np.asarray(target)[g == 1]
    if len(top) == 0 or len(bot) == 0:
        return float("nan")
    return float(top.mean() - bot.mean())


def cross_sections(grid: Grid, loc: pd.DataFrame, horizons: list[int], plan: dict,
                   sign: float = 1.0) -> pd.DataFrame:
    """Her (kesit, ufuk) icin IC ve dilim farki. Kesit = ayni giris barina dusen satirlar.

    Ayni kesitte bir sembolun birden cok skoru varsa en son gelen kullanilir.
    """
    sc = plan["score"]
    ok = loc[loc["reason"] == ""].sort_values("avail")
    ok = ok.drop_duplicates(["row", "ce", "s"], keep="last")
    out = []
    for (row, ce), g in ok.groupby(["row", "ce"], sort=True):
        s = g["s"].to_numpy()
        val = g["value"].to_numpy() * sign
        day = int(g["day"].iloc[0])
        for k in horizons:
            ret = grid.fwd_return(s, np.full(len(s), row), np.full(len(s), ce), k)
            m = np.isfinite(ret)
            if ce + k > grid.C:
                status = "PENDING" if grid.p.daily else "SESSION_END"
            elif m.sum() < sc["min_names"]:
                status = "TOO_FEW_NAMES"
            else:
                status = ""
            ic = spearman_ic(val[m], ret[m]) if not status else np.nan
            qs = quantile_spread(val[m], ret[m], sc["n_groups"]) if not status else np.nan
            if not status and not np.isfinite(ic):
                status = "CONSTANT"
            out.append((row, ce, day, k, int(m.sum()), ic, qs, status))
    return pd.DataFrame(out, columns=["row", "ce", "day", "k", "n", "ic", "spread", "status"])


def staleness(sig: pd.DataFrame) -> dict:
    """Bir onceki gozlemle ayni kalan skorlarin payi. Ayni degerin tekrari guncelleme
    yapilmadigini kanitlamaz; yalnizca bakilmasi gereken yeri gosterir."""
    if sig.empty:
        return {"pairs": 0, "unchanged_share": None, "frozen_cross_sections": 0}
    g = sig.sort_values("ts").groupby("symbol")["value"]
    same = (g.diff() == 0)
    pairs = int(g.cumcount().gt(0).sum())
    by_ts = same.groupby(sig.sort_values("ts")["ts"]).agg(["mean", "size"])
    frozen = int(((by_ts["mean"] == 1.0) & (by_ts["size"] >= 3)).sum())
    return {"pairs": pairs, "unchanged_share": float(same.sum() / pairs) if pairs else None,
            "frozen_cross_sections": frozen}
