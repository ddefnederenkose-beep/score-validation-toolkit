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
    S = len(grid.p.symbols)
    mats = {k: ([], [], [], [], []) for k in horizons}       # a_ic, b_ic, a_sp, b_sp, day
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
            if not status:
                # permutasyon icin: kesit istatistigi = sum(a * b); a skor tarafi, b hedef tarafi
                n = int(m.sum())
                ra, rb = rankdata(val[m]), rankdata(ret[m])
                a_ic, b_ic, a_sp, b_sp = (np.zeros(S) for _ in range(4))
                a_ic[s[m]] = (ra - ra.mean()) / ra.std() / n
                b_ic[s[m]] = (rb - rb.mean()) / rb.std()
                grp = np.clip(np.ceil(ra / n * sc["n_groups"]), 1, sc["n_groups"])
                top, bot = grp == sc["n_groups"], grp == 1
                if top.any() and bot.any():
                    a_sp[s[m]] = top / top.sum() - bot / bot.sum()
                b_sp[s[m]] = ret[m]
                for lst, v in zip(mats[k], (a_ic, b_ic, a_sp, b_sp, day)):
                    lst.append(v)
    df = pd.DataFrame(out, columns=["row", "ce", "day", "k", "n", "ic", "spread", "status"])
    df.attrs["mats"] = mats
    return df


def _nw_t(x: np.ndarray, lag: int, small_sample: bool) -> np.ndarray:
    """Sutun bazinda Newey-West t degeri; x (gun, tekrar) bicimindedir."""
    n = x.shape[0]
    m = x.mean(axis=0)
    u = x - m
    lrv = (u * u).sum(axis=0) / n
    for j in range(1, min(lag, n - 1) + 1):
        lrv += 2 * (1 - j / (lag + 1)) * (u[j:] * u[:-j]).sum(axis=0) / n
    if small_sample and n > 1:
        lrv *= n / (n - 1)
    se = np.sqrt(np.maximum(lrv, 0.0) / n)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(se > 0, m / se, 0.0)


def symbol_permutation_p(mats, target: str, lag: int, small_sample: bool, n_resamples: int,
                         rng, direction: str) -> float | None:
    """Skor serilerini hisseler arasinda karistirarak elde edilen p degeri.

    Her tekrarda butun tarihlerde ayni karistirma kullanilir: bir hissenin skor gecmisi butun
    olarak baska bir hisseye verilir. Boylece skorun zaman icindeki kaliciligi ve getirilerin
    ortusen ufuklardaki bagimliligi korunur; yalnizca skor ile hisse arasindaki bag kopar.
    Istatistik, gunluk ortalamanin Newey-West t degeridir.
    """
    a_ic, b_ic, a_sp, b_sp, day = mats
    if len(day) < 3:
        return None
    A = np.array(a_ic if target == "ic" else a_sp)
    Bm = np.array(b_ic if target == "ic" else b_sp)
    ud, inv = np.unique(np.array(day), return_inverse=True)
    W = np.zeros((len(ud), len(day)))
    W[inv, np.arange(len(day))] = 1.0
    W /= W.sum(axis=1, keepdims=True)
    # yalnizca skoru olan hisseler karistirilir (referans endeks gibi skorsuz semboller disarida)
    used = (np.array(a_ic) != 0).any(axis=0)
    A, Bm = A[:, used], Bm[:, used]
    S = A.shape[1]
    t_obs = _nw_t((W @ (A * Bm).sum(axis=1))[:, None], lag, small_sample)[0]
    ts = []
    for start in range(0, n_resamples, 100):
        nb = min(100, n_resamples - start)
        perms = np.array([rng.permutation(S) for _ in range(nb)])          # (nb, S)
        x = np.einsum("cbs,cs->cb", A[:, perms], Bm)                         # (kesit, nb)
        ts.append(_nw_t(W @ x, lag, small_sample))
    ts = np.concatenate(ts)
    if direction == "positive":
        k = (ts >= t_obs).sum()
    elif direction == "negative":
        k = (ts <= t_obs).sum()
    else:
        k = (np.abs(ts) >= abs(t_obs)).sum()
    return float((1 + k) / (n_resamples + 1))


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
