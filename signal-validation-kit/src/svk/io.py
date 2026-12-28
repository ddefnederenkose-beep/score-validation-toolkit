"""Dosya okuma, sema ve kalite denetimi, bar izgarasi (Panel) ve sinyal zamaninin bara eslenmesi.

Zaman kurallari:

* Fiyat zaman damgasi barin baslangicidir. Gunluk barda damga bir tarihtir.
* Giris, sinyalin kullanilabilir oldugu andan *kesinlikle sonra* baslayan ilk tam bardir.
  Kullanilabilirlik = max(timestamp, available_at) + plan.entry.delay_seconds.
* Gun ici pencereler seans sinirini asmaz. Ileri ya da geri doldurma yoktur.
* Saat dilimi icermeyen damgalar planin saat diliminde sayilir ve sayisi raporlanir.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

PRICE_COLS = ["timestamp", "symbol", "open", "high", "low", "close", "volume"]
SCORE_COLS = ["timestamp", "symbol", "value"]
EVENT_COLS = ["timestamp", "symbol", "event_type"]


class InputError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _hm(s: str) -> int:
    hh, mm = (int(x) for x in s.split(":"))
    return hh * 60 + mm


def _read_csv(path: str | Path, required: list[str], what: str) -> pd.DataFrame:
    try:
        df = pd.read_csv(path, dtype=str, encoding="utf-8", keep_default_na=False)
    except UnicodeDecodeError as e:
        raise InputError("ENCODING", f"{what}: dosya UTF-8 degil") from e
    df.columns = [c.strip().lower() for c in df.columns]
    miss = [c for c in required if c not in df.columns]
    if miss:
        raise InputError("MISSING_COLUMNS", f"{what}: eksik sutun(lar): {miss}")
    return df


def _local(ts: pd.Series, tz: str) -> tuple[pd.Series, int, int]:
    """Yerel saate cevrilmis damgalar, saat dilimsiz satir sayisi, okunamayan satir sayisi."""
    s = ts.str.strip()
    has_tz = s.str.contains(r"(?:Z|[+-]\d{2}:?\d{2})$", regex=True)
    aware = pd.to_datetime(s.where(has_tz), utc=True, errors="coerce", format="ISO8601")
    naive = pd.to_datetime(s.where(~has_tz), errors="coerce", format="ISO8601")
    naive = naive.dt.tz_localize(tz, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")
    out = aware.fillna(naive).dt.tz_convert(tz)
    return out, int((~has_tz & out.notna()).sum()), int(out.isna().sum())


@dataclass
class Panel:
    """Fiyat izgarasi. Diziler (sembol, satir, sutun) bicimindedir; bir pencere tek satirin icinde
    kalir. Gun ici veride satir = gun, sutun = seans ici bar. Gunluk veride tek satir vardir ve
    sutun = gun."""

    symbols: list[str]
    days: np.ndarray            # datetime64[D], yerel islem gunleri
    bar_minutes: int
    open_min: int
    close_min: int
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray
    last_bar_end: pd.Timestamp | None = None
    tz: str = "UTC"
    sidx: dict = field(default_factory=dict)
    v: np.ndarray | None = None          # hacim; yalnizca hacim kosullu kiyas kurali kullanir
    day_bars: np.ndarray | None = None   # gun ici: o gunun seansindaki bar sayisi (yarim gunlerde kisa)

    def __post_init__(self):
        self.sidx = {s: i for i, s in enumerate(self.symbols)}

    @property
    def daily(self) -> bool:
        return self.bar_minutes == 1440

    def bars_on(self, row):
        """Gun ici veride verilen gun(ler)in seansindaki bar sayisi."""
        if self.day_bars is None or self.daily:
            return np.full(np.shape(row), self.c.shape[2]) if np.ndim(row) else self.c.shape[2]
        return self.day_bars[row]

    @property
    def bars_per_day(self) -> int:
        return 1 if self.daily else (self.close_min - self.open_min) // self.bar_minutes

    def day_of(self, row: int, col: int) -> int:
        return col if self.daily else row


def panel_from_arrays(symbols, days, plan, o, h, l, c, v=None) -> Panel:
    """(sembol, gun, bar) dizilerinden Panel. Sentetik uretici dosyaya yazmadan bunu kullanir."""
    bm = plan["bar_minutes"]
    om, cm = _hm(plan["session"]["open"]), _hm(plan["session"]["close"])
    if bm == 1440:
        o, h, l, c = (np.ascontiguousarray(np.swapaxes(x, 1, 2)) for x in (o, h, l, c))
        v = None if v is None else np.ascontiguousarray(np.swapaxes(v, 1, 2))
    days = np.asarray(days, dtype="datetime64[D]")
    end = pd.Timestamp(days[-1]).tz_localize(plan["timezone"]) + pd.Timedelta(minutes=cm)
    return Panel(list(symbols), days, bm, om, cm, o, h, l, c, end, plan["timezone"], v=v)


def load_calendar(path: str | Path, with_close: bool = False):
    """Islem takvimi: ``date`` sutunlu CSV, her satir bir islem gunu. Istege bagli ``close``
    sutunu (SS:DD, yerel saat) o gunun seansinin erken bittigi saati verir (yarim gun); bos
    birakilan gunlerde plandaki seans kapanisi gecerlidir.

    ``with_close`` ise (gunler, {gun: kapanis dakikasi}) dondurur."""
    df = _read_csv(path, ["date"], "takvim")
    d = pd.to_datetime(df["date"].str.strip(), errors="coerce", format="ISO8601")
    if d.isna().any() or d.empty:
        raise InputError("BAD_CALENDAR", "takvim: okunamayan ya da bos tarih")
    d = d.dt.normalize()
    days = np.array(sorted(d.unique()), dtype="datetime64[D]")
    if not with_close:
        return days
    close = {}
    if "close" in df.columns:
        if d.duplicated().any():
            raise InputError("BAD_CALENDAR", "takvim: ayni tarih birden cok satirda")
        for day, txt in zip(d, df["close"].str.strip()):
            if not txt:
                continue
            try:
                hh, mm = (int(x) for x in txt.split(":"))
                if not (0 <= hh < 24 and 0 <= mm < 60):
                    raise ValueError
            except ValueError as e:
                raise InputError("BAD_CALENDAR", f"takvim: close SS:DD olmali, okunan: {txt!r}") from e
            close[np.datetime64(day, "D")] = hh * 60 + mm
    return days, close


def load_prices(path: str | Path, plan: dict, calendar: str | Path | None = None) -> tuple[Panel, dict]:
    """Fiyat dosyasini okur; (Panel, kalite sayaclari) dondurur.

    Takvim verilirse izgaranin gunleri fiyat dosyasindan degil takvimden gelir: takvimde olup
    fiyati olmayan gun bos gun olarak izgarada kalir (pencereler ustunden atlayamaz), takvimde
    olmayan gunun barlari atilir. Ikisi de sayilir."""
    df = _read_csv(path, PRICE_COLS, "fiyat")
    q = {"rows_in": len(df)}
    tz, bm = plan["timezone"], plan["bar_minutes"]
    om, cm = _hm(plan["session"]["open"]), _hm(plan["session"]["close"])
    ts, q["naive_timestamps"], q["bad_timestamps"] = _local(df["timestamp"], tz)
    df = df.assign(ts=ts, symbol=df["symbol"].str.strip())
    for col in ("open", "high", "low", "close"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    # hacim yalnizca hacim kosullu kiyas kuralinda kullanilir; okunamayan ya da negatif deger
    # barin fiyatini gecersiz kilmaz, o barin hacmi "yok" sayilir
    vol = pd.to_numeric(df["volume"], errors="coerce")
    df["volume"] = vol.where(vol >= 0)
    q["missing_volume"] = int(df["volume"].isna().sum())
    df = df[df["ts"].notna()]
    dup = df.duplicated(["ts", "symbol"], keep="first")
    q["duplicate_bars"] = int(dup.sum())
    df = df[~dup]
    px = df[["open", "high", "low", "close"]]
    bad = (px.isna().any(axis=1) | (px <= 0).any(axis=1) | (df["high"] < df["low"])
           | (df["high"] < df[["open", "close"]].max(axis=1))
           | (df["low"] > df[["open", "close"]].min(axis=1)))
    q["invalid_ohlc"] = int(bad.sum())
    df = df[~bad]
    if plan.get("data_cutoff"):
        cut = pd.Timestamp(plan["data_cutoff"])
        cut = cut.tz_localize(tz) if cut.tzinfo is None else cut.tz_convert(tz)
        after = df["ts"] > cut
        q["after_cutoff"] = int(after.sum())
        df = df[~after]
    minute = df["ts"].dt.hour * 60 + df["ts"].dt.minute
    day = df["ts"].dt.tz_localize(None).dt.normalize()
    if bm == 1440:
        slot = pd.Series(0, index=df.index)
        ok = pd.Series(True, index=df.index)
    else:
        rel = minute - om
        ok = (rel >= 0) & (minute < cm) & (rel % bm == 0) & (df["ts"].dt.second == 0)
        slot = rel // bm
    q["outside_session_grid"] = int((~ok).sum())
    df, day, slot = df[ok], day[ok], slot[ok]
    if df.empty:
        raise InputError("NO_VALID_BARS", "fiyat: gecerli bar kalmadi")
    q["rows_used"] = len(df)
    symbols = sorted(df["symbol"].unique())
    days = np.array(sorted(day.unique()), dtype="datetime64[D]")
    early = {}
    if calendar is not None:
        cal, early = load_calendar(calendar, with_close=True)
        dd = day.to_numpy().astype("datetime64[D]")
        on = np.isin(dd, cal)
        q["off_calendar_bars"] = int((~on).sum())
        cal = cal[(cal >= days[0]) & (cal <= days[-1])]
        q["calendar_days"] = int(len(cal))
        q["calendar_days_without_prices"] = int((~np.isin(cal, days)).sum())
        df, day, slot = df[on], day[on], slot[on]
        if df.empty or not len(cal):
            raise InputError("NO_VALID_BARS", "fiyat: takvim gunlerinde gecerli bar yok")
        q["rows_used"] = len(df)
        days = cal
    B = 1 if bm == 1440 else (cm - om) // bm
    day_bars = None
    if early and bm != 1440:
        # yarim gun: o gunun seansi erken biter; sonrasina ait barlar atilir ve sayilir
        day_bars = np.full(len(days), B)
        for dday, cmin in early.items():
            i = np.searchsorted(days, dday)
            if i < len(days) and days[i] == dday:
                if cmin > cm or cmin <= om or (cmin - om) % bm:
                    raise InputError("BAD_CALENDAR", f"takvim: {dday} icin close, plandaki seansin icinde ve "
                                                     "bar izgarasina oturan bir saat olmali")
                day_bars[i] = (cmin - om) // bm
        di_ = np.searchsorted(days, day.to_numpy().astype("datetime64[D]"))
        late = slot.to_numpy() >= day_bars[di_]
        q["half_days"] = int((day_bars < B).sum())
        q["after_early_close_bars"] = int(late.sum())
        df, day, slot = df[~late], day[~late], slot[~late]
        if df.empty:
            raise InputError("NO_VALID_BARS", "fiyat: gecerli bar kalmadi")
        q["rows_used"] = len(df)
    si = df["symbol"].map({s: i for i, s in enumerate(symbols)}).to_numpy()
    di = np.searchsorted(days, day.to_numpy().astype("datetime64[D]"))
    arrs = []
    for col in ("open", "high", "low", "close", "volume"):
        a = np.full((len(symbols), len(days), B), np.nan)
        a[si, di, slot.to_numpy()] = df[col].to_numpy()
        arrs.append(a)
    q["symbols"], q["days"], q["bars_per_day"] = len(symbols), len(days), B
    q["grid_coverage"] = float(np.isfinite(arrs[3]).mean())
    q["first_bar"] = str(df["ts"].min())
    q["last_bar"] = str(df["ts"].max())
    panel = panel_from_arrays(symbols, days, plan, *arrs)
    panel.day_bars = day_bars
    last = df["ts"].max()
    panel.last_bar_end = (last.normalize() + pd.Timedelta(minutes=cm) if bm == 1440
                          else last + pd.Timedelta(minutes=bm))
    return panel, q


def load_signals(path: str | Path, plan: dict) -> tuple[pd.DataFrame, dict]:
    """Sinyal dosyasini okur. Sutunlar: ts, avail (yerel saat), symbol ve tur alanlari."""
    kind = plan["signal_kind"]
    df = _read_csv(path, EVENT_COLS if kind == "event" else SCORE_COLS, "sinyal")
    q = {"rows_in": len(df)}
    tz = plan["timezone"]
    ts, q["naive_timestamps"], q["bad_timestamps"] = _local(df["timestamp"], tz)
    out = pd.DataFrame({"ts": ts, "symbol": df["symbol"].str.strip()})
    if "available_at" in df.columns and (df["available_at"].str.strip() != "").any():
        av, _, _ = _local(df["available_at"].where(df["available_at"].str.strip() != "",
                                                   df["timestamp"]), tz)
        q["available_before_timestamp"] = int((av < ts).sum())
        q["shifted_by_available_at"] = int((av > ts).sum())
        out["avail"] = av.where(av >= ts, ts)
    else:
        out["avail"] = ts
    if kind == "event":
        out["event_type"] = df["event_type"].str.strip()
        d = pd.to_numeric(df["direction"], errors="coerce") if "direction" in df.columns else np.nan
        out["direction"] = d
        q["bad_direction"] = int((pd.Series(d).notna() & ~pd.Series(d).isin([1, -1])).sum()) \
            if "direction" in df.columns else 0
        out["id"] = df["event_id"] if "event_id" in df.columns else df.index.astype(str)
        # onem derecesi: yalnizca betimleyici dokumde kullanilir, hicbir teste girmez
        out["severity"] = df["severity"].str.strip() if "severity" in df.columns else ""
        key = ["ts", "symbol", "event_type"]
    else:
        out["value"] = pd.to_numeric(df["value"], errors="coerce")
        out["signal_id"] = df["signal_id"].str.strip() if "signal_id" in df.columns else ""
        q["non_numeric_value"] = int(out["value"].isna().sum())
        key = ["ts", "symbol", "signal_id"]
    out = out[out["ts"].notna()]
    if kind == "score":
        out = out[out["value"].notna()]
    dup = out.duplicated(key, keep="first")
    q["duplicate_rows"] = int(dup.sum())
    if "id" in out and out["id"].duplicated().any():
        q["duplicate_ids"] = int(out["id"].duplicated().sum())
    out = out[~dup]
    if plan.get("universe"):
        inu = out["symbol"].isin(plan["universe"])
        q["outside_universe"] = int((~inu).sum())
        out = out[inu]
    q["rows_valid"] = len(out)
    q["n_symbols"] = int(out["symbol"].nunique())
    q["first_signal"] = str(out["ts"].min()) if len(out) else None
    q["last_signal"] = str(out["ts"].max()) if len(out) else None
    q["n_days"] = int(out["ts"].dt.tz_localize(None).dt.normalize().nunique()) if len(out) else 0
    if kind == "event":
        q["by_type"] = {str(k): int(v) for k, v in out["event_type"].value_counts().items()}
        q["with_direction"] = int(out["direction"].isin([1, -1]).sum())
        if (out["severity"] != "").any():
            q["by_severity"] = {str(k) or "(boş)": int(v) for k, v in out["severity"].value_counts().items()}
    else:
        q["by_type"] = {str(k) or "(adsız)": int(v) for k, v in out["signal_id"].value_counts().items()}
    return out.sort_values(["ts", "symbol"]).reset_index(drop=True), q


def locate(sig: pd.DataFrame, panel: Panel, plan: dict) -> pd.DataFrame:
    """Her sinyal satirina izgara konumu ekler: s (sembol), row, ca (sinyali iceren bar), ce
    (giris bari), day (kumeleme gunu) ve reason (bos degilse satir analiz disidir)."""
    n = len(sig)
    delay = pd.Timedelta(seconds=plan["entry"]["delay_seconds"])
    eff = sig["avail"] + delay
    raw = sig["ts"]
    s = sig["symbol"].map(panel.sidx).fillna(-1).astype(int).to_numpy()
    reason = np.array([""] * n, dtype=object)
    reason[s < 0] = "NO_PRICE_SYMBOL"

    def parts(t):
        d = t.dt.tz_localize(None).dt.normalize().to_numpy().astype("datetime64[D]")
        sec = (t.dt.hour * 3600 + t.dt.minute * 60 + t.dt.second).to_numpy() \
            + t.dt.microsecond.to_numpy() / 1e6
        return d, sec

    d_raw, sec_raw = parts(raw)
    d_eff, sec_eff = parts(eff)
    D = len(panel.days)
    o_s, c_s = panel.open_min * 60, panel.close_min * 60
    row = np.zeros(n, int)
    ca = np.zeros(n, int)
    ce = np.zeros(n, int)
    if panel.daily:
        i_eff = np.searchsorted(panel.days, d_eff)             # ilk gun >= d_eff
        on_day = (i_eff < D) & (panel.days[np.minimum(i_eff, D - 1)] == d_eff)
        if plan["entry"]["rule"] == "same_close":
            # giris = sinyal gununun kapanisi; sinyal kapanistan sonra kullanilabilir olduysa sizinti
            leak = on_day & (sec_eff >= c_s)
            reason[(reason == "") & ~on_day] = "NO_PRICE_DAY"
            reason[(reason == "") & leak] = "LEAK_AFTER_ENTRY"
            ce = i_eff + 1
            ca = i_eff + 1
        else:
            ce = np.where(on_day & (sec_eff < o_s), i_eff, np.where(on_day, i_eff + 1, i_eff))
            i_raw = np.searchsorted(panel.days, d_raw)
            in_bar = (i_raw < D) & (panel.days[np.minimum(i_raw, D - 1)] == d_raw) \
                & (sec_raw >= o_s) & (sec_raw < c_s)
            ca = np.where(in_bar, i_raw, ce)
        day = ce.copy()
    else:
        B, bs = panel.bars_per_day, panel.bar_minutes * 60
        i_eff = np.searchsorted(panel.days, d_eff)
        on_day = (i_eff < D) & (panel.days[np.minimum(i_eff, D - 1)] == d_eff)
        reason[(reason == "") & ~on_day] = "NO_PRICE_DAY"
        row = np.minimum(i_eff, D - 1)
        ce = np.where(sec_eff < o_s, 0, np.floor((sec_eff - o_s) / bs).astype(int) + 1)
        reason[(reason == "") & (ce >= panel.bars_on(row))] = "OUT_OF_SESSION"
        same = d_raw == d_eff
        car = np.floor((sec_raw - o_s) / bs).astype(int)
        ca = np.where(same & (sec_raw >= o_s) & (car < B), car, ce)
        ca = np.minimum(ca, ce)
        day = row.copy()
    out = sig.copy()
    out["s"], out["row"], out["ca"], out["ce"], out["day"], out["reason"] = s, row, ca, ce, day, reason
    return out
