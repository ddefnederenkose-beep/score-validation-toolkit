"""Olay calismasi: anormal getiri (AR), kumulatif anormal getiri (CAR) ve olay oncesi/sonrasi
Parkinson oynakligi, eslestirilmis kontrol pencereleriyle.

AR = hisse bar getirisi - referans endeks bar getirisi (piyasaya gore duzeltilmis model).
Pencerenin ilk barinda getiri acilistan kapanisa, sonraki barlarda onceki kapanistan kapanisa
olculur. CAR, penceredeki AR degerlerinin toplamidir.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .io import Panel
from .vol import parkinson_var


def _cum(a):
    """NaN'lari sifir sayan kumulatif toplam ve gecerli eleman sayaci; basta sifir sutunu var."""
    fin = np.isfinite(a)
    z = np.zeros(a.shape[:-1] + (1,))
    return (np.concatenate([z, np.cumsum(np.where(fin, a, 0.0), axis=-1)], axis=-1),
            np.concatenate([z, np.cumsum(fin, axis=-1)], axis=-1))


class Grid:
    """Panelden turetilen pencere toplamlari. Bir kez kurulur, butun hipotezler kullanir."""

    def __init__(self, panel: Panel, plan: dict):
        self.p = panel
        self.first_open = plan["entry"]["rule"] != "same_close"
        self.C = panel.c.shape[2]
        self.cv, self.nv = _cum(parkinson_var(panel.h, panel.l))
        with np.errstate(invalid="ignore", divide="ignore"):
            self.r_oc = panel.c / panel.o - 1
            cc = np.full_like(panel.c, np.nan)
            cc[:, :, 1:] = panel.c[:, :, 1:] / panel.c[:, :, :-1] - 1
        self.r_cc = cc
        b = plan.get("benchmark_symbol")
        self.has_bench = b in panel.sidx
        self.market_model = plan["abnormal_return"]["model"] == "market_model"
        if self.has_bench:
            bi = panel.sidx[b]
            x_oc, x_cc = self.r_oc[bi][None], self.r_cc[bi][None]
            self.x_oc = np.broadcast_to(x_oc, self.r_oc.shape)
            both = np.isfinite(self.r_cc) & np.isfinite(x_cc)
            y = np.where(both, self.r_cc, np.nan)
            x = np.where(both, x_cc, np.nan)
            self.cy, self.car_n = _cum(y)
            self.cx, _ = _cum(x)
            S = panel.c.shape[0]
            if self.market_model:
                self.alpha, self.beta = self._market_model(x, y, plan["abnormal_return"])
            else:                       # piyasaya gore duzeltilmis: alfa 0, beta 1
                shape = (S, self.C) if panel.daily else (S, panel.c.shape[1])
                self.alpha, self.beta = np.zeros(shape), np.ones(shape)
        self.busy = None
        # basit tetik olcusu: barin araligi / onceki n barin ortalama araligi (ayni seans icinde)
        n = plan["control"]["trigger_lookback_bars"]
        with np.errstate(invalid="ignore", divide="ignore"):
            rng_ = np.log(panel.h / panel.l)
            cr, nr = _cum(rng_)
            ratio = np.full_like(rng_, np.nan)
            if self.C > n:
                prev = (cr[:, :, n:-1] - cr[:, :, :-n - 1]) / n
                full = (nr[:, :, n:-1] - nr[:, :, :-n - 1]) == n
                ratio[:, :, n:] = np.where(full & (prev > 0), rng_[:, :, n:] / prev, np.nan)
        self.ratio = ratio

    def _market_model(self, x, y, cfg):
        """Her sembol ve gun icin alfa ve beta: yalnizca onceki ``estimation_days`` gunun bar
        getirileriyle (gunlukte gunluk getirilerle) en kucuk kareler. Olay gununun kendisi ve
        sonrasi tahmine girmez. Yeterli gecmis yoksa NaN."""
        L, need = cfg["estimation_days"], cfg["estimation_min_days"]
        ok = np.isfinite(x) & np.isfinite(y)
        z = lambda a: np.where(ok, a, 0.0)                                   # noqa: E731
        parts = [ok.astype(float), z(x), z(y), z(x * x), z(x * y)]
        if self.p.daily:                 # eksen: sutun = gun
            parts = [a[:, 0, :] for a in parts]
        else:                            # eksen: satir = gun; gun ici toplam
            parts = [a.sum(axis=2) for a in parts]
        days = (parts[0] > 0).astype(float)
        T = parts[0].shape[1]
        idx = np.arange(T)
        lo = np.maximum(idx - L, 0)

        def win(a):
            c = np.concatenate([np.zeros((a.shape[0], 1)), np.cumsum(a, axis=1)], axis=1)
            return c[:, idx] - c[:, lo]

        n, sx, sy, sxx, sxy, nd = (win(a) for a in parts + [days])
        with np.errstate(invalid="ignore", divide="ignore"):
            var = sxx - sx * sx / n
            beta = np.where((nd >= need) & (var > 0), (sxy - sx * sy / n) / var, np.nan)
            alpha = (sy - beta * sx) / n
        return alpha, beta

    def mark_events(self, loc: pd.DataFrame, kmax: int):
        """Herhangi bir olayin sinyal barindan en uzun hedef penceresinin sonuna kadar olan
        barlari isaretler. Kontrol penceresi bu barlara degemez."""
        m = np.zeros(self.p.c.shape, bool)
        ok = (loc["s"].to_numpy() >= 0) & ~loc["reason"].isin(["NO_PRICE_DAY", "NO_PRICE_SYMBOL"]).to_numpy()
        for s, r, ca, ce in loc.loc[ok, ["s", "row", "ca", "ce"]].to_numpy():
            m[s, r, max(ca, 0):min(ce + kmax, self.C)] = True
        self.busy, _ = _cum(m.astype(float))

    # asagidaki islevler ayni sembol icin (rows, ca, ce) dizileri alir ------------------------
    def vol_pair(self, s, rows, ca, ce, k):
        """(onceki oynaklik, sonraki oynaklik); pencere eksikse NaN."""
        a0, a1 = np.maximum(ca - k, 0), ca
        b0, b1 = ce, np.minimum(ce + k, self.C)
        okp = (ca - k >= 0) & (self.nv[s, rows, a1] - self.nv[s, rows, a0] == k)
        oka = (ce + k <= self.C) & (self.nv[s, rows, b1] - self.nv[s, rows, b0] == k)
        pre = np.where(okp, np.sqrt((self.cv[s, rows, a1] - self.cv[s, rows, a0]) / k), np.nan)
        post = np.where(oka, np.sqrt((self.cv[s, rows, b1] - self.cv[s, rows, b0]) / k), np.nan)
        return pre, post

    def trigger_vol(self, s, rows, ca, ce):
        """Sinyal barinin (giristen onceki, pencere disi barlarin) oynakligi."""
        n = self.nv[s, rows, ce] - self.nv[s, rows, ca]
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.where((ce > ca) & (n == ce - ca),
                            np.sqrt((self.cv[s, rows, ce] - self.cv[s, rows, ca]) / (ce - ca)), np.nan)

    def car(self, s, rows, ce, k):
        if not self.has_bench:
            return np.full(np.broadcast(rows, ce).shape, np.nan)
        end = np.minimum(ce + k, self.C)
        cec = np.minimum(ce, self.C - 1)
        t = cec if self.p.daily else rows                  # tahminin ait oldugu gun
        a, b = self.alpha[s, t], self.beta[s, t]
        if self.first_open:
            st = np.minimum(ce + 1, self.C)
            n = self.car_n[s, rows, end] - self.car_n[s, rows, st]
            val = (self.r_oc[s, rows, cec] - a - b * self.x_oc[s, rows, cec]) \
                + (self.cy[s, rows, end] - self.cy[s, rows, st]) - a * (k - 1) \
                - b * (self.cx[s, rows, end] - self.cx[s, rows, st])
            ok = (ce + k <= self.C) & (n == k - 1)
        else:
            n = self.car_n[s, rows, end] - self.car_n[s, rows, cec]
            val = (self.cy[s, rows, end] - self.cy[s, rows, cec]) - a * k \
                - b * (self.cx[s, rows, end] - self.cx[s, rows, cec])
            ok = (ce + k <= self.C) & (n == k)
        return np.where(ok, val, np.nan)

    def no_estimate(self, s, row, ce) -> bool:
        """Piyasa modeli secili ve bu olay icin beta tahmini yoksa True."""
        if not (self.market_model and self.has_bench):
            return False
        return not np.isfinite(self.beta[s, min(ce, self.C - 1) if self.p.daily else row])

    def clean(self, s, rows, ca, ce, k):
        """Pencere araligina (onceki pencerenin basindan sonraki pencerenin sonuna) hicbir olay
        degmiyorsa True."""
        a, b = np.clip(ca - k, 0, self.C), np.clip(ce + k, 0, self.C)
        return self.busy[s, rows, b] - self.busy[s, rows, a] == 0

    def fwd_return(self, s, rows, ce, k):
        """Giristen k bar sonrasina bilesik getiri (skor hedefi)."""
        p = self.p
        last = np.minimum(ce + k - 1, self.C - 1)
        n = self.nv[s, rows, np.minimum(ce + k, self.C)] - self.nv[s, rows, np.minimum(ce, self.C)]
        with np.errstate(invalid="ignore", divide="ignore"):
            if self.first_open:
                base = p.o[s, rows, np.minimum(ce, self.C - 1)]
                ok = (ce + k <= self.C) & (n == k)
            else:
                base = p.c[s, rows, np.clip(ce - 1, 0, self.C - 1)]
                ok = (ce >= 1) & (ce + k <= self.C) & (n == k) & np.isfinite(base)
            return np.where(ok, p.c[s, rows, last] / base - 1, np.nan)


def _pending(panel: Panel, row: int, ce: int, k: int) -> bool:
    """Pencerenin sonu, verideki son barin bitisinden sonra mi?"""
    if panel.last_bar_end is None:
        return False
    last = panel.last_bar_end.tz_localize(None) if panel.last_bar_end.tzinfo else panel.last_bar_end
    if panel.daily:
        return ce + k > len(panel.days)
    end = pd.Timestamp(panel.days[row]) + pd.Timedelta(minutes=panel.open_min + (ce + k) * panel.bar_minutes)
    return end > last


def drop_overlaps(loc: pd.DataFrame, kmax: int) -> pd.DataFrame:
    """Ayni sembol ve turde, onceki tutulan olayin en uzun hedef penceresi bitmeden gelen olayi
    OVERLAP olarak isaretler (kural: ilk olayi tut)."""
    loc = loc.sort_values(["avail", "symbol"]).copy()
    reason = loc["reason"].to_numpy().copy()
    last_end = {}
    for i, (s, typ, row, ce, rs) in enumerate(zip(loc["s"], loc["event_type"], loc["row"], loc["ce"], reason)):
        if rs:
            continue
        key = (s, typ, row)
        if key in last_end and ce < last_end[key]:
            reason[i] = "OVERLAP"
        else:
            last_end[key] = ce + kmax
    loc["reason"] = reason
    return loc


def rival_events(grid: Grid, ev: pd.DataFrame, kmax: int) -> tuple[pd.DataFrame, float]:
    """Basit rakip kural: bir barin araligi, onceki barlarin ortalama araliginin esik katini
    asarsa "alarm" sayilir. Esik, rakip kuralin ayni veri uzerinde gercek alarmlarla ayni sayida
    alarm uretecegi sekilde secilir (yalnizca fiyat araliklarina bakilir, sonuclara bakilmaz).
    Ortusme kurali gercek alarmlarla aynidir: bir alarmin en uzun penceresi bitmeden gelen
    yenisi atilir. Donus: (olay tablosu, esik)."""
    p = grid.p
    okev = ev[ev["reason"] == ""]
    cols = ["s", "row", "ca", "ce", "day", "direction", "reason"]
    if p.daily or not len(okev):
        return pd.DataFrame(columns=cols), float("nan")
    gap = int(np.median(okev["ce"] - okev["ca"]))
    syms = np.unique(okev["s"].to_numpy())
    ratio = np.where(np.isfinite(grid.ratio[syms]), grid.ratio[syms], -np.inf)
    ratio[:, :, max(grid.C - gap, 0):] = -np.inf          # giris bari seansin icinde kalmali

    def pick(theta):
        hit = ratio > theta
        keep = np.zeros_like(hit)
        free = np.zeros(hit.shape[:2], int)                # bu bardan itibaren yeni alarm serbest
        for c in range(grid.C):
            k_ = hit[:, :, c] & (free <= c)
            keep[:, :, c] = k_
            free = np.where(k_, c + gap + kmax, free)
        return keep

    target = len(okev)
    vals = np.sort(ratio[np.isfinite(ratio)])
    lo, hi = 0, len(vals) - 1                              # en buyuk esik: sayi >= hedef
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if pick(vals[mid]).sum() >= target:
            lo = mid
        else:
            hi = mid - 1
    theta = float(vals[lo])
    si, ri, ci = np.nonzero(pick(theta))
    out = pd.DataFrame({"s": syms[si], "row": ri, "ca": ci, "ce": ci + gap,
                        "day": ri, "direction": np.nan, "reason": ""})
    return out, theta


def fixed_rival_events(grid: Grid, ev: pd.DataFrame, kmax: int, plan: dict, with_volume: bool) -> tuple[pd.DataFrame, dict]:
    """Sabit esikli kiyas kurali (plandaki ``rival`` bolumu).

    Fiyat barlari ``rival.bar_minutes`` uzunlugunda, seans acilisina hizali rakip barlara
    toplanir. Bir rakip barin araligi (en yuksek - en dusuk), ayni seanstaki onceki
    ``lookback_bars`` rakip barin ortalama araliginin ``range_mult`` katini asarsa kural calar;
    hacimli kuralda ayrica barin hacmi onceki ortalama hacmin ``volume_mult`` katini asmalidir.
    Kural, rakip bar kapandiginda bilinir: sinyal bari rakip barin son fiyat baridir, giris bir
    sonraki bardir (alarmlarla ayni giris kurali). Ayni hissede, onceki tutulan sinyalin en uzun
    penceresi bitmeden gelen sinyal atilir (alarmlarla ayni ortusme kurali).

    ``rival.skip_after_alarm`` aciksa (varsayilan), analize giren bir alarmin sinyal barindan sonra
    ve en uzun penceresi bitmeden calan kiyas sinyali yarisa girmez. Boyle bir sinyal alarmin isaret
    ettigi hareketin icindedir; alarmin gercek bir etkisi varsa onu rakibe yazar ve yarisi alarmin
    aleyhine bozar (olcum: etki iki katken guc binde 4; kural acikken yuzde 81). Kural yalnizca alarm
    ve kiyas sinyallerinin zamanina bakar, sonuclara bakmaz.

    Yalnizca alarm ani ve oncesindeki fiyatlara bakar; sonuclara bakmaz. Evren: sinyal
    dosyasinda analize giren en az bir alarmi olan hisseler."""
    p, rv = grid.p, plan["rival"]
    cols = ["s", "row", "ca", "ce", "day", "direction", "reason"]
    info = {"bar_minutes": rv["bar_minutes"], "lookback_bars": rv["lookback_bars"], "range_mult": rv["range_mult"],
            **({"volume_mult": rv["volume_mult"]} if with_volume else {})}
    okev = ev[ev["reason"] == ""]
    if p.daily or not len(okev):
        return pd.DataFrame(columns=cols), info
    m, n = rv["bar_minutes"] // p.bar_minutes, rv["lookback_bars"]
    R = grid.C // m
    syms = np.unique(okev["s"].to_numpy())
    shp = (len(syms), p.c.shape[1], R, m)
    h = p.h[syms][:, :, :R * m].reshape(shp)
    l = p.l[syms][:, :, :R * m].reshape(shp)
    full = np.isfinite(h).all(axis=3) & np.isfinite(l).all(axis=3)
    with np.errstate(invalid="ignore"):
        rng_ = np.where(full, np.nanmax(np.where(np.isfinite(h), h, -np.inf), axis=3)
                        - np.nanmin(np.where(np.isfinite(l), l, np.inf), axis=3), np.nan)

    def over(x, mult):
        """x > mult * (ayni seanstaki onceki n degerin ortalamasi); onceki n deger eksiksiz olmali."""
        hit = np.zeros(x.shape, bool)
        if R > n:
            cs, cn = _cum(x)
            prev = (cs[:, :, n:-1] - cs[:, :, :-n - 1]) / n
            okp = (cn[:, :, n:-1] - cn[:, :, :-n - 1]) == n
            with np.errstate(invalid="ignore"):
                hit[:, :, n:] = okp & (prev > 0) & np.isfinite(x[:, :, n:]) & (x[:, :, n:] > mult * prev)
        return hit

    hit = over(rng_, rv["range_mult"])
    if with_volume:
        if p.v is None:
            return pd.DataFrame(columns=cols), {**info, "no_volume": True}
        v = p.v[syms][:, :, :R * m].reshape(shp)
        vol = np.where(np.isfinite(v).all(axis=3), np.where(np.isfinite(v), v, 0).sum(axis=3), np.nan)
        info["no_volume"] = bool(not (np.isfinite(vol) & (vol > 0)).any())
        hit &= over(vol, rv["volume_mult"])
    info["n_fired"] = int(hit.sum())
    rows = []
    for si, ri, ji in zip(*np.nonzero(hit)):
        ca = (ji + 1) * m - 1
        if ca + 1 < p.bars_on(ri):                       # giris bari seansin icinde kalmali
            rows.append((syms[si], ri, ca))
    rows.sort(key=lambda t: (t[0], t[1], t[2]))
    info["n_after_alarm"] = 0
    if rv.get("skip_after_alarm"):
        # alarmin kendi penceresi icinde calan kiyas sinyali, alarmin isaret ettigi hareketin
        # parcasidir: alarmin etkisi varsa onu rakibe yazar. Bu sinyaller yarisa girmez.
        win = {}
        for s, r, ca, ce in zip(okev["s"], okev["row"], okev["ca"], okev["ce"]):
            win.setdefault((int(s), int(r)), []).append((int(ca), int(ce) + kmax))
        kept = [t for t in rows if not any(a < t[2] < b for a, b in win.get((int(t[0]), int(t[1])), ()))]
        info["n_after_alarm"] = len(rows) - len(kept)
        rows = kept
    out, last = [], {}
    for s, r, ca in rows:
        if (s, r) in last and ca + 1 < last[(s, r)]:
            continue
        last[(s, r)] = ca + 1 + kmax
        out.append((s, r, ca, ca + 1, r, np.nan, ""))
    return pd.DataFrame(out, columns=cols).astype({"s": int, "row": int, "ca": int, "ce": int, "day": int}), info


def placebo_frames(grid: Grid, ev: pd.DataFrame, k: int) -> dict[str, pd.DataFrame]:
    """Etkinin OLMAMASI gereken uc sahte olay kumesi (negatif kontrol). Gercek sonuca bakmaz.

    * ``pre``: ayni olaylar k bar geriye kaydirilir; "sonraki" pencere girise kadar olan k bardir
      (sinyal barini icerir). Alarm gelecegi ongoruyorsa burada etki olmaz; alarm fiyat
      hareketine tepki veriyorsa etki burada, yani alarmdan once gorunur.
    * ``symbol``: ayni anlar bir sonraki hisseye atanir. Etki cikarsa olculen sey hisseye ozgu
      degil, piyasa geneli bir harekettir.
    * ``day``: ayni hisse, ayni saat, bir onceki islem gunu. Etki cikarsa kontrol pencereleri
      gunun saatini ya da donemi dengeleyemiyordur.

    Sahte olayin penceresi gercek bir olaya degiyorsa atilir (``pre`` haric: o zaten olayin
    kendi oncesidir)."""
    cols = ["s", "row", "ca", "ce", "day", "direction", "reason"]
    ok = ev[ev["reason"] == ""][cols]
    out = {}
    pre = ok.assign(ca=ok["ca"] - k, ce=ok["ce"] - k)
    out["pre"] = pre[pre["ca"] - k >= 0]
    if len(ok):
        syms = np.unique(ok["s"].to_numpy())
        nxt = dict(zip(syms, np.roll(syms, -1)))
        other = ok.assign(s=ok["s"].map(nxt)) if len(syms) > 1 else ok.iloc[:0]
        frames = {"symbol": other}
        if not grid.p.daily:
            prev = ok[ok["row"] >= 1]
            frames["day"] = prev.assign(row=prev["row"] - 1, day=prev["day"] - 1)
        for name, f in frames.items():
            if len(f):
                inside = (f["ca"] - k >= 0) & (f["ce"] + k <= grid.C)
                f = f[inside.to_numpy()]
                clean = grid.clean(f["s"].to_numpy(), f["row"].to_numpy(), f["ca"].to_numpy(),
                                   f["ce"].to_numpy(), k) if len(f) else np.zeros(0, bool)
                f = f[clean]
            out[name] = f
    return out


def event_effects(grid: Grid, ev: pd.DataFrame, target: str, k: int, plan: dict) -> pd.DataFrame:
    """Her olay icin hedef degeri (effect) ve analiz disi kalma gerekcesi (reason).

    * car: CAR x yon. Yon bos ise NO_DIRECTION.
    * abs_car_vs_control: |CAR| - kontrol pencerelerindeki |CAR| ortalamasi.
    * parkinson_delta_vs_control: (sonraki - onceki oynaklik) - kontrol pencerelerindeki ayni
      farkin ortalamasi.
    """
    p, ctl = grid.p, plan["control"]
    rows_out = []
    ctl_day, ctl_val = [], []          # kontrol pencerelerinin kendi gunlerine yazilan katkilari
    L, need, nn = ctl["lookback_days"], ctl["min_controls"], ctl["n_nearest"]
    for s, row, ca, ce, day, direction, reason in zip(ev["s"], ev["row"], ev["ca"], ev["ce"],
                                                     ev["day"], ev["direction"], ev["reason"]):
        eff, n_ctl, level = np.nan, 0, np.nan
        if not reason:
            one = np.array([row])
            if ce + k > p.bars_on(row):
                # yarim gunde pencere erken kapanisi asiyorsa veri hic gelmeyecektir
                half = p.bars_on(row) < grid.C
                reason = "PENDING" if (not half and _pending(p, row, ce, k)) else "SESSION_END"
            elif target == "car":
                v = grid.car(s, one, np.array([ce]), k)[0]
                if not np.isfinite(v):
                    reason = "PENDING" if _pending(p, row, ce, k) else (
                        "NO_BENCHMARK" if not grid.has_bench else
                        "NO_ESTIMATION" if grid.no_estimate(s, row, ce) else "DATA_GAP")
                elif direction not in (1, -1):
                    reason = "NO_DIRECTION"
                else:
                    eff = v * direction
            else:
                pre, post = grid.vol_pair(s, one, np.array([ca]), np.array([ce]), k)
                own_car = grid.car(s, one, np.array([ce]), k)[0] if target == "abs_car_vs_control" else 0.0
                if not np.isfinite(post[0]) or not np.isfinite(own_car):
                    reason = "PENDING" if _pending(p, row, ce, k) else (
                        "NO_BENCHMARK" if target == "abs_car_vs_control" and not grid.has_bench
                        else "NO_ESTIMATION" if target == "abs_car_vs_control" and grid.no_estimate(s, row, ce)
                        else "DATA_GAP")
                elif target == "parkinson_delta_vs_control" and not np.isfinite(pre[0]):
                    reason = "NO_PRE_WINDOW"
                else:
                    # kontrol adaylari: ayni sembol, ayni saat, yalnizca gecmis
                    if ctl["match"] == "naive_trigger":
                        # kontrol: ayni sembolde, gecmis gunlerde, alarm calmamis ama benzer
                        # buyuklukte fiyat hareketi (basit tetik orani) yasanmis barlar
                        r_e = grid.ratio[s, row, ca] if ce > ca else np.nan
                        if p.daily or not np.isfinite(r_e) or r_e <= 0:
                            c_rows = np.zeros(0, int)
                            c_ca = c_ce = np.zeros(0, int)
                        else:
                            lo = max(0, row - L)
                            rr = grid.ratio[s, lo:row, :]
                            with np.errstate(invalid="ignore", divide="ignore"):
                                d_ = np.abs(np.log(rr / r_e))
                            ri, ci = np.nonzero(np.isfinite(d_) & (d_ <= np.log1p(ctl["caliper"])))
                            c_rows, c_ca = ri + lo, ci
                            c_ce = c_ca + (ce - ca)
                            trig_dist = d_[ri, ci]
                        keep = (c_ca - k >= 0) & (c_ce + k <= grid.C)
                        if len(c_rows):
                            trig_dist = trig_dist[keep]
                    elif p.daily:
                        sh = np.arange(1, L + 1)
                        c_rows, c_ca, c_ce = np.zeros(L, int), ca - sh, ce - sh
                        keep = c_ca - k >= 0
                    else:
                        c_rows = np.arange(max(0, row - L), row)
                        # tetik barina gore eslestirmede aday havuzu yakin saatleri de kapsar;
                        # ayni saatteki 20 pencere icinde benzer buyuklukte hareket bulunmaz
                        W = ctl["slot_window"] if ctl["match"] == "pre_vol_and_trigger_bar" else 0
                        off = np.arange(-W, W + 1)
                        c_rows = np.repeat(c_rows, len(off))
                        c_ca = ca + np.tile(off, len(c_rows) // len(off))
                        c_ce = c_ca + (ce - ca)
                        keep = (c_ca - k >= 0) & (c_ce + k <= grid.C)
                    c_rows, c_ca, c_ce = c_rows[keep], c_ca[keep], c_ce[keep]
                    if len(c_rows):
                        cpre, cpost = grid.vol_pair(s, c_rows, c_ca, c_ce, k)
                        ok = grid.clean(s, c_rows, c_ca, c_ce, k) & np.isfinite(cpost)
                        if target == "parkinson_delta_vs_control":
                            cval = cpost - cpre
                        else:
                            cval = np.abs(grid.car(s, c_rows, c_ce, k))
                        ok &= np.isfinite(cval)
                        if ctl["match"] == "naive_trigger":
                            if ok.sum() >= need:
                                order = np.argsort(np.where(ok, trig_dist, np.inf), kind="stable")[:nn]
                                sel = np.zeros(len(ok), bool)
                                sel[order] = True
                                ok &= sel
                        elif ctl["match"] != "time_of_day":
                            eps = 1e-12
                            dist = (np.log(cpre + eps) - np.log(pre[0] + eps)) ** 2
                            ok &= np.isfinite(cpre) & np.isfinite(pre[0])
                            if ctl["match"] == "pre_vol_and_trigger_bar" and ce > ca:
                                tr = grid.trigger_vol(s, one, np.array([ca]), np.array([ce]))[0]
                                ctr = grid.trigger_vol(s, c_rows, c_ca, c_ce)
                                dist = dist + (np.log(ctr + eps) - np.log(tr + eps)) ** 2
                                ok &= np.isfinite(ctr) & np.isfinite(tr)
                            if ok.sum() >= need:
                                order = np.argsort(np.where(ok, dist, np.inf), kind="stable")[:nn]
                                sel = np.zeros(len(ok), bool)
                                sel[order] = True
                                ok &= sel
                        n_ctl = int(ok.sum())
                    if n_ctl < need:
                        reason = "NO_CONTROL"
                    else:
                        cm = cval[ok].mean()
                        eff = ((post[0] - pre[0]) if target == "parkinson_delta_vs_control" else abs(own_car)) - cm
                        # goreli etki icin olagan duzey: kontrol pencerelerinde ayni olcunun
                        # ortalamasi (mutlak CAR ya da sonraki pencere oynakligi)
                        level = float(cpost[ok].mean()) if target == "parkinson_delta_vs_control" else float(cm)
                        # etki = olay degeri - kontrol ortalamasi. Kontrol ortalamasinin gurultusu,
                        # kontrol pencerelerinin ait oldugu gunlerden gelir ve ayni pencereyi
                        # kullanan butun olaylara ortaktir. Her pencerenin sapmasi kendi gunune
                        # yazilir (toplamlari sifirdir, etkiyi degistirmez).
                        ctl_day.append((c_ce if p.daily else c_rows)[ok])
                        ctl_val.append(-(cval[ok] - cm) / n_ctl)
        rows_out.append((eff, reason, n_ctl, day, level if not reason else np.nan))
    out = pd.DataFrame(rows_out, columns=["effect", "reason", "n_controls", "day", "control_level"], index=ev.index)
    out.attrs["control_day"] = np.concatenate(ctl_day) if ctl_day else np.zeros(0, int)
    out.attrs["control_value"] = np.concatenate(ctl_val) if ctl_val else np.zeros(0)
    return out


ORIGIN_LAGS = (0, -1, -2)
ORIGIN_HIGH, ORIGIN_LOW = 0.60, 0.55


def alarm_origin(grid: Grid, ev: pd.DataFrame, plan: dict, rng) -> dict:
    """Alarm teshisi: alarm, fiyatin o andaki hareketinden ne olcude tahmin edilebiliyor?

    Olcu: alarmin caldigi barin (ve bir, iki onceki barin) fiyat araligi / onceki barlarin ortalama
    araligi. Her alarm icin bu oranin, ayni hisselerin alarm olmayan butun barlari icindeki yuzdelik
    sirasi alinir; ortalamasi AUC'dir (0,5 = alarm fiyat hareketinden bagimsiz, 1 = alarm her zaman
    en hareketli barlarda). Yalnizca alarm aninda ve oncesinde bilinen fiyatlara bakar; alarm
    sonrasi sonuclara bakmaz, bu yuzden hipotez testini etkilemez.
    """
    from .stats import cluster_boot_t
    out = {"method": "bootstrap_t", "feature": "range_ratio", "lookback_bars": plan["control"]["trigger_lookback_bars"],
           "lags": [], "verdict": "not_run", "best_lag": None}
    okev = ev[ev["reason"] == ""]
    if grid.p.daily or len(okev) < 20:
        return out
    s, row, ca = (okev[c].to_numpy(int) for c in ("s", "row", "ca"))
    day = okev["day"].to_numpy()
    syms = np.unique(s)
    pool = np.array(grid.ratio[syms], float)
    pos = np.searchsorted(syms, s)
    inf = plan["inference"]
    best = None
    for lag in ORIGIN_LAGS:
        c = ca + lag
        ok = c >= 0
        v = np.full(len(s), np.nan)
        v[ok] = grid.ratio[s[ok], row[ok], c[ok]]
        ok &= np.isfinite(v)
        mask = np.isfinite(pool)
        mask[pos[ok], row[ok], c[ok]] = False               # alarmlarin kendi barlari havuzdan cikar
        ref = np.sort(pool[mask])
        if ok.sum() < 20 or len(ref) < 100:
            out["lags"].append({"lag": lag, "n": int(ok.sum()), "auc": None, "ci": None, "p_high": None,
                                "top5_share": None, "comparable_share": None})
            continue
        lo = np.searchsorted(ref, v[ok], "left")
        hi = np.searchsorted(ref, v[ok], "right")
        u = (lo + hi) / 2 / len(ref)
        r = cluster_boot_t(u - ORIGIN_HIGH, day[ok], n_resamples=inf["n_resamples"], block_days=inf["block_days"],
                           rng=rng, direction="positive")
        ci = [r["ci"][0] + ORIGIN_HIGH, r["ci"][1] + ORIGIN_HIGH] if r["ci"] else None
        row_ = {"lag": lag, "n": int(ok.sum()), "auc": float(u.mean()), "ci": ci, "p_high": r["p"],
                "top5_share": float((u >= 0.95).mean()), "comparable_share": float((u < 0.99).mean())}
        out["lags"].append(row_)
        if best is None or row_["auc"] > best["auc"]:
            best = row_
    if best is None:
        return out
    out["best_lag"] = best["lag"]
    m = len([x for x in out["lags"] if x["auc"] is not None])
    if any(x["p_high"] is not None and x["p_high"] * m <= 0.05 for x in out["lags"]):
        out["verdict"] = "price_derived"
    elif best["auc"] < ORIGIN_LOW:
        out["verdict"] = "not_detected"
    else:
        out["verdict"] = "unclear"
    return out
