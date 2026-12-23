"""Olcum duzenegi: her senaryo ve tekrar icin olay etkilerini (deger, gun) uretir ve saklar.
Cikarim adaylari sonra ayni veriler uzerinde karsilastirilir."""
import sys, pickle, copy, time
import numpy as np, pandas as pd
from svk.cli import DEMO_PLANS
from svk.contracts import validate_plan
from svk.synth import make_world
from svk.event import Grid, drop_overlaps, event_effects
from svk.io import locate, panel_from_arrays

PLAN = copy.deepcopy(DEMO_PLANS["anomaly"])
VP = validate_plan(PLAN)
HZ = [3, 6, 12]

SYN = {  # mevcut ureticinin varyantlari
 "base40":   {"n_days": 40},
 "d60":      {"n_days": 60},
 "d120":     {"n_days": 120},
 "sym20":    {"n_days": 40, "n_symbols": 20},
 "sym4r1":   {"n_days": 60, "n_symbols": 4, "event_rate": 1.0},
 "vov25":    {"n_days": 40, "vol_of_vol": 0.25},
 "pers99":   {"n_days": 40, "vol_persist": 0.99},
 "mkt3":     {"n_days": 40, "sigma_mkt": 0.003},
 "rare80":   {"n_days": 80, "event_rate": 0.2},
 "seas12":   {"n_days": 40, "seasonality": 1.2},
}

def garch_world(seed, *, n_days=40, n_symbols=8, mode="random", rate=0.5, vol_effect=0.0, df=4):
    """svk.synth'ten bagimsiz uretici: hisse ve piyasa icin GARCH(1,1), Student-t yenilikler,
    U bicimli gun ici oruntu, kalin kuyruklu gece boslugu. Alarmlar fiyattan bagimsizdir.
    mode: random | clustered (alarmlar az sayida gune, cok hisseye birden yigilir) | open
    (alarmlar seansin ilk saatine yigilir)."""
    rng = np.random.default_rng([seed, 77])
    S, D, B, SUB = n_symbols, n_days, 96, 4
    T = D * B
    x = np.linspace(-1, 1, B); season = np.tile(0.7 + 0.9 * x ** 2, D)
    def garch(n, base):
        z = rng.standard_t(df, size=(n, T)) / np.sqrt(df / (df - 2))
        r = np.zeros((n, T)); s2 = np.full(n, base ** 2)
        a, b = 0.08, 0.90; om = base ** 2 * (1 - a - b)
        for t in range(T):
            r[:, t] = np.sqrt(s2) * z[:, t]
            s2 = om + a * r[:, t] ** 2 + b * s2
        return r
    mkt = garch(1, 0.0008)[0] * season
    beta = rng.uniform(0.5, 1.5, S)
    idio = garch(S, 0.0015) * season[None]
    # alarmlar
    if mode == "clustered":
        hot = rng.random(D) < rate * 0.25
        has = hot[None, :] & (rng.random((S, D)) < 0.9) | (rng.random((S, D)) < rate * 0.1)
        col0 = rng.integers(0, B, D); col = np.clip(col0[None, :] + rng.integers(-2, 3, (S, D)), 0, B - 1)
    elif mode == "open":
        has = rng.random((S, D)) < rate; col = rng.integers(0, 12, (S, D))
    else:
        has = rng.random((S, D)) < rate; col = rng.integers(0, B, (S, D))
    idio3 = idio.reshape(S, D, B)
    if vol_effect:
        for s, d in zip(*np.nonzero(has)):
            c = int(col[s, d]); idio3[s, d, c + 1:c + 7] *= 1 + vol_effect
    bar = beta[:, None] * mkt[None] + idio3.reshape(S, T)
    def ohlc(bar_r, gaps, p0):
        n = bar_r.shape[0]
        # bar getirisini 4 alt adima bol: Brown koprusu benzeri, toplam korunur
        e = rng.normal(0, 1, (n, T, SUB)) * (np.abs(bar_r)[:, :, None] * 0.6 + 1e-5)
        e = e - e.mean(axis=2, keepdims=True) + bar_r[:, :, None] / SUB
        sub = e.reshape(n, D, B, SUB)
        day_tot = sub.sum(axis=(-1, -2))
        start = np.cumsum(gaps, axis=-1) + np.concatenate([np.zeros((n, 1)), np.cumsum(day_tot, axis=-1)[:, :-1]], axis=-1)
        within = np.cumsum(sub.reshape(n, D, B * SUB), axis=-1).reshape(sub.shape)
        lp = np.log(p0) + start[:, :, None, None] + within
        c = lp[..., -1]
        o = np.concatenate([(np.log(p0) + start)[..., None], c[..., :-1]], axis=-1)
        h = np.maximum(lp.max(axis=-1), o); l = np.minimum(lp.min(axis=-1), o)
        return tuple(np.round(np.exp(z), 6) for z in (o, h, l, c))
    gm = rng.standard_t(df, D) * 0.004
    gi = rng.standard_t(df, (S, D)) * 0.004
    so = ohlc(bar, gi + beta[:, None] * gm[None], 100.0)
    io = ohlc(mkt[None], gm[None], 1000.0)
    o, h, l, c = (np.concatenate([a, b_], axis=0) for a, b_ in zip(so, io))
    h, l = np.maximum.reduce([h, o, c]), np.minimum.reduce([l, o, c])
    days = pd.bdate_range("2026-01-05", periods=D).to_numpy().astype("datetime64[D]")
    syms = [f"G{i+1:02d}" for i in range(S)]
    panel = panel_from_arrays(syms + [VP["benchmark_symbol"]], days, VP, o, h, l, c)
    rows = []
    for s, d in zip(*np.nonzero(has)):
        ts = (pd.Timestamp(days[d]) + pd.Timedelta(minutes=600 + int(col[s, d]) * 5, seconds=int(rng.integers(1, 300)))).tz_localize(VP["timezone"])
        rows.append((ts, syms[s], "anomaly", 1.0, f"g{d:03d}{s:02d}"))
    sig = pd.DataFrame(rows, columns=["ts", "symbol", "event_type", "direction", "id"]); sig["avail"] = sig["ts"]
    return panel, sig

IND = {
 "g_rand40":  dict(n_days=40),
 "g_rand80":  dict(n_days=80),
 "g_clust60": dict(n_days=60, mode="clustered"),
 "g_open40":  dict(n_days=40, mode="open"),
 "g_sym20":   dict(n_days=40, n_symbols=20),
 "g_df3":     dict(n_days=60, df=3),
}

def one(name, eff, seed, target="parkinson_delta_vs_control"):
    if name in SYN:
        panel, sig, _ = make_world(VP, {**SYN[name], "vol_effect": eff}, seed)
    else:
        panel, sig = garch_world(seed, vol_effect=eff, **IND[name])
    g = Grid(panel, VP); loc = locate(sig, panel, VP); g.mark_events(loc, max(HZ))
    ev = drop_overlaps(loc, max(HZ))
    out = []
    for k in HZ:
        e = event_effects(g, ev, target, k, VP); ok = e["reason"] == ""
        out.append((e.loc[ok, "effect"].to_numpy(float), e.loc[ok, "day"].to_numpy(), ev.loc[e.index[ok.to_numpy()], "s"].to_numpy(),
                    e.attrs["control_day"], e.attrs["control_value"]))
    return out

if __name__ == "__main__":
    name, eff, reps, off = sys.argv[1], float(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
    target = sys.argv[5] if len(sys.argv) > 5 else "parkinson_delta_vs_control"
    t = time.time()
    data = [one(name, eff, 500000 + off + i, target) for i in range(reps)]
    tag = "" if target.startswith("park") else "_car"
    pickle.dump(data, open(f"/tmp/inf/d_{name}_{eff}{tag}_{off}.pkl", "wb"))
    print(name, eff, reps, round(time.time() - t), flush=True)
