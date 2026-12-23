"""Cikarim: Holm, Newey-West, gun kumeli bootstrap-t ve binom araligi."""

from __future__ import annotations

import zlib

import numpy as np
from scipy import stats as sps


def rng_for(seed: int, key: str) -> np.random.Generator:
    """Ayni tohum ve anahtar her ortamda ayni akisi verir."""
    return np.random.default_rng([int(seed), zlib.crc32(key.encode())])


def holm(pvals: list[float | None]) -> list[float]:
    """Holm duzeltilmis p degerleri. Hesaplanamayan uye (None) p = 1 sayilir; aile boyutu
    kuculmez."""
    p = np.array([1.0 if x is None or not np.isfinite(x) else float(x) for x in pvals])
    m = len(p)
    order = np.argsort(p, kind="stable")
    adj = np.empty(m)
    run = 0.0
    for rank, i in enumerate(order):
        run = max(run, (m - rank) * p[i])
        adj[i] = min(1.0, run)
    return adj.tolist()


def side_p(t: float, df: int, direction: str) -> float:
    if direction == "positive":
        return float(sps.t.sf(t, df))
    if direction == "negative":
        return float(sps.t.cdf(t, df))
    return float(2 * sps.t.sf(abs(t), df))


def newey_west(x: np.ndarray, lag: int, small_sample: bool = True) -> tuple[float, float]:
    """(ortalama, Newey-West standart hatasi). Bartlett agirliklari.

    ``small_sample`` n/(n-1) duzeltmesini uygular; boylece gecikme 0 iken klasik tek ornek
    t-testiyle ayni sonucu verir. Mevcut skor calismasi da bu duzeltmeyi kullanir.
    """
    x = np.asarray(x, float)
    n = len(x)
    m = x.mean()
    u = x - m
    lrv = u @ u / n
    for j in range(1, min(lag, n - 1) + 1):
        lrv += 2 * (1 - j / (lag + 1)) * (u[j:] @ u[:-j]) / n
    if small_sample and n > 1:
        lrv *= n / (n - 1)
    return float(m), float(np.sqrt(max(lrv, 0.0) / n))


def cluster_boot_t(values, days, *, n_resamples: int, block_days: int, rng, direction: str) -> dict:
    """Olay bazli degerlerin ortalamasi icin gun kumeli bootstrap-t.

    Ayni gunun butun olaylari ayni blokta kalir. Sifir hipotezi icin merkezlenmis dagilim
    kullanilir. Istatistik = toplam / olay sayisi (oran tahmincisi); standart hata gun
    kumelerinden hesaplanir.
    """
    values, days = np.asarray(values, float), np.asarray(days)
    ud, inv = np.unique(days, return_inverse=True)
    D, N = len(ud), len(values)
    out = {"n": int(N), "n_days": int(D), "effect": None, "se": None, "t": None, "p": None,
           "ci": None}
    if N == 0:
        return out
    s = np.bincount(inv, weights=values, minlength=D)
    n = np.bincount(inv, minlength=D).astype(float)
    T = s.sum() / N
    out["effect"] = float(T)
    if D < 3:
        return out
    e = s - T * n
    se = np.sqrt(D / (D - 1) * (e @ e)) / N
    if not se > 0:
        return out
    t = T / se
    L = max(1, int(block_days))
    nb = int(np.ceil(D / L))
    starts = rng.integers(0, D, size=(n_resamples, nb))
    idx = ((starts[:, :, None] + np.arange(L)[None, None, :]) % D).reshape(n_resamples, -1)[:, :D]
    es, ns = e[idx], n[idx]
    Ns = ns.sum(axis=1)
    Ts = es.sum(axis=1) / Ns
    r = es - Ts[:, None] * ns
    ses = np.sqrt(D / (D - 1) * (r * r).sum(axis=1)) / Ns
    ok = ses > 0
    ts = np.where(ok, Ts / np.where(ok, ses, 1.0), 0.0)
    B = n_resamples
    if direction == "positive":
        p = (1 + (ts >= t).sum()) / (B + 1)
    elif direction == "negative":
        p = (1 + (ts <= t).sum()) / (B + 1)
    else:
        p = (1 + (np.abs(ts) >= abs(t)).sum()) / (B + 1)
    lo, hi = np.quantile(ts, [0.025, 0.975])
    out.update(se=float(se), t=float(t), p=float(p), ci=[float(T - hi * se), float(T - lo * se)])
    return out


def cluster_attr_test(values, days, ctl_days=None, ctl_values=None, *, n_resamples: int, rng,
                      direction: str) -> dict:
    """Olay etkilerinin ortalamasi icin kontrol katkili gun kumesi testi (varsayilan yontem).

    Etki = olay degeri - kontrol pencerelerinin ortalamasi. Yakin gunlerdeki olaylar ayni
    kontrol pencerelerini paylasir; yalniz olay gunune gore kumelemek bu ortak gurultuyu gormez
    ve standart hatayi kucuk tahmin eder. Burada her kontrol penceresinin sapmasi
    (``ctl_values``, olay basina toplami sifir) pencerenin kendi gunune (``ctl_days``) yazilir;
    gun toplamlari olay degerleri ile kontrol katkilarini birlikte tasir. Tahmin degismez,
    yalniz standart hata duzelir.

    p degeri iki hesabin buyugudur: (1) olay gunu sayisi - 1 serbestlik dereceli t dagilimi,
    (2) sifir hipotezi dayatilmis, gun bazinda isaret cevirmeli (Rademacher) wild kume
    bootstrap-t (Cameron, Gelbach ve Miller 2008). Guven araligi t dagilimindan gelir.
    """
    from scipy import stats as sps
    values, days = np.asarray(values, float), np.asarray(days)
    N = len(values)
    De = int(len(np.unique(days)))
    out = {"n": int(N), "n_days": De, "effect": None, "se": None, "t": None, "p": None, "ci": None}
    if N == 0:
        return out
    if ctl_days is None or len(ctl_days) == 0:
        keys, w = days, values
    else:
        keys = np.concatenate([days, np.asarray(ctl_days)])
        w = np.concatenate([values, np.asarray(ctl_values, float)])
    ud, inv = np.unique(keys, return_inverse=True)
    D = len(ud)
    s = np.bincount(inv, weights=w, minlength=D)
    n = np.bincount(inv[:N], minlength=D).astype(float)
    T = s.sum() / N
    out["effect"] = float(T)
    if De < 3:
        return out
    e = s - T * n
    se = np.sqrt(D / (D - 1) * (e @ e)) / N
    if not se > 0:
        return out
    t = T / se
    df = De - 1
    sign = rng.choice(np.array([-1.0, 1.0]), size=(n_resamples, D))
    ss = sign * s[None, :]
    Ts = ss.sum(axis=1) / N
    r = ss - Ts[:, None] * n[None, :]
    ses = np.sqrt(D / (D - 1) * (r * r).sum(axis=1)) / N
    ok = ses > 0
    ts = np.where(ok, Ts / np.where(ok, ses, 1.0), 0.0)
    B = n_resamples
    if direction == "positive":
        p_t, p_w = sps.t.sf(t, df), (1 + (ts >= t).sum()) / (B + 1)
    elif direction == "negative":
        p_t, p_w = sps.t.cdf(t, df), (1 + (ts <= t).sum()) / (B + 1)
    else:
        p_t, p_w = 2 * sps.t.sf(abs(t), df), (1 + (np.abs(ts) >= abs(t)).sum()) / (B + 1)
    q = float(sps.t.ppf(0.975, df))
    out.update(se=float(se), t=float(t), p=float(max(p_t, p_w)), ci=[float(T - q * se), float(T + q * se)],
               p_t=float(p_t), p_wild=float(p_w), n_cluster_days=int(D))
    return out


def event_test(eff, ok, inf: dict, rng, direction: str) -> dict:
    """Plandaki ``inference.event_method`` ile olay etkilerini sinar.

    ``eff``: ``event.event_effects`` ciktisi, ``ok``: analize giren olaylarin maskesi.
    """
    v, d = eff.loc[ok, "effect"], eff.loc[ok, "day"]
    if inf["event_method"] == "bootstrap_t":
        return cluster_boot_t(v, d, n_resamples=inf["n_resamples"], block_days=inf["block_days"],
                              rng=rng, direction=direction)
    return cluster_attr_test(v, d, eff.attrs.get("control_day"), eff.attrs.get("control_value"),
                             n_resamples=inf["n_resamples"], rng=rng, direction=direction)


def cluster_boot_diff(v1, d1, v2, d2, *, n_resamples: int, block_days: int, rng,
                      direction: str) -> dict:
    """Iki olay kumesinin ortalama etki farki (1 - 2) icin gun kumeli bootstrap-t.

    Her iki kume ayni gunleri paylasir; gun birlikte yeniden orneklenir, boylece ayni gunun
    ortak sokiari ve iki kumede birden bulunan olaylar farktan duser.
    """
    v1, v2 = np.asarray(v1, float), np.asarray(v2, float)
    ud, inv = np.unique(np.concatenate([np.asarray(d1), np.asarray(d2)]), return_inverse=True)
    i1, i2 = inv[:len(v1)], inv[len(v1):]
    D, N1, N2 = len(ud), len(v1), len(v2)
    out = {"n": int(N1), "n_days": int(len(np.unique(i1))), "effect": None, "se": None, "t": None,
           "p": None, "ci": None}
    if N1 == 0 or N2 == 0:
        return out
    s1, n1 = np.bincount(i1, weights=v1, minlength=D), np.bincount(i1, minlength=D).astype(float)
    s2, n2 = np.bincount(i2, weights=v2, minlength=D), np.bincount(i2, minlength=D).astype(float)

    def stat(s1, n1, s2, n2):
        N1, N2 = n1.sum(axis=-1, keepdims=True), n2.sum(axis=-1, keepdims=True)
        ok = (N1[..., 0] > 0) & (N2[..., 0] > 0)
        N1, N2 = np.where(N1 > 0, N1, 1.0), np.where(N2 > 0, N2, 1.0)
        T1, T2 = s1.sum(axis=-1, keepdims=True) / N1, s2.sum(axis=-1, keepdims=True) / N2
        e = (s1 - T1 * n1) / N1 - (s2 - T2 * n2) / N2
        se = np.sqrt(D / (D - 1) * (e * e).sum(axis=-1))
        return (T1 - T2)[..., 0], se, ok

    T, se, _ = stat(s1, n1, s2, n2)
    out["effect"] = float(T)
    if D < 3:
        return out
    if not se > 0:
        if T == 0:          # iki kume ayni: fark tam sifir, ret yok
            out.update(se=0.0, t=0.0, p=1.0, ci=[0.0, 0.0])
        return out
    t = T / se
    L = max(1, int(block_days))
    nb = int(np.ceil(D / L))
    starts = rng.integers(0, D, size=(n_resamples, nb))
    idx = ((starts[:, :, None] + np.arange(L)[None, None, :]) % D).reshape(n_resamples, -1)[:, :D]
    Ts, ses, ok = stat(s1[idx], n1[idx], s2[idx], n2[idx])
    ok &= ses > 0
    ts = np.where(ok, (Ts - T) / np.where(ok, ses, 1.0), 0.0)
    B = n_resamples
    if direction == "positive":
        p = (1 + (ts >= t).sum()) / (B + 1)
    elif direction == "negative":
        p = (1 + (ts <= t).sum()) / (B + 1)
    else:
        p = (1 + (np.abs(ts) >= abs(t)).sum()) / (B + 1)
    lo, hi = np.quantile(ts, [0.025, 0.975])
    out.update(se=float(se), t=float(t), p=float(p), ci=[float(T - hi * se), float(T - lo * se)])
    return out


def binom_ci(k: int, n: int, level: float = 0.95) -> tuple[float, float]:
    """Clopper-Pearson araligi."""
    ci = sps.binomtest(k, n).proportion_ci(confidence_level=level, method="exact")
    return float(ci.low), float(ci.high)
