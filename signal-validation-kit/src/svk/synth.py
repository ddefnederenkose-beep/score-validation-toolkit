"""Bilinen dogruyla calisan sentetik veri ureticisi.

Uretilen dunya: ortak piyasa hareketi, hisseye ozgu getiri, gun ici mevsimsellik (U bicimi),
kalici oynaklik (log-oynaklikta AR(1)) ve gece boslugu. Her bar dort alt adimdan uretilir, bu
yuzden acilis/yuksek/dusuk/kapanis tutarlidir.

Olay dunyalari:
* ``random``: alarm zamanlari fiyattan bagimsiz secilir.
* ``triggered``: alarm, bir barin araligi son barlara gore buyuk oldugunda calar. Alarmin
  fiyatin zaten gosterdigi seyin otesinde bilgisi yoktur, ama oynaklik kalici oldugu icin alarm
  sonrasi oynaklik yine yuksek gorunur. Yontemin bu tuzaga dusup dusmedigi boyle olculur.

Etki her zaman sinyalden *sonraki* barda baslar.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .io import Panel, panel_from_arrays

SUB = 4

WORLD_DEFAULTS = {
    "kind": "event",            # event | score
    "n_symbols": 8, "n_days": 40, "start": "2026-01-05",
    "sigma_bar": 0.0015, "sigma_mkt": 0.0008, "vol_persist": 0.97, "vol_of_vol": 0.12,
    "overnight": 0.006, "seasonality": 0.6,
    "alarm": "random",          # random | triggered
    "event_rate": 0.5,          # sembol-gun basina alarm olasiligi (random)
    "trigger_mult": 2.5,        # triggered: aralik > carpan x son 6 barin ortalama araligi
    "vol_effect": 0.0,          # alarm sonrasi oynaklik carpani - 1
    "drift_effect": 0.0,        # alarm sonrasi bar basina yonlu getiri (yon x deger)
    "effect_bars": 6,
    "event_type": "anomaly",
    "score_ic": 0.0,            # skor ile hedef ufuktaki ozgun getiri arasindaki korelasyon
    "score_horizon": 1, "score_persist": 0.9, "signal_id": "demo",
}


def _days(start: str, n: int) -> np.ndarray:
    return pd.bdate_range(start, periods=n).to_numpy().astype("datetime64[D]")


def make_world(plan: dict, world: dict | None, seed: int):
    """(Panel, sinyal tablosu, gercek) uretir. Sinyal tablosu load_signals ciktisiyla ayni
    sutunlari tasir, boylece dosyaya yazmadan dogrudan analiz edilebilir."""
    w = {**WORLD_DEFAULTS, **(world or {})}
    bad = set(w) - set(WORLD_DEFAULTS)
    if bad:
        raise ValueError(f"bilinmeyen dunya ayari: {sorted(bad)}")
    rng = np.random.default_rng(seed)
    S, D = w["n_symbols"], w["n_days"]
    bm, tz = plan["bar_minutes"], plan["timezone"]
    oh, om = (int(x) for x in plan["session"]["open"].split(":"))
    ch, cm = (int(x) for x in plan["session"]["close"].split(":"))
    open_min, close_min = oh * 60 + om, ch * 60 + cm
    B = 1 if bm == 1440 else (close_min - open_min) // bm
    days = _days(w["start"], D)
    bench = plan.get("benchmark_symbol") or "INDEX"
    symbols = [f"S{i + 1:02d}" for i in range(S)]

    x = np.linspace(-1, 1, B) if B > 1 else np.zeros(1)
    season = 1 + w["seasonality"] * (x ** 2 - 1 / 3)
    T = D * B
    lv = np.zeros((S, T))
    eta = rng.normal(0, w["vol_of_vol"], (S, T))
    phi = w["vol_persist"]
    lv[:, 0] = eta[:, 0] / np.sqrt(1 - phi ** 2)
    for t in range(1, T):
        lv[:, t] = phi * lv[:, t - 1] + eta[:, t]
    scale = np.sqrt(bm / 5.0)
    sig = w["sigma_bar"] * scale * np.exp(lv - lv.var()) * np.tile(season, D)[None]
    beta = rng.uniform(0.6, 1.4, S)
    mkt = rng.normal(0, 1, (T, SUB)) * (w["sigma_mkt"] * scale * np.tile(season, D))[:, None] / np.sqrt(SUB)
    idio = rng.normal(0, 1, (S, T, SUB)) * sig[:, :, None] / np.sqrt(SUB)
    gap_m = rng.normal(0, w["overnight"] * 0.5, D)
    gap_i = rng.normal(0, w["overnight"], (S, D))

    # --- alarmlar -----------------------------------------------------------------------------
    ev_rows = []
    truth = {"world": w, "seed": seed}
    if w["kind"] == "event" and B > 1:
        base = (beta[:, None, None] * mkt[None] + idio).reshape(S, D, B, SUB)
        if w["alarm"] == "random":
            has = rng.random((S, D)) < w["event_rate"]
            col = rng.integers(0, B, (S, D))
        else:
            path = np.cumsum(base, axis=3)
            rngbar = np.maximum(path.max(axis=3), 0) - np.minimum(path.min(axis=3), 0)
            trail = np.full_like(rngbar, np.inf)
            cs = np.cumsum(rngbar, axis=2)
            trail[:, :, 6:] = (cs[:, :, 5:-1] - np.concatenate(
                [np.zeros((S, D, 1)), cs[:, :, :-7]], axis=2)) / 6
            hit = rngbar > w["trigger_mult"] * trail
            has = hit.any(axis=2)
            col = hit.argmax(axis=2)
        sec = rng.integers(1, bm * 60, (S, D))
        direction = rng.choice([-1, 1], (S, D))
        idio4 = idio.reshape(S, D, B, SUB)
        for s, d in zip(*np.nonzero(has)):
            c = int(col[s, d])
            a, b = c + 1, min(c + 1 + w["effect_bars"], B)
            if w["vol_effect"]:
                idio4[s, d, a:b] *= 1 + w["vol_effect"]
            if w["drift_effect"]:
                idio4[s, d, a:b] += direction[s, d] * w["drift_effect"] / SUB
            ts = (pd.Timestamp(days[d]) + pd.Timedelta(minutes=open_min + c * bm)
                  + pd.Timedelta(seconds=int(sec[s, d]))).tz_localize(tz)
            ev_rows.append((ts, symbols[s], w["event_type"], float(direction[s, d]),
                            f"e{d:03d}{s:02d}"))
        idio = idio4.reshape(S, T, SUB)

    # --- fiyatlar -----------------------------------------------------------------------------
    def ohlc(sub, gaps, p0):
        """sub: (..., D, B, SUB) alt adim log getirileri; gaps: (..., D) gece boslugu."""
        day_tot = sub.sum(axis=(-1, -2))
        start = np.cumsum(gaps, axis=-1) + np.concatenate(
            [np.zeros(day_tot.shape[:-1] + (1,)), np.cumsum(day_tot, axis=-1)[..., :-1]], axis=-1)
        within = np.cumsum(sub.reshape(sub.shape[:-2] + (B * SUB,)), axis=-1).reshape(sub.shape)
        lp = np.log(p0) + start[..., None, None] + within
        c = lp[..., -1]
        o = np.concatenate([(np.log(p0) + start)[..., None], c[..., :-1]], axis=-1)
        h = np.maximum(lp.max(axis=-1), o)
        l = np.minimum(lp.min(axis=-1), o)
        return tuple(np.round(np.exp(z), 6) for z in (o, h, l, c))

    stock_sub = (beta[:, None, None] * mkt[None] + idio).reshape(S, D, B, SUB)
    so, sh, sl, sc_ = ohlc(stock_sub, gap_i + beta[:, None] * gap_m[None], 100.0)
    io_, ih, il, ic_ = ohlc(mkt.reshape(1, D, B, SUB), gap_m[None], 1000.0)
    o, h, l, c = (np.concatenate([a, b], axis=0) for a, b in ((so, io_), (sh, ih), (sl, il), (sc_, ic_)))
    h, l = np.maximum.reduce([h, o, c]), np.minimum.reduce([l, o, c])
    panel = panel_from_arrays(symbols + [bench], days, plan, o, h, l, c)

    # --- sinyal tablosu -----------------------------------------------------------------------
    if w["kind"] == "event":
        sig_df = pd.DataFrame(ev_rows, columns=["ts", "symbol", "event_type", "direction", "id"])
        sig_df["avail"] = sig_df["ts"]
        truth["n_events"] = len(sig_df)
    else:
        k = w["score_horizon"]
        idio_bar = idio.sum(axis=2)                              # (S, T)
        fut = np.zeros((S, T))
        csum = np.concatenate([np.zeros((S, 1)), np.cumsum(idio_bar, axis=1)], axis=1)
        last = np.minimum(np.arange(T) + 1 + k, T)
        fut = csum[:, last] - csum[:, np.minimum(np.arange(T) + 1, T)]   # sonraki k barin ozgun getirisi
        z = (fut - fut.mean(axis=0)) / (fut.std(axis=0) + 1e-18)
        noise = np.zeros((S, T))
        e = rng.normal(0, 1, (S, T))
        ps = w["score_persist"]
        noise[:, 0] = e[:, 0]
        for t in range(1, T):
            noise[:, t] = ps * noise[:, t - 1] + np.sqrt(1 - ps ** 2) * e[:, t]
        a = w["score_ic"]
        val = 50 + 15 * (a * z + np.sqrt(1 - a ** 2) * noise)
        rows = []
        for t in range(T):
            d, cidx = divmod(t, B)
            # skor, barin kapanisindan hemen sonra damgalanir; giris bir sonraki tam bardir
            stamp = (pd.Timestamp(days[d]) + pd.Timedelta(
                minutes=(close_min if B == 1 else open_min + (cidx + 1) * bm) - 1)).tz_localize(tz)
            for s in range(S):
                rows.append((stamp, symbols[s], round(float(val[s, t]), 4), w["signal_id"]))
        sig_df = pd.DataFrame(rows, columns=["ts", "symbol", "value", "signal_id"])
        sig_df["avail"] = sig_df["ts"]
    return panel, sig_df, truth


def write_csv(panel: Panel, sig: pd.DataFrame, plan: dict, out_dir: str | Path, kind: str) -> tuple[Path, Path]:
    """Dunyayi girdi sozlesmesine uygun iki CSV olarak yazar."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    tz = plan["timezone"]
    rows = []
    daily = panel.daily
    S = len(panel.symbols)
    for si in range(S):
        for d, day in enumerate(panel.days):
            for b in range(panel.bars_per_day):
                r, cidx = (0, d) if daily else (d, b)
                if not np.isfinite(panel.c[si, r, cidx]):
                    continue
                t0 = pd.Timestamp(day)
                stamp = t0.strftime("%Y-%m-%d") if daily else (
                    t0 + pd.Timedelta(minutes=panel.open_min + b * panel.bar_minutes)
                ).tz_localize(tz).isoformat()
                rows.append((stamp, panel.symbols[si], panel.o[si, r, cidx], panel.h[si, r, cidx],
                             panel.l[si, r, cidx], panel.c[si, r, cidx], 0))
    prices = out / "bars.csv"
    pd.DataFrame(rows, columns=["timestamp", "symbol", "open", "high", "low", "close", "volume"]
                 ).to_csv(prices, index=False)
    s = sig.copy()
    s["timestamp"] = s["ts"].map(lambda t: t.isoformat())
    if kind == "event":
        s["direction"] = s["direction"].map(lambda v: "" if pd.isna(v) else str(int(v)))
        s = s.rename(columns={"id": "event_id"})[["timestamp", "symbol", "event_type", "direction", "event_id"]]
        path = out / "events.csv"
    else:
        s = s[["timestamp", "symbol", "value", "signal_id"]]
        path = out / "scores.csv"
    s.to_csv(path, index=False)
    return path, prices
