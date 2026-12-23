import numpy as np, scipy.stats as sps, zlib
from svk.stats import cluster_boot_t, holm

def day_sums(v, d):
    ud, inv = np.unique(d, return_inverse=True)
    D = len(ud); s = np.bincount(inv, weights=v, minlength=D); n = np.bincount(inv, minlength=D).astype(float)
    # gunler arasi bosluk bilgisi icin sirali gun indeksleri (ud sirali)
    return ud, s, n

def p_boot(v, d, rng, B=999, block=1):
    return cluster_boot_t(v, d, n_resamples=B, block_days=block, rng=rng, direction="positive")["p"]

def t_stat(s, n):
    D, N = len(s), n.sum(); T = s.sum() / N; e = s - T * n
    se = np.sqrt(D / (D - 1) * (e @ e)) / N
    return T, se, e

def p_t(v, d, rng=None, df="D"):
    _, s, n = day_sums(v, d); D = len(s)
    if D < 3: return None
    T, se, e = t_stat(s, n)
    if not se > 0: return None
    dof = D - 1 if df == "D" else max((n.sum() ** 2 / (n @ n)) - 1, 1)
    return float(sps.t.sf(T / se, dof))

def p_hac(v, d, rng=None, lag=5):
    ud, s, n = day_sums(v, d); D = len(s)
    if D < 3: return None
    T, se0, e = t_stat(s, n)
    g = e @ e
    for j in range(1, min(lag, D - 1) + 1):
        g += 2 * (1 - j / (lag + 1)) * (e[j:] @ e[:-j])
    if g <= 0: return None
    se = np.sqrt(D / (D - 1) * g) / n.sum()
    return float(sps.t.sf(T / se, D - 1))

def p_wild(v, d, rng, B=999):
    _, s, n = day_sums(v, d); D = len(s)
    if D < 3: return None
    T, se, e = t_stat(s, n)
    if not se > 0: return None
    t = T / se
    w = rng.choice([-1.0, 1.0], size=(B, D))
    ss = w * s[None]                      # H0 dayatilmis: skorlar s_d
    Ts = ss.sum(axis=1) / n.sum()
    r = ss - Ts[:, None] * n[None]
    ses = np.sqrt(D / (D - 1) * (r * r).sum(axis=1)) / n.sum()
    ts = np.where(ses > 0, Ts / np.where(ses > 0, ses, 1), 0)
    return float((1 + (ts >= t).sum()) / (B + 1))

def p_flip(v, d, rng, B=999):
    """Gun toplamlarinda isaret cevirme (studentize edilmemis ortalama)."""
    _, s, n = day_sums(v, d); D = len(s)
    if D < 3: return None
    w = rng.choice([-1.0, 1.0], size=(B, D))
    return float((1 + ((w * s[None]).sum(axis=1) >= s.sum()).sum()) / (B + 1))

def mx(*fs):
    def f(v, d, rng):
        ps = [g(v, d, rng) for g in fs]
        return None if any(p is None for p in ps) else max(ps)
    return f

CANDS = {
 "boot(mevcut)": lambda v, d, r: p_boot(v, d, r),
 "boot_blok3":   lambda v, d, r: p_boot(v, d, r, block=3),
 "boot_blok5":   lambda v, d, r: p_boot(v, d, r, block=5),
 "t_D-1":        lambda v, d, r: p_t(v, d),
 "t_Deff":       lambda v, d, r: p_t(v, d, df="eff"),
 "hac5":         lambda v, d, r: p_hac(v, d, lag=5),
 "hac10":        lambda v, d, r: p_hac(v, d, lag=10),
 "wild":         p_wild,
 "flip":         p_flip,
 "max(boot,t)":  mx(lambda v, d, r: p_boot(v, d, r), lambda v, d, r: p_t(v, d)),
 "max(boot,hac5)": mx(lambda v, d, r: p_boot(v, d, r), lambda v, d, r: p_hac(v, d, lag=5)),
 "max(wild,hac5)": mx(p_wild, lambda v, d, r: p_hac(v, d, lag=5)),
}

def decide(rep, f, seed, alpha=0.05, min_days=20, min_events=30):
    """Uc ufuklu aile: Holm, asgari ornek kapisi; (aile reddi, ana ufuk reddi, tekil p'ler)"""
    ps, tested = [], []
    global CUR_S
    for j, item in enumerate(rep):
        v, d = item[0], item[1]
        CUR_S = item[2] if len(item) > 2 else None
        ok = len(np.unique(d)) >= min_days and len(v) >= min_events
        p = f(v, d, np.random.default_rng([seed, j])) if len(v) else None
        ps.append(p); tested.append(ok and p is not None)
    adj = holm(ps)
    rej = [t and a <= alpha for t, a in zip(tested, adj)]
    return any(rej), rej[1], ps, tested


def jack(s, n):
    """Gun silmeli jackknife (CR3) standart hatasi: T = toplam/olay oran tahmincisi."""
    D, S, N = len(s), s.sum(), n.sum()
    Tj = (S - s) / (N - n)
    return np.sqrt((D - 1) / D * ((Tj - Tj.mean()) ** 2).sum())

def p_jack(v, d, rng=None):
    _, s, n = day_sums(v, d); D = len(s)
    if D < 3: return None
    se = jack(s, n)
    if not se > 0: return None
    return float(sps.t.sf(s.sum() / n.sum() / se, D - 1))

def p_boot_jack(v, d, rng, B=999):
    """bootstrap-t, hem orneklemde hem yeniden orneklemede jackknife standart hatasi."""
    _, s, n = day_sums(v, d); D = len(s)
    if D < 3: return None
    T = s.sum() / n.sum(); se = jack(s, n)
    if not se > 0: return None
    e = s - T * n
    idx = rng.integers(0, D, size=(B, D))
    es, ns = e[idx], n[idx]
    Sb, Nb = es.sum(axis=1, keepdims=True), ns.sum(axis=1, keepdims=True)
    Tj = (Sb - es) / np.maximum(Nb - ns, 1)
    ses = np.sqrt((D - 1) / D * ((Tj - Tj.mean(axis=1, keepdims=True)) ** 2).sum(axis=1))
    Ts = (Sb / Nb)[:, 0]
    ts = np.where(ses > 0, Ts / np.where(ses > 0, ses, 1), 0)
    return float((1 + (ts >= T / se).sum()) / (B + 1))

CANDS["jack_t"] = lambda v, d, r: p_jack(v, d)
CANDS["boot_jack"] = p_boot_jack
CANDS["max(boot,jack_t)"] = mx(lambda v, d, r: p_boot(v, d, r), lambda v, d, r: p_jack(v, d))
CANDS["max(wild,jack_t)"] = mx(p_wild, lambda v, d, r: p_jack(v, d))

CUR_S = None

def p_twoway(v, d, rng=None):
    """Iki yonlu kumeleme (gun ve hisse): V = V_gun + V_hisse - V_hucre; df = min(G)-1."""
    sy = CUR_S
    N = len(v); T = v.mean(); e = v - T
    def V(keys):
        _, inv = np.unique(keys, return_inverse=True, axis=0)
        g = np.bincount(inv, weights=e); G = len(g)
        return (G / (G - 1)) * (g @ g) / N ** 2 if G > 1 else np.inf, G
    vd, D = V(d); vs, S = V(sy); vc, _ = V(np.stack([np.asarray(d).astype("int64") if np.asarray(d).dtype.kind in "iu" else np.unique(d, return_inverse=True)[1], sy], axis=1))
    var = vd + vs - vc
    if not np.isfinite(var) or var <= 0: var = max(vd, vs)
    return float(sps.t.sf(T / np.sqrt(var), min(D, S) - 1))
CANDS["twoway"] = lambda v, d, r: p_twoway(v, d)
CANDS["max(boot,twoway)"] = mx(lambda v, d, r: p_boot(v, d, r), lambda v, d, r: p_twoway(v, d))


# ---- kontrol katkilarini kendi gunune yazan adaylar -------------------------------------------
CUR = None
_decide0 = decide
def decide(rep, f, seed, **kw):
    global CUR
    ps, tested = [], []
    alpha, min_days, min_events = kw.get("alpha", 0.05), 20, 30
    global CUR_S
    for j, item in enumerate(rep):
        v, d = item[0], item[1]; CUR = item; CUR_S = item[2] if len(item) > 2 else None
        ok = len(np.unique(d)) >= min_days and len(v) >= min_events
        p = f(v, d, np.random.default_rng([seed, j])) if len(v) else None
        ps.append(p); tested.append(ok and p is not None)
    adj = holm(ps)
    rej = [t and a <= alpha for t, a in zip(tested, adj)]
    return any(rej), rej[1], ps, tested

def attr_sums():
    v, d, _, cd, cv = CUR
    keys = np.concatenate([d, cd]); ud, inv = np.unique(keys, return_inverse=True)
    D = len(ud)
    s = np.bincount(inv, weights=np.concatenate([v, cv]), minlength=D)
    n = np.bincount(inv[:len(v)], minlength=D).astype(float)
    return s, n, len(np.unique(d))

def p_attr_t(v, d, rng=None, df="event"):
    s, n, De = attr_sums(); D = len(s)
    T, se, e = t_stat(s, n)
    if not se > 0: return None
    return float(sps.t.sf(T / se, (De if df == "event" else D) - 1))

def p_attr_wild(v, d, rng, B=999):
    s, n, De = attr_sums(); D = len(s)
    T, se, e = t_stat(s, n)
    if not se > 0: return None
    w = rng.choice([-1.0, 1.0], size=(B, D)); ss = w * s[None]
    Ts = ss.sum(axis=1) / n.sum(); r = ss - Ts[:, None] * n[None]
    ses = np.sqrt(D / (D - 1) * (r * r).sum(axis=1)) / n.sum()
    ts = np.where(ses > 0, Ts / np.where(ses > 0, ses, 1), 0)
    return float((1 + (ts >= T / se).sum()) / (B + 1))

def p_attr_boot(v, d, rng, B=999):
    s, n, De = attr_sums(); D = len(s)
    T, se, e = t_stat(s, n)
    if not se > 0: return None
    idx = rng.integers(0, D, size=(B, D)); es, ns = e[idx], n[idx]
    Ns = ns.sum(axis=1); okN = Ns > 0
    Ts = es.sum(axis=1) / np.where(okN, Ns, 1); r = es - Ts[:, None] * ns
    ses = np.sqrt(D / (D - 1) * (r * r).sum(axis=1)) / np.where(okN, Ns, 1)
    ok = okN & (ses > 0)
    ts = np.where(ok, Ts / np.where(ok, ses, 1), 0)
    return float((1 + (ts >= T / se).sum()) / (B + 1))

CANDS["attr_t"] = lambda v, d, r: p_attr_t(v, d)
CANDS["attr_wild"] = p_attr_wild
CANDS["attr_boot"] = p_attr_boot
CANDS["max(attr_t,attr_wild)"] = mx(lambda v, d, r: p_attr_t(v, d), p_attr_wild)
CANDS["max(attr_t,attr_boot)"] = mx(lambda v, d, r: p_attr_t(v, d), p_attr_boot)

from svk.stats import cluster_attr_test
def p_kit(v, d, rng):
    _, _, _, cd, cv = CUR
    return cluster_attr_test(v, d, cd, cv, n_resamples=999, rng=rng, direction="positive")["p"]
CANDS["kit(yeni)"] = p_kit
