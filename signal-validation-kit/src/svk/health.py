"""Sinyal sagligi: yalnizca betimleyici ozetler. Hipotez testi degildir, karara girmez.

Amac, sonuclari yorumlamadan once sinyalin kendisinde bakilmasi gereken yerleri gostermektir:
skorlar guncelleniyor mu, kapsama dusuyor mu, hisselerin siralamasi bir gunde altust oluyor mu
(formul degisikligi izi), alarmlar belli gunlere ya da hisselere yigiliyor mu. Isaretlenen gun
"burada bir sey oldu" demek degildir; "buraya bakin" demektir.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

FLAG_TEXT = {
    "RANK_BREAK": "Hisselerin skor sıralaması bir önceki güne göre olağan dışı ölçüde değişti",
    "LEVEL_SHIFT": "Skorların ortalaması bir günde olağan dışı ölçüde kaydı",
    "COVERAGE_DROP": "Skoru olan hisse sayısı olağan düzeyin yüzde 80'inin altına düştü",
    "FROZEN": "Bütün skorlar bir önceki günle aynı kaldı",
    "BURST": "Alarm sayısı olağan günlerin çok üstünde",
}
Z_LIMIT = 5.0


def _robust_z(x: np.ndarray, floor: float) -> np.ndarray:
    ok = np.isfinite(x)
    if ok.sum() < 10:
        return np.full(len(x), np.nan)
    med = np.median(x[ok])
    mad = max(1.4826 * np.median(np.abs(x[ok] - med)), floor)
    return (x - med) / mad


def score_health(sig: pd.DataFrame) -> list[dict]:
    """Skor kimligi basina gunluk seri ve isaretlenen gunler."""
    out = []
    if sig.empty:
        return out
    df = sig.assign(day=sig["ts"].dt.tz_localize(None).dt.normalize()).sort_values("ts")
    for sid, g in df.groupby("signal_id", sort=True):
        wide = g.drop_duplicates(["day", "symbol"], keep="last").pivot(index="day", columns="symbol", values="value")
        v = wide.to_numpy(float)
        T = len(wide)
        n = np.isfinite(v).sum(axis=1)
        mean, std = np.nanmean(v, axis=1), np.nanstd(v, axis=1)
        rc, same = np.full(T, np.nan), np.full(T, np.nan)
        rk = wide.rank(axis=1).to_numpy(float)
        for t in range(1, T):
            m = np.isfinite(v[t]) & np.isfinite(v[t - 1])
            if m.sum() >= 5:
                a, b = wide.iloc[t][m].rank().to_numpy(), wide.iloc[t - 1][m].rank().to_numpy()
                if a.std() > 0 and b.std() > 0:
                    rc[t] = float(np.corrcoef(a, b)[0, 1])
            if m.sum() >= 3:
                same[t] = float((v[t][m] == v[t - 1][m]).mean())
        del rk
        step = np.full(T, np.nan)
        pooled = np.nanmedian(std) if np.isfinite(std).any() else np.nan
        if pooled and pooled > 0:
            step[1:] = np.abs(np.diff(mean)) / pooled
        z_rc, z_step = _robust_z(rc, 0.01), _robust_z(step, 0.02)
        med_n = np.median(n)
        days = [d.strftime("%Y-%m-%d") for d in wide.index]
        flags = []
        for t in range(T):
            if z_rc[t] < -Z_LIMIT:
                flags.append({"day": days[t], "code": "RANK_BREAK", "value": float(rc[t])})
            if z_step[t] > Z_LIMIT:
                flags.append({"day": days[t], "code": "LEVEL_SHIFT", "value": float(step[t])})
            if n[t] < 0.8 * med_n:
                flags.append({"day": days[t], "code": "COVERAGE_DROP", "value": float(n[t])})
            if same[t] == 1.0:
                flags.append({"day": days[t], "code": "FROZEN", "value": 1.0})
        # hisse basina en uzun degismeyen seri (gun)
        eq = (v[1:] == v[:-1]) & np.isfinite(v[1:])
        run = np.zeros(v.shape[1], int)
        best = np.zeros(v.shape[1], int)
        for t in range(eq.shape[0]):
            run = np.where(eq[t], run + 1, 0)
            best = np.maximum(best, run)
        out.append({"signal_id": str(sid), "days": days, "n_names": n.astype(int).tolist(),
                    "rank_corr": [None if not np.isfinite(x) else float(x) for x in rc],
                    "unchanged_share": [None if not np.isfinite(x) else float(x) for x in same],
                    "median_names": float(med_n),
                    "median_rank_corr": float(np.nanmedian(rc)) if np.isfinite(rc).any() else None,
                    "longest_unchanged_run": int(best.max()) if len(best) else 0,
                    "flags": flags})
    return out


def event_health(loc: pd.DataFrame, panel) -> dict:
    """Alarm sikligi ve yigilma ozetleri (konumlanmis, gecerli olaylar)."""
    ok = loc[loc["reason"] == ""]
    days = panel.days if not panel.daily else None
    if days is None or ok.empty:
        return {}
    cnt = np.bincount(ok["row"].to_numpy(int), minlength=len(days)).astype(float)
    z = _robust_z(cnt, 1.0)
    lab = [str(d) for d in days.astype("datetime64[D]")]
    by_sym = ok["s"].value_counts()
    bars_h = max(60 // panel.bar_minutes, 1)
    hour = (panel.open_min + ok["ca"].to_numpy(int) * panel.bar_minutes) // 60
    hours = {int(h): int(c) for h, c in zip(*np.unique(hour, return_counts=True))}
    del bars_h
    return {"days": lab, "per_day": cnt.astype(int).tolist(), "median_per_day": float(np.median(cnt)),
            "max_per_day": int(cnt.max()), "days_without": int((cnt == 0).sum()),
            "top_symbol_share": float(by_sym.iloc[0] / len(ok)), "n_symbols_with_events": int(len(by_sym)),
            "by_hour": hours,
            "flags": [{"day": lab[t], "code": "BURST", "value": float(cnt[t])}
                      for t in range(len(cnt)) if z[t] > Z_LIMIT]}


def event_profile(grid, ev: pd.DataFrame, span: int = 12) -> list[dict]:
    """Olay zamani profili: giris barina gore -span..+span barlarda ortalama fiyat araligi, ayni
    hissenin ayni saat dilimindeki (diger gunler) ortalamasina oran olarak. 1 = olagan duzey.
    Betimleyicidir; standart hata olaylari bagimsiz sayar ve yalnizca goz karari icindir."""
    ok = ev[ev["reason"] == ""]
    p = grid.p
    if p.daily or len(ok) < 5:
        return []
    with np.errstate(invalid="ignore", divide="ignore"):
        lr = np.log(p.h / p.l)
    fin = np.isfinite(lr)
    tot, cnt = np.where(fin, lr, 0).sum(axis=1), fin.sum(axis=1)          # (S, C)
    s, row, ce = (ok[c].to_numpy(int) for c in ("s", "row", "ce"))
    rows = []
    for j in range(-span, span + 1):
        c = ce + j
        m = (c >= 0) & (c < grid.C)
        x = np.full(len(s), np.nan)
        own = lr[s[m], row[m], c[m]]
        base = (tot[s[m], c[m]] - np.where(np.isfinite(own), own, 0)) / np.maximum(cnt[s[m], c[m]] - np.isfinite(own), 1)
        with np.errstate(invalid="ignore", divide="ignore"):
            x[m] = np.where(base > 0, own / base, np.nan)
        f = np.isfinite(x)
        if f.sum() >= 5:
            rows.append({"offset": j, "n": int(f.sum()), "mean": float(x[f].mean()),
                         "se": float(x[f].std(ddof=1) / np.sqrt(f.sum()))})
    return rows


def _group_row(label: str, x: np.ndarray, day: np.ndarray, level: np.ndarray) -> dict:
    """Bir alt grubun betimleyici ozeti. Standart hata gun kumelidir; test degildir."""
    n = len(x)
    row = {"label": label, "n": int(n), "n_days": int(len(np.unique(day))) if n else 0,
           "mean": None, "se": None, "effect_rel": None}
    if n:
        m = float(x.mean())
        row["mean"] = m
        _, inv = np.unique(day, return_inverse=True)
        tot = np.bincount(inv, weights=x - m)
        if len(tot) > 1:
            row["se"] = float(np.sqrt((tot ** 2).sum() * len(tot) / (len(tot) - 1)) / n)
        lv = level[np.isfinite(level)]
        if len(lv) == n and lv.mean() > 0:
            row["effect_rel"] = m / float(lv.mean())
    return row


def event_breakdowns(ev: pd.DataFrame, eff: pd.DataFrame, panel, plan: dict) -> list[dict]:
    """Ana ufukta, analize giren olaylarin alt gruplara gore ortalama etkisi: seans bolumu, onem
    derecesi, yon etiketi ve alt donem. Yalnizca betimleyicidir: p degeri verilmez, karara ve
    coklu test duzeltmesine girmez. Alt gruplar arasi fark buradan iddia edilemez."""
    ok = (eff["reason"] == "").to_numpy()
    if panel.daily or not ok.any():
        return []
    e = ev[ok]
    x = eff.loc[ok, "effect"].to_numpy(float)
    day = eff.loc[ok, "day"].to_numpy()
    level = eff.loc[ok, "control_level"].to_numpy(float) if "control_level" in eff else np.full(len(x), np.nan)
    out = []

    def add(dim, labels, order):
        labels = np.asarray(labels, dtype=object)
        rows = [_group_row(lab, x[labels == lab], day[labels == lab], level[labels == lab]) for lab in order]
        if sum(r["n"] > 0 for r in rows) >= 1:
            out.append({"dimension": dim, "rows": rows})

    om = plan["report"]["open_minutes"]
    if om > 0:
        first = e["ca"].to_numpy(int) * panel.bar_minutes < om
        a, b = f"Seansın ilk {om} dakikası", "Seansın geri kalanı"
        add("Seans bölümü", np.where(first, a, b), [a, b])
    sev = e["severity"].to_numpy(object) if "severity" in e else np.array([""] * len(e), dtype=object)
    if (sev != "").any():
        lab = np.where(sev == "", "(boş)", sev)
        known = ["düşük", "dusuk", "low", "orta", "medium", "yüksek", "yuksek", "high", "kritik", "critical"]
        rank = lambda v: (known.index(v.strip().lower()) if v.strip().lower() in known else len(known), v)
        add("Önem derecesi", lab, sorted(set(lab), key=rank))       # bilinen dereceler artan onem sirasiyla
    d = e["direction"].to_numpy(float)
    lab = np.where(d == 1, "Yukarı", np.where(d == -1, "Aşağı", "Nötr ya da boş"))
    if len(set(lab)) > 1:
        add("Yön etiketi", lab, [v for v in ("Yukarı", "Aşağı", "Nötr ya da boş") if v in set(lab)])
    dates = panel.days[e["row"].to_numpy(int)]
    brk = [np.datetime64(b_, "D") for b_ in plan["report"]["period_breaks"]]
    if not brk and len(panel.days) >= 2:
        brk = [panel.days[len(panel.days) // 2]]                 # verilmemisse: verinin iki yarisi
    if brk:
        seg = np.searchsorted(np.array(brk), dates, side="right")      # kirilma gunu sonraki doneme aittir
        names = [f"{brk[0]} öncesi"] + [f"{brk[i - 1]} – {brk[i]} öncesi" for i in range(1, len(brk))] \
            + [f"{brk[-1]} ve sonrası"]
        add("Alt dönem", np.array(names, dtype=object)[seg], names)
    return out
