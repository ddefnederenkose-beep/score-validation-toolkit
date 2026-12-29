"""Bilinen dogruyla calisan sentetik veri ureticisi.

Uretilen dunya: ortak piyasa hareketi, hisseye ozgu getiri, gun ici mevsimsellik (U bicimi),
kalici oynaklik (log-oynaklikta AR(1)) ve gece boslugu. Her bar dort alt adimdan uretilir, bu
yuzden acilis/yuksek/dusuk/kapanis tutarlidir.

Olay dunyalari:
* ``random``: alarm zamanlari fiyattan bagimsiz secilir.
* ``triggered``: alarm, bir barin araligi son barlara gore buyuk oldugunda calar. Alarmin
  fiyatin zaten gosterdigi seyin otesinde bilgisi yoktur, ama oynaklik kalici oldugu icin alarm
  sonrasi oynaklik yine yuksek gorunur. Yontemin bu tuzaga dusup dusmedigi boyle olculur.
* ``mixed``: alarm kismen fiyat hareketinden, kismen fiyattan bagimsiz bir bilesenden turer
  (bilesik skorla calisan gercek alarm sistemlerine benzer). Fiyat bileseni, ``mix_bar`` fiyat
  barindan olusan bir pencerenin araliginin onceki ``mix_lookback`` pencerenin ortalamasina
  oranidir; ``price_weight`` bu bilesenin agirligidir (0 = rastgele, 1 = tamamen fiyat).
  Fiyattan bagimsiz bilesen, etki gomulmedikce hicbir bilgi tasimaz.

Hacim, barin araligiyla iliskili ve gurultulu uretilir; yalnizca hacim kosullu kiyas kurali kullanir.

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
    "alarm": "random",          # random | triggered | mixed
    "event_rate": 0.5,          # sembol-gun basina alarm olasiligi (random)
    "trigger_mult": 2.5,        # triggered: aralik > carpan x son 6 barin ortalama araligi
    "vol_effect": 0.0,          # alarm sonrasi oynaklik carpani - 1
    "drift_effect": 0.0,        # alarm sonrasi bar basina yonlu getiri (yon x deger)
    "effect_bars": 6,
    "event_type": "anomaly",
    "price_weight": 0.5,        # mixed: alarm skorunda fiyat bileseninin agirligi (0..1)
    "mix_bar": 1,               # mixed: fiyat bileseninin penceresi (fiyat bari adedi, seansa hizali)
    "mix_lookback": 6,          # mixed: oranin paydasindaki onceki pencere sayisi
    "dir_from_move": False,     # mixed: yon etiketi, alarmi doguran pencerenin fiyat yonu olsun
    "neutral_share": 0.0,       # yon etiketi bos (notr) birakilan alarmlarin payi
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
        if w["alarm"] not in {"random", "triggered", "mixed"}:
            raise ValueError("alarm: random, triggered ya da mixed olmali")
        ev_list = None
        if w["alarm"] == "random":
            has = rng.random((S, D)) < w["event_rate"]
            col = rng.integers(0, B, (S, D))
        elif w["alarm"] == "mixed":
            mb, nl, pw = int(w["mix_bar"]), int(w["mix_lookback"]), float(w["price_weight"])
            if not (0 <= pw <= 1) or mb < 1 or nl < 1 or B // mb <= nl:
                raise ValueError("mixed: price_weight 0..1, mix_bar ve mix_lookback seansa sigmali")
            R = B // mb
            lp = np.cumsum(base.reshape(S, D, B * SUB), axis=2)
            lp0 = np.concatenate([np.zeros((S, D, 1)), lp], axis=2)        # gun basindan log fiyat yolu
            win = np.lib.stride_tricks.sliding_window_view(lp0, mb * SUB + 1, axis=2)[:, :, ::mb * SUB][:, :, :R]
            rw = win.max(axis=3) - win.min(axis=3)                           # pencere araligi (acilis dahil)
            cs = np.concatenate([np.zeros((S, D, 1)), np.cumsum(rw, axis=2)], axis=2)
            ratio = np.full(rw.shape, np.nan)
            ratio[:, :, nl:] = rw[:, :, nl:] / ((cs[:, :, nl:-1] - cs[:, :, :-nl - 1]) / nl)
            valid = np.isfinite(ratio) & (ratio > 0)
            valid[:, :, -1] &= (R * mb < B)                                  # giris bari seansin icinde kalmali
            lz = np.log(np.where(valid, ratio, 1.0))
            z = (lz - lz[valid].mean()) / lz[valid].std()
            score = pw * z + np.sqrt(1 - pw ** 2) * rng.normal(0, 1, rw.shape)
            want = min(w["event_rate"] * S * D, 0.5 * valid.sum())
            thr = np.quantile(score[valid], 1 - want / valid.sum())
            ms, md, mj = np.nonzero(valid & (score > thr))
            ev_list = list(zip(ms.tolist(), md.tolist(), ((mj + 1) * mb - 1).tolist()))
            has = np.zeros((S, D), bool)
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
        if ev_list is None:
            sec = rng.integers(1, bm * 60, (S, D))
            direction = rng.choice([-1, 1], (S, D))
            ev_list = [(int(s), int(d), int(col[s, d])) for s, d in zip(*np.nonzero(has))]
            ev_sec = [int(sec[s, d]) for s, d, _ in ev_list]
            ev_dir = [float(direction[s, d]) for s, d, _ in ev_list]
            ev_id = [f"e{d:03d}{s:02d}" for s, d, _ in ev_list]
        else:
            ev_sec = rng.integers(1, bm * 60, len(ev_list)).tolist()
            ev_dir = rng.choice([-1.0, 1.0], len(ev_list)).tolist()
            if w["dir_from_move"]:
                mv = np.sign(win[ms, md, mj, -1] - win[ms, md, mj, 0])
                ev_dir = np.where(mv == 0, 1.0, mv).tolist()
            ev_id = [f"e{d:03d}{s:02d}c{c:03d}" for s, d, c in ev_list]
        if w["neutral_share"] > 0:
            # ayri bir uretec: yon etiketini silmek dunyanin geri kalanini degistirmez
            neutral = np.random.default_rng([seed, 991]).random(len(ev_list)) < w["neutral_share"]
            ev_dir = [np.nan if nz else v for v, nz in zip(ev_dir, neutral)]
        idio4 = idio.reshape(S, D, B, SUB)
        for (s, d, c), sec_, dir_, id_ in zip(ev_list, ev_sec, ev_dir, ev_id):
            a, b = c + 1, min(c + 1 + w["effect_bars"], B)
            if w["vol_effect"]:
                idio4[s, d, a:b] *= 1 + w["vol_effect"]
            if w["drift_effect"] and dir_ == dir_:
                idio4[s, d, a:b] += dir_ * w["drift_effect"] / SUB
            ts = (pd.Timestamp(days[d]) + pd.Timedelta(minutes=open_min + c * bm)
                  + pd.Timedelta(seconds=sec_)).tz_localize(tz)
            ev_rows.append((ts, symbols[s], w["event_type"], dir_, id_))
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
    # hacim: barin araligiyla iliskili (0,7) ve gurultulu. Ayri bir uretecle uretilir, boylece
    # fiyatlar ve alarmlar hacim eklenmeden onceki dunyalarla birebir ayni kalir.
    rv = np.random.default_rng([seed, 7])
    with np.errstate(divide="ignore"):
        lr = np.log(np.maximum(np.log(h / l), 1e-12))
    zr = (lr - lr.mean(axis=(1, 2), keepdims=True)) / (lr.std(axis=(1, 2), keepdims=True) + 1e-18)
    vol = np.round(np.exp(np.log(20000.0) + 0.7 * zr + 0.6 * rv.normal(0, 1, lr.shape))) + 1
    panel = panel_from_arrays(symbols + [bench], days, plan, o, h, l, c, vol)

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
                vol = 0 if panel.v is None or not np.isfinite(panel.v[si, r, cidx]) else int(panel.v[si, r, cidx])
                rows.append((stamp, panel.symbols[si], panel.o[si, r, cidx], panel.h[si, r, cidx],
                             panel.l[si, r, cidx], panel.c[si, r, cidx], vol))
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
