"""Zaman kurallari: giris bari, esit damga, seans siniri, bekleyen ve eksik pencereler, sizinti."""

import numpy as np
import pandas as pd
import pytest

from svk.contracts import validate_plan
from svk.event import Grid, drop_overlaps, event_effects
from svk.io import load_prices, load_signals, locate
from svk.synth import make_world, write_csv

from conftest import base_plan


@pytest.fixture
def world(tmp_path):
    plan = validate_plan(base_plan())
    panel, sig, _ = make_world(plan, {"n_days": 3, "n_symbols": 2, "event_rate": 0.0}, 3)
    sp, pp = write_csv(panel, sig, plan, tmp_path, "event")
    return plan, tmp_path, pp


def _loc(plan, tmp, pp, rows, drop=None):
    ev = tmp / "ev.csv"
    pd.DataFrame(rows, columns=["timestamp", "symbol", "event_type", "direction", "event_id"]).to_csv(ev, index=False)
    if drop is not None:
        df = pd.read_csv(pp)
        df[~drop(df)].to_csv(pp, index=False)
    panel, _ = load_prices(pp, plan)
    sig, _ = load_signals(ev, plan)
    return panel, locate(sig, panel, plan)


def test_entry_is_first_full_bar_strictly_after_signal(world):
    plan, tmp, pp = world
    d = "2026-01-06T"
    panel, loc = _loc(plan, tmp, pp, [
        (d + "10:02:00+03:00", "S01", "anomaly", "", "a"),      # 10.00-10.05 bari alarmi icerir
        (d + "10:05:00+03:00", "S01", "anomaly", "", "b"),      # esit damga: 10.05 bari giris sayilmaz
        (d + "09:30:00+03:00", "S01", "anomaly", "", "c"),      # seans oncesi: giris ilk bar, on pencere yok
        (d + "17:57:00+03:00", "S01", "anomaly", "", "d"),      # son barin icinde: seans disi
        (d + "18:30:00+03:00", "S01", "anomaly", "", "e"),      # kapanistan sonra
        ("2026-01-10T11:00:00+03:00", "S01", "anomaly", "", "f"),  # islem gunu degil
        (d + "11:00:00+03:00", "ZZZ", "anomaly", "", "g")])     # fiyati olmayan sembol
    r = loc.set_index("id")
    assert (r.loc["a", "ca"], r.loc["a", "ce"]) == (0, 1)
    assert (r.loc["b", "ca"], r.loc["b", "ce"]) == (1, 2)
    assert (r.loc["c", "ca"], r.loc["c", "ce"]) == (0, 0)
    assert r.loc["d", "reason"] == "OUT_OF_SESSION"
    assert r.loc["e", "reason"] == "OUT_OF_SESSION"
    assert r.loc["f", "reason"] == "NO_PRICE_DAY"
    assert r.loc["g", "reason"] == "NO_PRICE_SYMBOL"
    # 30 dakikalik hedef = 6 bar: 10.05 ile 10.35 arasi; on pencere 10.02 alarminda yok
    g = Grid(panel, plan)
    g.mark_events(loc, 6)
    eff = event_effects(g, loc[loc["id"].isin(["a", "c"])], "parkinson_delta_vs_control", 6, plan)
    assert set(eff["reason"]) == {"NO_PRE_WINDOW"}


def test_available_at_moves_entry_and_is_counted(world):
    plan, tmp, pp = world
    ev = tmp / "ev.csv"
    pd.DataFrame([("2026-01-06T10:02:00+03:00", "2026-01-06T10:21:00+03:00", "S01", "anomaly")],
                 columns=["timestamp", "available_at", "symbol", "event_type"]).to_csv(ev, index=False)
    panel, _ = load_prices(pp, plan)
    sig, q = load_signals(ev, plan)
    loc = locate(sig, panel, plan)
    assert q["shifted_by_available_at"] == 1
    assert (loc["ca"].iloc[0], loc["ce"].iloc[0]) == (0, 5)      # 10.21'den sonraki ilk tam bar 10.25


def test_pending_is_not_a_gap_and_gap_is_not_pending(world):
    plan, tmp, pp = world
    last = "2026-01-07T"
    rows = [(last + "17:40:00+03:00", "S01", "anomaly", 1, "late"),
            ("2026-01-06T12:02:00+03:00", "S01", "anomaly", 1, "gap")]
    # son gunun 17.30 sonrasi henuz yok; 6 Ocak 12.10 bari eksik
    panel, loc = _loc(plan, tmp, pp, rows, drop=lambda df: (
        (df["timestamp"] >= last + "17:50") | ((df["symbol"] == "S01") & df["timestamp"].str.startswith("2026-01-06T12:10"))))
    car_plan = validate_plan(base_plan(hypotheses=[{"id": "H1", "event_type": "anomaly", "target": "car",
                                                    "horizons": [3], "primary": 3, "direction": "positive", "family": "A"}]))
    eff = event_effects(Grid(panel, car_plan), loc, "car", 3, car_plan).join(loc["id"]).set_index("id")
    assert eff.loc["late", "reason"] == "PENDING"
    assert eff.loc["gap", "reason"] == "DATA_GAP"


def test_window_never_crosses_session_end(world):
    plan, tmp, pp = world
    panel, loc = _loc(plan, tmp, pp, [("2026-01-06T17:32:00+03:00", "S01", "anomaly", 1, "x")])
    g = Grid(panel, plan)
    g.mark_events(loc, 12)
    eff = event_effects(g, loc, "parkinson_delta_vs_control", 12, plan)
    assert eff["reason"].iloc[0] == "SESSION_END"


def test_overlap_keeps_first(world):
    plan, tmp, pp = world
    d = "2026-01-06T"
    _, loc = _loc(plan, tmp, pp, [(d + "11:02:00+03:00", "S01", "anomaly", "", "a"),
                                 (d + "11:20:00+03:00", "S01", "anomaly", "", "b"),
                                 (d + "11:20:00+03:00", "S02", "anomaly", "", "c"),
                                 (d + "13:00:00+03:00", "S01", "anomaly", "", "d")])
    out = drop_overlaps(loc, 6).set_index("id")["reason"]
    assert out.to_dict() == {"a": "", "b": "OVERLAP", "c": "", "d": ""}


def test_daily_same_close_flags_signal_after_close(tmp_path):
    """Kabul 04: giristen sonra kaydedilmis kayit analiz disinda kalir, sayilir, raporda gorunur."""
    from svk.cli import main
    plan = base_plan(signal_kind="score", bar_minutes=1440, entry={"rule": "same_close"},
                     hypotheses=[{"id": "H1", "target": "ic", "horizons": [1], "primary": 1,
                                  "direction": "positive", "family": "A", "min_days": 5}])
    plan.pop("benchmark_symbol")
    vp = validate_plan(plan)
    panel, sig, _ = make_world(vp, {"kind": "score", "n_symbols": 8, "n_days": 12}, 4)
    sp, pp = write_csv(panel, sig, vp, tmp_path, "score")
    df = pd.read_csv(sp)
    late = df["timestamp"].str.startswith("2026-01-07") & (df["symbol"] == "S01")
    df.loc[late, "timestamp"] = "2026-01-07T18:20:00+03:00"      # kapanis 18.00, kayit 18.20
    df.to_csv(sp, index=False)
    p, _ = load_prices(pp, vp)
    s, _ = load_signals(sp, vp)
    loc = locate(s, p, vp)
    assert (loc["reason"] == "LEAK_AFTER_ENTRY").sum() == 1
    import json
    (tmp_path / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    assert main(["lock", "--plan", str(tmp_path / "plan.json"), "--out", str(tmp_path / "locks")]) == 0
    assert main(["run", "--lock", str(tmp_path / "locks" / "t1.lock"), "--signals", str(sp), "--prices", str(pp),
                 "--out", str(tmp_path / "r.html"), "--json", str(tmp_path / "r.json")]) == 0
    res = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    assert res["flow"]["excluded_at_location"]["LEAK_AFTER_ENTRY"] == 1
    html = (tmp_path / "r.html").read_text(encoding="utf-8")
    assert "giriş fiyatından sonra kullanılabilir olan 1 kayıt analiz dışında bırakıldı" in html
    # ayni gunun ic degeri, gec kayit olmadan hesaplananla ayni sayida hisse kullanmaz
    assert res["members"][0]["n_days"] >= 5


def test_quality_counts(world):
    plan, tmp, pp = world
    df = pd.read_csv(pp)
    dup = df.iloc[[0]]
    naive = df.iloc[[2]].assign(timestamp="2026-01-05T10:10:00", symbol="NEW")
    off = df.iloc[[3]].assign(timestamp="2026-01-05T10:07:00+03:00")
    df.loc[1, "high"] = 1.0                                     # yuksek, acilis ve kapanisin altinda
    pd.concat([df, dup, naive, off]).to_csv(pp, index=False)
    _, q = load_prices(pp, plan)
    assert (q["duplicate_bars"], q["invalid_ohlc"]) == (1, 1)
    assert q["naive_timestamps"] == 1
    assert q["outside_session_grid"] == 1


def test_calendar_keeps_missing_day_as_gap_and_drops_off_calendar_bars(world):
    """Takvim dosyasi: fiyati olmayan islem gunu izgarada bos gun olarak kalir; takvimde olmayan
    gunun barlari atilir. Takvimsiz okumada eksik gun fark edilmez."""
    plan, tmp, _ = world
    panel, sig, _ = make_world(plan, {"n_days": 8, "n_symbols": 2, "event_rate": 0.0}, 3)
    _, pp = write_csv(panel, sig, plan, tmp / "uzun", "event")
    df = pd.read_csv(pp)
    day = df["timestamp"].str[:10]
    days = sorted(day.unique())
    missing, extra = days[3], days[5]
    df[day != missing].to_csv(pp, index=False)
    cal = tmp / "takvim.csv"
    pd.DataFrame({"date": [d for d in days if d != extra]}).to_csv(cal, index=False)
    p0, q0 = load_prices(pp, plan)
    p1, q1 = load_prices(pp, plan, cal)
    assert len(p0.days) == len(days) - 1 and "calendar_days" not in q0
    assert q1["calendar_days"] == len(days) - 1 and q1["calendar_days_without_prices"] == 1
    assert q1["off_calendar_bars"] == int((day == extra).sum())
    i = list(p1.days.astype(str)).index(missing)
    assert np.isnan(p1.c[:, i, :]).all() and extra not in set(p1.days.astype(str))
