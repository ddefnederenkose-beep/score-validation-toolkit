"""Matriks'in 28 Aralik 2026 yanitlarina gore eklenen ozellikler: 1 dakikalik bar, UTC damga,
goreli asgari etki, yarim gun, betimleyici dokumler, sabit esikli kiyas kurallari."""

import copy

import numpy as np
import pandas as pd
import pytest

from svk.contracts import PlanError, validate_plan
from svk.event import Grid, drop_overlaps, event_effects
from svk.io import load_prices, load_signals, locate
from svk.runner import analyze
from svk.synth import make_world, write_csv

BASE = {
    "schema_version": "0.1-taslak", "plan_id": "mx-test", "owner": "t", "timezone": "Europe/Istanbul",
    "signal_kind": "event", "bar_minutes": 1, "session": {"open": "10:00", "close": "18:00"},
    "benchmark_symbol": "XU100", "families": {"A": {"alpha": 0.05}, "B": {"alpha": 0.05}},
    "hypotheses": [
        {"id": "H1", "event_type": "composite", "target": "abs_car_vs_control", "horizons": [5, 15, 30],
         "primary": 5, "direction": "positive", "family": "A"},
        {"id": "H2", "event_type": "composite", "target": "car", "horizons": [5, 15, 30], "primary": 5,
         "direction": "positive", "family": "B"}],
}
WORLD = {"event_type": "composite", "n_days": 45, "n_symbols": 8, "event_rate": 1.5, "effect_bars": 30}


def _plan(**hyp1):
    p = copy.deepcopy(BASE)
    p["hypotheses"][0].update(hyp1)
    return validate_plan(p)


@pytest.fixture(scope="module")
def world():
    plan = _plan()
    panel, sig, _ = make_world(plan, {**WORLD, "vol_effect": 0.4}, 11)
    return plan, panel, sig


# --- 1 dakikalik bar, UTC damga, 30 dakikada tek olay -------------------------------------------

def test_one_minute_utc_file_equals_memory(tmp_path, world):
    plan, panel, sig = world
    sp, pp = write_csv(panel, sig, plan, tmp_path, "event")
    e = pd.read_csv(sp, dtype=str, keep_default_na=False)
    t = pd.to_datetime(e["timestamp"], format="ISO8601").dt.tz_convert("UTC")
    e["timestamp"] = t.map(lambda x: x.strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z")     # saniye alti, UTC
    e.to_csv(sp, index=False)
    b = pd.read_csv(pp, dtype=str)
    b["timestamp"] = pd.to_datetime(b["timestamp"], format="ISO8601").dt.tz_convert("UTC").map(
        lambda x: x.strftime("%Y-%m-%dT%H:%M:%S+00:00"))
    b.to_csv(pp, index=False)
    panel2, pq = load_prices(pp, plan)
    sig2, sq = load_signals(sp, plan)
    assert pq["outside_session_grid"] == 0 and pq["bad_timestamps"] == 0 and pq["naive_timestamps"] == 0
    assert sq["bad_timestamps"] == 0 and sq["naive_timestamps"] == 0 and len(sig2) == len(sig)
    key = lambda r: [(m["hypothesis"], m["horizon"], m["n"], m["effect"], m["p"]) for m in r["members"]]  # noqa: E731
    assert key(analyze(plan, panel, sig, light=True)) == key(analyze(plan, panel2, sig2, light=True))


def test_utc_timestamp_lands_on_istanbul_bar(world):
    plan, panel, _ = world
    day = str(panel.days[3])
    sig = pd.DataFrame({"ts": [pd.Timestamp(f"{day}T07:02:30.250Z").tz_convert("Europe/Istanbul")],
                        "symbol": ["S01"], "event_type": ["composite"], "direction": [1.0], "id": ["a"]})
    sig["avail"] = sig["ts"]
    loc = locate(sig, panel, plan)
    # 07:02:30 UTC = 10:02:30 Istanbul: sinyal bari 10:02 (2), giris 10:03 (3)
    assert (loc["row"][0], loc["ca"][0], loc["ce"][0], loc["reason"][0]) == (3, 2, 3, "")


def test_alarms_within_30_minutes_count_once(world):
    plan, panel, sig = world
    extra = sig.iloc[::2].copy()
    extra["ts"] = extra["ts"] + pd.Timedelta(minutes=29)
    extra["avail"], extra["id"] = extra["ts"], extra["id"] + "x"
    late = sig.iloc[::2].copy()
    late["ts"] = late["ts"] + pd.Timedelta(minutes=31)
    late["avail"], late["id"] = late["ts"], late["id"] + "y"
    allsig = pd.concat([sig, extra, late]).sort_values(["ts", "symbol"]).reset_index(drop=True)
    loc = drop_overlaps(locate(allsig, panel, plan), 30)
    kept = loc[loc["reason"] == ""].sort_values(["s", "row", "ce"])
    gaps = kept.groupby(["s", "row"])["ce"].diff().dropna()
    assert len(gaps) > 20 and gaps.min() >= 30
    dropped = set(loc.loc[loc["reason"] == "OVERLAP", "id"])
    assert dropped and all(i.endswith("x") for i in dropped)          # 29 dk sonrakiler atilir, 31 dk kalir


# --- goreli asgari etki ---------------------------------------------------------------------------

def _brute_abs_car(panel, plan, loc, k, kmax):
    """event.py'den bagimsiz, dogrudan dizilerden: her olay icin |CAR| ve kontrol ortalamasi."""
    bi = panel.sidx[plan["benchmark_symbol"]]
    C = panel.c.shape[2]
    busy = np.zeros(panel.c.shape, bool)
    for s, r, ca, ce in loc.loc[loc["s"] >= 0, ["s", "row", "ca", "ce"]].to_numpy():
        busy[s, r, ca:min(ce + kmax, C)] = True

    def car(s, r, ce):
        if ce + k > C:
            return np.nan
        tot = 0.0
        for j in range(ce, ce + k):
            for sym, sign in ((s, 1), (bi, -1)):
                base = panel.o[sym, r, j] if j == ce else panel.c[sym, r, j - 1]
                tot += sign * (panel.c[sym, r, j] / base - 1)
        return tot

    eff, lvl = [], []
    for s, r, ca, ce in loc.loc[loc["reason"] == "", ["s", "row", "ca", "ce"]].to_numpy():
        own = car(s, r, ce)
        ctl = []
        for rr in range(max(0, r - 20), r):
            if ca - k < 0 or ce + k > C or busy[s, rr, ca - k:ce + k].any():
                continue
            v = car(s, rr, ce)
            if np.isfinite(v):
                ctl.append(abs(v))
        if np.isfinite(own) and len(ctl) >= 5:
            eff.append(abs(own) - np.mean(ctl))
            lvl.append(np.mean(ctl))
    return np.array(eff), np.array(lvl)


def test_relative_effect_matches_brute_force(world):
    plan, panel, sig = world
    res = analyze(plan, panel, sig, light=True)
    loc = drop_overlaps(locate(sig, panel, plan), 30)
    for k in (5, 30):
        m = next(x for x in res["members"] if x["hypothesis"] == "H1" and x["horizon"] == k)
        eff, lvl = _brute_abs_car(panel, plan, loc, k, 30)
        assert m["n"] == len(eff)
        assert m["effect"] == pytest.approx(eff.mean(), rel=1e-9)
        assert m["control_level"] == pytest.approx(lvl.mean(), rel=1e-9)
        assert m["effect_rel"] == pytest.approx(eff.mean() / lvl.mean(), rel=1e-9)
    car = next(x for x in res["members"] if x["hypothesis"] == "H2")
    assert "effect_rel" not in car and "control_level" not in car


def test_relative_effect_recovers_embedded_size():
    """Gomulu oynaklik artisi yuzde 40 iken olculen goreli mutlak hareket artisi buna yakin,
    etki yokken sifira yakin olmali (hisseye ozgu oynaklik toplamin buyuk kismi)."""
    plan = _plan()
    w = {**WORLD, "n_days": 120, "n_symbols": 12, "sigma_mkt": 0.0}
    for ve, lo, hi in ((0.4, 0.30, 0.50), (0.0, -0.06, 0.06)):
        panel, sig, _ = make_world(plan, {**w, "vol_effect": ve}, 5)
        m = next(x for x in analyze(plan, panel, sig, light=True)["members"]
                 if x["hypothesis"] == "H1" and x["horizon"] == 30)
        assert lo < m["effect_rel"] < hi, (ve, m["effect_rel"])


def test_min_effect_rel_decides(world):
    _, panel, sig = world
    base = next(m for m in analyze(_plan(), panel, sig, light=True)["members"] if m["primary"] and m["hypothesis"] == "H1")
    assert base["decision"] == "reject" and 0.05 < base["effect_rel"] < 1
    lo = next(m for m in analyze(_plan(min_effect_rel=base["effect_rel"] * 0.99), panel, sig, light=True)["members"]
              if m["primary"] and m["hypothesis"] == "H1")
    hi = next(m for m in analyze(_plan(min_effect_rel=base["effect_rel"] * 1.01), panel, sig, light=True)["members"]
              if m["primary"] and m["hypothesis"] == "H1")
    assert lo["decision"] == "reject" and hi["decision"] == "reject_below_min_effect"
    assert (lo["p"], lo["effect"]) == (base["p"], base["effect"]) == (hi["p"], hi["effect"])   # hesap degismez


def test_min_effect_rel_validation():
    for bad in (0, -0.2, "0.2", True):
        with pytest.raises(PlanError):
            _plan(min_effect_rel=bad)
    p = copy.deepcopy(BASE)
    p["hypotheses"][1]["min_effect_rel"] = 0.2            # yonlu getiri hedefinde tanimsiz
    with pytest.raises(PlanError):
        validate_plan(p)
    p = copy.deepcopy(BASE)
    p["hypotheses"][0].update(versus="naive_trigger", min_effect_rel=0.2)
    with pytest.raises(PlanError):
        validate_plan(p)


# --- yarim gun seanslari --------------------------------------------------------------------------

def _half_day_files(tmp_path, world, half_idx=30, close="13:00"):
    plan, panel, sig = world
    day = pd.Timestamp(panel.days[half_idx])
    mk = lambda hm, i: (day + pd.Timedelta(hm)).tz_localize("Europe/Istanbul") + pd.Timedelta(seconds=i)  # noqa: E731
    extra = pd.DataFrame({"ts": [mk("12:50:10", 0), mk("12:56:10", 0), mk("13:10:00", 0)],
                          "symbol": ["S01", "S02", "S03"], "event_type": "composite", "direction": 1.0,
                          "id": ["h_ok", "h_end", "h_out"]})
    extra["avail"] = extra["ts"]
    keep = ~((sig["ts"].dt.tz_localize(None).dt.normalize() == day) & sig["symbol"].isin(["S01", "S02", "S03"]))
    allsig = pd.concat([sig[keep], extra]).sort_values(["ts", "symbol"]).reset_index(drop=True)
    sp, pp = write_csv(panel, allsig, plan, tmp_path, "event")
    cal = tmp_path / "takvim.csv"
    rows = [f"{d},{close if i == half_idx else ''}" for i, d in enumerate(panel.days)]
    cal.write_text("date,close\n" + "\n".join(rows) + "\n", encoding="utf-8")
    return plan, sp, pp, cal, day


def test_half_day_from_calendar(tmp_path, world):
    plan, sp, pp, cal, day = _half_day_files(tmp_path, world)
    panel, q = load_prices(pp, plan, cal)
    S, B = len(panel.symbols), 480
    assert q["half_days"] == 1 and q["after_early_close_bars"] == S * (B - 180)
    assert panel.day_bars[30] == 180 and (np.delete(panel.day_bars, 30) == B).all()
    assert np.isnan(panel.c[:, 30, 180:]).all() and np.isfinite(panel.c[:, 30, :180]).all()
    sig, _ = load_signals(sp, plan)
    loc = locate(sig, panel, plan).set_index("id")
    assert loc.loc["h_out", "reason"] == "OUT_OF_SESSION" and loc.loc["h_ok", "reason"] == ""
    grid = Grid(panel, plan)
    ev = drop_overlaps(locate(sig, panel, plan), 30)
    grid.mark_events(ev, 30)
    eff = event_effects(grid, ev, "car", 5, plan).set_index(ev["id"])
    assert eff.loc["h_ok", "reason"] == "" and np.isfinite(eff.loc["h_ok", "effect"])     # 12:51-12:56
    assert eff.loc["h_end", "reason"] == "SESSION_END"                                    # 12:57-13:02 kapanisi asar
    assert eff.loc["h_out", "reason"] == "OUT_OF_SESSION"


def test_half_day_bars_are_not_used_as_controls(tmp_path, world):
    """Yarim gunun kapanis sonrasi saatleri, sonraki gunlerin kontrol penceresi olamaz; takvim
    saati verilmis olmasi ile o barlarin dosyadan elle silinmesi ayni sonucu verir."""
    plan, sp, pp, cal, day = _half_day_files(tmp_path, world)
    panel, _ = load_prices(pp, plan, cal)
    sig, _ = load_signals(sp, plan)
    b = pd.read_csv(pp, dtype=str)
    t = pd.to_datetime(b["timestamp"], format="ISO8601")
    cut = (day + pd.Timedelta("13:00:00")).tz_localize("Europe/Istanbul")
    drop = (t.dt.tz_localize(None).dt.normalize() == day) & (t >= cut)
    p2 = tmp_path / "bars_cut.csv"
    b[~drop].to_csv(p2, index=False)
    panel2, _ = load_prices(p2, plan)                      # takvim yok, barlar elle silinmis
    r1, r2 = analyze(plan, panel, sig, light=True), analyze(plan, panel2, sig, light=True)
    for m1, m2 in zip(r1["members"], r2["members"]):
        assert (m1["n"], m1["effect"], m1["p"]) == (m2["n"], m2["effect"], m2["p"])
    full, _ = load_prices(pp, plan)                        # yarim gun bilgisi yok: fazladan pencere kullanilir
    r3 = analyze(plan, full, sig, light=True)
    assert [m["n"] for m in r3["members"]] != [m["n"] for m in r1["members"]]


@pytest.mark.parametrize("close", ["25:00", "13:07:30", "09:00", "18:30", "abc"])
def test_half_day_bad_close_is_rejected(tmp_path, world, close):
    from svk.io import InputError
    plan, sp, pp, cal, _ = _half_day_files(tmp_path, world, close=close)
    with pytest.raises(InputError) as e:
        load_prices(pp, plan, cal)
    assert e.value.code == "BAD_CALENDAR"


def test_calendar_without_close_column_unchanged(tmp_path, world):
    plan, panel, sig = world
    sp, pp = write_csv(panel, sig, plan, tmp_path, "event")
    cal = tmp_path / "t.csv"
    cal.write_text("date\n" + "\n".join(str(d) for d in panel.days) + "\n", encoding="utf-8")
    p1, q1 = load_prices(pp, plan, cal)
    assert p1.day_bars is None and "half_days" not in q1
    sig2, _ = load_signals(sp, plan)
    a, b = analyze(plan, p1, sig2, light=True), analyze(plan, load_prices(pp, plan)[0], sig2, light=True)
    assert [(m["n"], m["effect"], m["p"]) for m in a["members"]] == [(m["n"], m["effect"], m["p"]) for m in b["members"]]


# --- betimleyici dokumler -------------------------------------------------------------------------

def _with_severity(sig, seed=0):
    rng = np.random.default_rng(seed)
    s = sig.copy()
    s["severity"] = rng.choice(["düşük", "orta", "yüksek", "kritik"], len(s))
    s.loc[s.index[::4], "direction"] = np.nan              # notr alarmlar
    return s


def test_breakdowns_match_pandas_groupby(world):
    plan0, panel, sig = world
    p = copy.deepcopy(BASE)
    brk = str(panel.days[20])
    p["report"] = {"open_minutes": 45, "period_breaks": [brk]}
    plan = validate_plan(p)
    sig = _with_severity(sig)
    res = analyze(plan, panel, sig)
    bd = [b for b in res["breakdowns"] if b["hypothesis"] == "H1"]
    assert {b["dimension"] for b in bd} == {"Seans bölümü", "Önem derecesi", "Yön etiketi", "Alt dönem"}
    assert all(b["horizon"] == 5 for b in bd)
    sev = next(b for b in bd if b["dimension"] == "Önem derecesi")
    assert [r["label"] for r in sev["rows"]] == ["düşük", "orta", "yüksek", "kritik"]      # artan onem sirasi
    # bagimsiz hesap
    grid = Grid(panel, plan)
    ev = drop_overlaps(locate(sig, panel, plan), 30)
    grid.mark_events(ev, 30)
    eff = event_effects(grid, ev, "abs_car_vs_control", 5, plan)
    ok = eff["reason"] == ""
    df = ev[ok].assign(x=eff.loc[ok, "effect"], lvl=eff.loc[ok, "control_level"])
    main = next(m for m in res["members"] if m["hypothesis"] == "H1" and m["primary"])
    for b in bd:
        assert sum(r["n"] for r in b["rows"]) == main["n"]             # her olay tam bir gruba duser
        tot = sum(r["n"] * r["mean"] for r in b["rows"] if r["n"])
        assert tot / main["n"] == pytest.approx(main["effect"], rel=1e-9)
        assert not any("p" in r for r in b["rows"])                    # test degil
    by = {b["dimension"]: {r["label"]: r for r in b["rows"]} for b in bd}
    g = df.groupby("severity")["x"].agg(["size", "mean"])
    for lab, r in by["Önem derecesi"].items():
        assert (r["n"], r["mean"]) == (g.loc[lab, "size"], pytest.approx(g.loc[lab, "mean"], rel=1e-12))
        assert r["effect_rel"] == pytest.approx(df[df.severity == lab]["x"].mean() / df[df.severity == lab]["lvl"].mean())
    first = df["ca"] < 45
    assert by["Seans bölümü"]["Seansın ilk 45 dakikası"]["n"] == int(first.sum())
    assert by["Seans bölümü"]["Seansın geri kalanı"]["mean"] == pytest.approx(df.loc[~first, "x"].mean())
    early = df["row"] < 20
    assert by["Alt dönem"][f"{brk} öncesi"]["n"] == int(early.sum())
    assert by["Alt dönem"][f"{brk} ve sonrası"]["n"] == int((~early).sum())
    assert by["Yön etiketi"]["Nötr ya da boş"]["n"] == int(df["direction"].isna().sum())
    # yonlu hipotezde notr alarmlar zaten test disi: dokumde de yer almaz
    car = {r["label"]: r for b in res["breakdowns"] if b["hypothesis"] == "H2" and b["dimension"] == "Yön etiketi"
           for r in b["rows"]}
    assert "Nötr ya da boş" not in car


def test_breakdowns_do_not_change_decisions(world):
    _, panel, sig = world
    a = analyze(_plan(), panel, sig)
    p = copy.deepcopy(BASE)
    p["report"] = {"open_minutes": 0, "period_breaks": [str(panel.days[10]), str(panel.days[30])]}
    b = analyze(validate_plan(p), panel, _with_severity(sig, 3).assign(direction=sig["direction"]))
    key = lambda r: [(m["hypothesis"], m["horizon"], m["n"], m["effect"], m["p"], m["p_adj"], m["decision"]) for m in r["members"]]  # noqa: E731
    assert key(a) == key(b)
    dims = {x["dimension"] for x in b["breakdowns"]}
    assert "Seans bölümü" not in dims
    per = next(x for x in b["breakdowns"] if x["dimension"] == "Alt dönem")
    assert len(per["rows"]) == 3
    # donem verilmemisse verinin iki yarisi
    per0 = next(x for x in a["breakdowns"] if x["dimension"] == "Alt dönem")
    assert len(per0["rows"]) == 2 and per0["rows"][0]["label"].startswith(str(panel.days[len(panel.days) // 2]))


def test_severity_column_read_from_file(tmp_path, world):
    plan, panel, sig = world
    sp, pp = write_csv(panel, sig, plan, tmp_path, "event")
    e = pd.read_csv(sp, dtype=str, keep_default_na=False)
    e["severity"] = ["kritik" if i % 3 == 0 else " orta " for i in range(len(e))]
    e.to_csv(sp, index=False)
    s2, q = load_signals(sp, plan)
    assert set(s2["severity"]) == {"kritik", "orta"} and q["by_severity"]["kritik"] == (len(e) + 2) // 3
    s3, q3 = load_signals(write_csv(panel, sig, plan, tmp_path / "b", "event")[0], plan)
    assert (s3["severity"] == "").all() and "by_severity" not in q3


@pytest.mark.parametrize("rep", [{"open_minutes": -1}, {"open_minutes": 1.5}, {"period_breaks": "2026-01-01"},
                                 {"period_breaks": ["01.02.2026"]}, {"period_breaks": ["2026-02-01", "2026-01-01"]},
                                 {"bilinmeyen": 1}])
def test_report_section_validation(rep):
    p = copy.deepcopy(BASE)
    p["report"] = rep
    with pytest.raises(PlanError):
        validate_plan(p)


def test_report_shows_relative_effect_and_breakdowns(tmp_path, world):
    from svk.report import render
    from svk.runner import run
    plan, panel, sig = world
    p = copy.deepcopy(BASE)
    p["hypotheses"][0]["min_effect_rel"] = 0.2
    pj = tmp_path / "plan.json"
    import json
    pj.write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
    sp, pp = write_csv(panel, _with_severity(sig), plan, tmp_path, "event")
    e = pd.read_csv(sp, dtype=str, keep_default_na=False)
    e["severity"] = _with_severity(sig)["severity"].to_numpy()
    e.to_csv(sp, index=False)
    res = run(plan_path=pj, signals=sp, prices=pp, exploratory=True, synthetic=True)
    html = render(res)
    for txt in ("Olağan düzeye göre etki", "Alt gruplara göre döküm (betimleyici)", "Önem derecesi", "kritik",
                "Seansın ilk 30 dakikası", "%20,0"):
        assert txt in html, txt
    assert json.dumps(res, default=str)                     # sonuc JSON'a yazilabilir


# --- sabit esikli kiyas kurallari (Kiyas 1: aralik, Kiyas 2: aralik + hacim) ------------------------

RACE = {"id": "H3", "event_type": "composite", "target": "abs_car_vs_control", "horizons": [5, 15, 30],
        "primary": 5, "direction": "positive", "family": "C"}


def _race_plan(rules=("range_rule", "range_volume_rule"), **rival):
    p = copy.deepcopy(BASE)
    p["families"] = {"A": {"alpha": 0.05}, "B": {"alpha": 0.05}, "C": {"alpha": 0.05}, "D": {"alpha": 0.05}}
    for i, (rule, fam) in enumerate(zip(rules, "CD")):
        p["hypotheses"].append({**RACE, "id": f"H{3 + i}", "family": fam, "versus": rule})
    if rival:
        p["rival"] = rival
    return validate_plan(p)


def _brute_rule(panel, syms, kmax, *, m=5, n=12, mult=3.0, vmult=None, alarms=None):
    """event.py'den bagimsiz, dongulerle: kuralin caldigi (sembol, gun, sinyal bari) listesi.
    alarms verilirse (sembol, gun, sinyal bari) alarmlarinin penceresi icindeki sinyaller atilir."""
    C = panel.c.shape[2]
    out = []
    for s in syms:
        for r in range(panel.c.shape[1]):
            lim = panel.bars_on(r)
            rngs, vols, last_end = [], [], None
            for j in range(C // m):
                hh, ll = panel.h[s, r, j * m:(j + 1) * m], panel.l[s, r, j * m:(j + 1) * m]
                vv = panel.v[s, r, j * m:(j + 1) * m]
                rngs.append(hh.max() - ll.min() if np.isfinite(hh).all() and np.isfinite(ll).all() else np.nan)
                vols.append(vv.sum() if np.isfinite(vv).all() else np.nan)
                if j < n:
                    continue
                pr, pv = rngs[j - n:j], vols[j - n:j]
                fire = np.isfinite(pr).all() and np.isfinite(rngs[j]) and np.mean(pr) > 0 and rngs[j] > mult * np.mean(pr)
                if fire and vmult is not None:
                    fire = np.isfinite(pv).all() and np.isfinite(vols[j]) and np.mean(pv) > 0 and vols[j] > vmult * np.mean(pv)
                ca = (j + 1) * m - 1
                if not fire or ca + 1 >= lim:
                    continue
                if alarms and any(s2 == s and r2 == r and a < ca < a + 1 + kmax for s2, r2, a in alarms):
                    continue
                if last_end is not None and ca + 1 < last_end:
                    continue
                last_end = ca + 1 + kmax
                out.append((s, r, ca))
    return out


@pytest.fixture(scope="module")
def mixed_world():
    plan = _race_plan()
    panel, sig, _ = make_world(plan, {**WORLD, "alarm": "mixed", "price_weight": 0.5, "mix_bar": 5, "mix_lookback": 12,
                                      "event_rate": 2.0, "vol_of_vol": 0.25, "n_days": 45}, 21)
    panel.h[2, 7, 100:103] = np.nan                       # eksik barli rakip barlar
    panel.l[2, 7, 100:103] = np.nan
    panel.v[3, 9, 200] = np.nan
    return plan, panel, sig


@pytest.mark.parametrize("with_volume", [False, True])
def test_fixed_rival_equals_brute_force(mixed_world, with_volume):
    from svk.event import fixed_rival_events
    plan, panel, sig = mixed_world
    grid = Grid(panel, plan)
    ev = drop_overlaps(locate(sig, panel, plan), 30)
    grid.mark_events(ev, 30)
    rival, info = fixed_rival_events(grid, ev, 30, plan, with_volume)
    syms = sorted(set(ev.loc[ev["reason"] == "", "s"]))
    want = _brute_rule(panel, syms, 30, vmult=3.0 if with_volume else None, alarms=list(zip(*[ev.loc[ev["reason"] == "", c] for c in ("s", "row", "ca")])))
    assert info["n_after_alarm"] > 0
    got = list(zip(rival["s"], rival["row"], rival["ca"]))
    assert len(want) > (5 if with_volume else 40)
    assert got == want
    assert (rival["ce"] == rival["ca"] + 1).all() and (rival["ca"] % 5 == 4).all()
    assert info["range_mult"] == 3.0 and info["lookback_bars"] == 12 and (("volume_mult" in info) == with_volume)
    assert plan["benchmark_symbol"] not in {panel.symbols[s] for s in rival["s"]}


def test_rival_signals_inside_alarm_window_are_skipped_only_when_asked(mixed_world):
    from svk.event import fixed_rival_events
    _, panel, sig = mixed_world
    on, off = _race_plan(), _race_plan(skip_after_alarm=False)
    assert on["rival"]["skip_after_alarm"] is True                       # varsayilan: acik
    ev = drop_overlaps(locate(sig, panel, on), 30)
    syms = sorted(set(ev.loc[ev["reason"] == "", "s"]))
    r_on, i_on = fixed_rival_events(Grid(panel, on), ev, 30, on, False)
    r_off, i_off = fixed_rival_events(Grid(panel, off), ev, 30, off, False)
    assert list(zip(r_off["s"], r_off["row"], r_off["ca"])) == _brute_rule(panel, syms, 30) and i_off["n_after_alarm"] == 0
    al = {}
    for s, r, ca in zip(*[ev.loc[ev["reason"] == "", c] for c in ("s", "row", "ca")]):
        al.setdefault((s, r), []).append(ca)
    inside = lambda d: [any(a < ca < a + 31 for a in al.get((s, r), ())) for s, r, ca in zip(d["s"], d["row"], d["ca"])]  # noqa: E731
    assert not any(inside(r_on)) and sum(inside(r_off)) > 5
    # alarmla ayni barda ya da alarmdan once calan kiyas sinyali kalir
    assert any(ca in al.get((s, r), ()) or any(ca < a for a in al.get((s, r), ())) for s, r, ca in zip(r_on["s"], r_on["row"], r_on["ca"]))
    with pytest.raises(PlanError):
        _race_plan(skip_after_alarm="evet")


def test_fixed_rival_other_parameters(mixed_world):
    from svk.event import fixed_rival_events
    _, panel, sig = mixed_world
    plan = _race_plan(bar_minutes=10, lookback_bars=6, range_mult=2.0, volume_mult=1.5)
    grid = Grid(panel, plan)
    ev = drop_overlaps(locate(sig, panel, plan), 30)
    for wv in (False, True):
        rival, _ = fixed_rival_events(grid, ev, 30, plan, wv)
        want = _brute_rule(panel, sorted(set(ev.loc[ev["reason"] == "", "s"])), 30, m=10, n=6, mult=2.0,
                           vmult=1.5 if wv else None, alarms=list(zip(*[ev.loc[ev["reason"] == "", c] for c in ("s", "row", "ca")])))
        assert list(zip(rival["s"], rival["row"], rival["ca"])) == want and len(want) > 30


def test_fixed_rival_respects_half_day(mixed_world):
    from svk.event import fixed_rival_events
    plan, panel, sig = mixed_world
    import dataclasses
    p2 = dataclasses.replace(panel, o=panel.o.copy(), h=panel.h.copy(), l=panel.l.copy(), c=panel.c.copy(), v=panel.v.copy())
    p2.sidx = panel.sidx
    for a in (p2.o, p2.h, p2.l, p2.c, p2.v):
        a[:, 12, 180:] = np.nan
    p2.day_bars = np.full(len(panel.days), 480)
    p2.day_bars[12] = 180
    grid = Grid(p2, plan)
    ev = drop_overlaps(locate(sig, p2, plan), 30)
    rival, _ = fixed_rival_events(grid, ev, 30, plan, False)
    d12 = rival[rival["row"] == 12]
    assert (d12["ce"] < 180).all()
    assert list(zip(rival["s"], rival["row"], rival["ca"])) == _brute_rule(p2, sorted(set(ev.loc[ev["reason"] == "", "s"])), 30, alarms=list(zip(*[ev.loc[ev["reason"] == "", c] for c in ("s", "row", "ca")])))


def test_alarm_identical_to_rule_is_not_confirmed(mixed_world):
    """Alarm, kiyas kuralinin kendisiyse yaris kazanilamaz: iki kume ayirt edilemez."""
    from svk.event import fixed_rival_events
    plan, panel, sig = mixed_world
    grid = Grid(panel, plan)
    ev = drop_overlaps(locate(sig, panel, plan), 30)
    rival, _ = fixed_rival_events(grid, ev, 30, _race_plan(skip_after_alarm=False), False)    # kuralin butun sinyalleri
    ts = [(pd.Timestamp(panel.days[r]) + pd.Timedelta(minutes=600 + int(ca), seconds=20)).tz_localize("Europe/Istanbul")
          for r, ca in zip(rival["row"], rival["ca"])]
    clone = pd.DataFrame({"ts": ts, "symbol": [panel.symbols[s] for s in rival["s"]], "event_type": "composite",
                          "direction": 1.0, "id": [f"k{i}" for i in range(len(rival))]})
    clone["avail"] = clone["ts"]
    res = analyze(_race_plan(rules=("range_rule",)), panel, clone.sort_values(["ts", "symbol"]).reset_index(drop=True), light=True)
    for m in (x for x in res["members"] if x["hypothesis"] == "H3"):
        v = m["versus"]
        # alarm-only kalanlar: sinyal bari onceki alarmin penceresinin son barina dusen birkac kural sinyali
        assert v["rule"] == "range_rule" and v["same_rule"] and v["n_alarm_only"] < 20
        assert v["shared"] == v["n_rival"] and m["p"] == 1.0 and m["decision"] == "no_reject"
        assert abs(m["effect"]) < 0.1 * abs(v["effect_alarm"])


def test_race_member_fields_and_shared_counts(mixed_world):
    plan, panel, sig = mixed_world
    res = analyze(plan, panel, sig, light=True)
    h3 = next(m for m in res["members"] if m["hypothesis"] == "H3" and m["primary"])
    h4 = next(m for m in res["members"] if m["hypothesis"] == "H4" and m["primary"])
    assert h3["method"] == h4["method"] == "bootstrap_diff"
    assert h3["versus"]["rule"] == "range_rule" and h4["versus"]["rule"] == "range_volume_rule"
    assert h4["versus"]["n_rival"] < h3["versus"]["n_rival"]              # hacim kosulu kurali daraltir
    for m in (h3, h4):
        v = m["versus"]
        assert 0 <= v["shared"] <= v["n_rival"] and 0 <= v["n_alarm_only"] <= m["n"]
        assert m["effect"] == pytest.approx(v["effect_alarm"] - v["effect_rival"], rel=1e-9)
    # bagimsiz sayim: alarmin sinyal bari, rakip barin icinde ya da sonraki 5 bar icinde
    grid = Grid(panel, plan)
    ev = drop_overlaps(locate(sig, panel, plan), 30)
    grid.mark_events(ev, 30)
    from svk.event import fixed_rival_events
    rival, _ = fixed_rival_events(grid, ev, 30, plan, False)
    a = ev[(event_effects(grid, ev, "abs_car_vs_control", 5, plan)["reason"] == "").to_numpy()]
    r = rival[(event_effects(grid, rival, "abs_car_vs_control", 5, plan)["reason"] == "").to_numpy()]
    near = sum(any((s == s2) and (d == d2) and (c2 - 5 < c <= c2 + 5) for s2, d2, c2 in zip(r["s"], r["row"], r["ca"]))
               for s, d, c in zip(a["s"], a["row"], a["ca"]))
    assert h3["versus"]["n_alarm_only"] == len(a) - near and h3["n"] == len(a) and h3["versus"]["n_rival"] == len(r)


def test_rival_too_few_signals_is_insufficient(mixed_world):
    _, panel, sig = mixed_world
    plan = _race_plan(rules=("range_rule",), range_mult=12.0)          # neredeyse hic calmayan kural
    for m in (x for x in analyze(plan, panel, sig, light=True)["members"] if x["hypothesis"] == "H3"):
        assert m["versus"]["n_rival"] < 30 and m["versus"]["rival_short"]
        assert m["decision"] == "insufficient_data" and m["p_adj"] is None and "force_status" not in m


def test_volume_rule_needs_volume(tmp_path, mixed_world):
    from svk.io import InputError
    plan, panel, sig = mixed_world
    sp, pp = write_csv(panel, sig, plan, tmp_path, "event")
    b = pd.read_csv(pp, dtype=str)
    b["volume"] = "0"
    b.to_csv(pp, index=False)
    p0, q = load_prices(pp, plan)
    s0, _ = load_signals(sp, plan)
    with pytest.raises(InputError) as e:
        analyze(plan, p0, s0, light=True)
    assert e.value.code == "RIVAL_NEEDS_VOLUME"
    ok = analyze(_race_plan(rules=("range_rule",)), p0, s0, light=True)       # yalniz aralik kurali hacim istemez
    assert any(m["hypothesis"] == "H3" for m in ok["members"])


def test_volume_roundtrip_and_bad_values(tmp_path, mixed_world):
    plan, panel, sig = mixed_world
    sp, pp = write_csv(panel, sig, plan, tmp_path, "event")
    _, q0 = load_prices(pp, plan)
    b = pd.read_csv(pp, dtype=str, keep_default_na=False)
    b.loc[5, "volume"], b.loc[6, "volume"], b.loc[7, "volume"] = "abc", "-3", ""
    b.to_csv(pp, index=False)
    p2, q = load_prices(pp, plan)
    assert q["missing_volume"] == q0["missing_volume"] + 3 and q["invalid_ohlc"] == q0["invalid_ohlc"]          # hacim hatasi bari gecersiz kilmaz
    fin = np.isfinite(panel.v) & np.isfinite(p2.v)
    assert fin.mean() > 0.99 and np.array_equal(panel.v[fin], p2.v[fin])


@pytest.mark.parametrize("rival", [{"bar_minutes": 7}, {"bar_minutes": 0}, {"lookback_bars": 0}, {"range_mult": -1},
                                   {"volume_mult": "3"}, {"esik": 3}])
def test_rival_section_validation(rival):
    with pytest.raises(PlanError):
        _race_plan(**rival)


def test_unknown_versus_rejected():
    with pytest.raises(PlanError):
        _race_plan(rules=("baska_kural",))


# --- kismen fiyattan tureyen alarm dunyasi ve denetim dunyalari -----------------------------------

MIX = {"event_type": "composite", "n_days": 30, "n_symbols": 6, "event_rate": 2.0, "alarm": "mixed",
       "mix_bar": 5, "mix_lookback": 12}


def _window_ratio(panel, s, r, ca, m=5, n=12):
    """Alarmin sinyal bariyla biten pencerenin araligi / onceki n pencerenin ortalama araligi."""
    j = (ca + 1) // m - 1
    rng = [panel.h[s, r, k * m:(k + 1) * m].max() - panel.l[s, r, k * m:(k + 1) * m].min() for k in range(j - n, j + 1)]
    return rng[-1] / np.mean(rng[:-1])


def test_mixed_world_alarms_follow_price_weight():
    plan = _plan()
    med = {}
    for pw in (0.0, 0.5, 1.0):
        panel, sig, _ = make_world(plan, {**MIX, "price_weight": pw}, 5)
        loc = locate(sig, panel, plan)
        assert (loc["reason"] == "").all() and (loc["ca"] % 5 == 4).all() and (loc["ca"] >= 12 * 5 + 4).all()
        assert abs(len(sig) - 2.0 * 6 * 30) <= 2
        med[pw] = np.median([_window_ratio(panel, s, r, ca) for s, r, ca in zip(loc["s"], loc["row"], loc["ca"])])
    assert med[0.0] < 1.15                      # agirlik 0: alarm fiyat hareketinden bagimsiz
    assert med[0.0] < med[0.5] < med[1.0] and med[1.0] > 1.8


def test_mixed_world_reproducible_and_validated():
    plan = _plan()
    a = make_world(plan, {**MIX, "price_weight": 0.6}, 9)
    b = make_world(plan, {**MIX, "price_weight": 0.6}, 9)
    assert a[1].equals(b[1]) and np.array_equal(a[0].c, b[0].c, equal_nan=True) and np.array_equal(a[0].v, b[0].v)
    for bad in ({"price_weight": 1.5}, {"mix_bar": 0}, {"mix_lookback": 500}, {"alarm": "baska"}):
        with pytest.raises(ValueError):
            make_world(plan, {**MIX, **bad}, 1)


def test_neutral_share_and_direction_from_move():
    plan = _plan()
    w = {**MIX, "price_weight": 1.0, "dir_from_move": True}
    panel, sig, _ = make_world(plan, w, 4)
    p2, s2, _ = make_world(plan, {**w, "neutral_share": 0.3}, 4)
    assert np.array_equal(panel.c, p2.c, equal_nan=True) and sig["ts"].equals(s2["ts"])   # yalnizca etiket degisir
    nz = s2["direction"].isna()
    assert 0.2 < nz.mean() < 0.4 and s2.loc[~nz, "direction"].equals(sig.loc[~nz, "direction"])
    loc = locate(sig, panel, plan)
    move = np.array([np.sign(panel.c[s, r, ca] - panel.o[s, r, ca - 4]) for s, r, ca in zip(loc["s"], loc["row"], loc["ca"])])
    assert (move[move != 0] == loc["direction"].to_numpy()[move != 0]).mean() > 0.99
    res = analyze(plan, p2, s2, light=True)
    h1 = next(m for m in res["members"] if m["hypothesis"] == "H1" and m["primary"])
    h2 = next(m for m in res["members"] if m["hypothesis"] == "H2" and m["primary"])
    assert h2["n"] < h1["n"]                      # notr alarmlar yonlu sinamaya girmez, yonsuz sinamada kalir


def test_volume_is_added_without_changing_prices():
    """Hacim ayri bir rastgele uretecle eklenir: fiyatlar ve alarmlar hacimden once neyse odur."""
    plan = _plan()
    panel, sig, _ = make_world(plan, {**WORLD, "n_days": 10}, 3)
    assert panel.v.shape == panel.c.shape and (panel.v[np.isfinite(panel.c)] >= 1).all()
    rr = np.log(panel.h[0] / panel.l[0]).ravel()
    assert np.corrcoef(rr, np.log(panel.v[0]).ravel())[0, 1] > 0.3       # aralikla iliskili


def test_default_audit_worlds_for_fixed_rules():
    from svk.cli import default_audit
    plan = _race_plan(rules=("range_rule",))
    a = default_audit(plan, 2, 1, with_power=False)
    assert list(a["null_worlds"]) == ["Rastgele zamanlı alarm", "Kıyas kuralının gürültülü hali",
                                      "Kıyas kuralının daha seçici hali"]
    assert a["gate_worlds"] == ["Rastgele zamanlı alarm", "Kıyas kuralının gürültülü hali"]
    w = a["null_worlds"]["Kıyas kuralının gürültülü hali"]["world"]
    assert (w["alarm"], w["mix_bar"], w["mix_lookback"]) == ("mixed", 5, 12)
    assert set(a["notes"]) == set(a["null_worlds"])
    # yarissiz planda karara baglanan dunya degismedi; yonlu planda guc yonlu getiriyle olculur
    assert default_audit(_plan(), 1, 1, with_power=False)["gate_worlds"] == ["Rastgele zamanlı alarm"]
    p = copy.deepcopy(BASE)
    p["hypotheses"] = [p["hypotheses"][1]]
    p["families"] = {"B": {"alpha": 0.05}}
    pc = default_audit(validate_plan(p), 2, 1)["power"]
    assert pc["param"] == "drift_effect"


def test_gate_ignores_informational_world():
    from svk.runner import evaluate_gate
    plan = _race_plan(rules=("range_rule",))
    row = lambda k: {"reps": 1000, "families": {"C": {"false_rejects": k}}}
    audit = {"gate_worlds": ["Rastgele zamanlı alarm", "Kıyas kuralının gürültülü hali"],
             "null_worlds": {"Rastgele zamanlı alarm": row(3), "Kıyas kuralının gürültülü hali": row(10),
                             "Kıyas kuralının daha seçici hali": row(900)}}
    c = [x for x in evaluate_gate(plan, {}, audit)["checks"] if "aile C" in x["label"]]
    assert [x["status"] for x in c] == ["pass", "pass"] and not any("seçici" in x["label"] for x in c)
    audit["null_worlds"]["Kıyas kuralının gürültülü hali"] = row(200)
    assert evaluate_gate(plan, {}, audit)["status"] == "fail"


def test_matriks_example_plans_are_valid():
    import json
    from pathlib import Path
    from svk.planning import lint_plan
    d = Path(__file__).resolve().parents[1] / "examples" / "matriks"
    seen = {}
    for f in sorted(d.glob("plan-*.json")):
        plan = validate_plan(json.loads(f.read_text(encoding="utf-8")))
        assert not [x for x in lint_plan(plan) if x["level"] == "error"], f.name
        assert plan["bar_minutes"] == 1 and plan["benchmark_symbol"] == "XU100"
        (h,) = plan["hypotheses"]
        assert h["horizons"] == [5, 15, 30] and h["primary"] == 5
        seen[f.stem] = h
    assert seen["plan-mutlak"]["min_effect_rel"] == 0.2 and seen["plan-yon"]["target"] == "car"
    assert seen["plan-kiyas1"]["versus"] == "range_rule" and seen["plan-kiyas2"]["versus"] == "range_volume_rule"


def test_audit_world_uses_plan_event_type_and_counts_tested():
    """Denetim dunyasi planin olay turunu uretmeli; uretmezse hicbir sey sinanmaz ve sayim kanit olmaz."""
    from svk.runner import evaluate_gate
    from svk.simulation import fpr_audit, power_curve, world_for_plan
    plan = _plan()
    assert world_for_plan(plan, {})["event_type"] == "composite"
    assert world_for_plan(plan, {"event_type": "x"})["event_type"] == "x"
    a = fpr_audit(plan, {"n_days": 40, "n_symbols": 8, "event_rate": 1.0}, 3, 1)
    assert a["families"]["A"]["tested_reps"] == 3 and a["families"]["B"]["tested_reps"] == 3
    pc = power_curve(plan, {"n_symbols": 8, "event_rate": 1.0}, "vol_effect", [0.5], [40], 2, 1)
    assert pc["rows"][0]["tested_reps"] == 2
    # olay turu uyusmayan dunyada hicbir sey sinanmaz: kapi bunu "yapilmadi" sayar, "gecti" degil
    b = fpr_audit(plan, {"n_days": 40, "n_symbols": 8, "event_type": "baska"}, 2, 1)
    assert b["families"]["A"]["tested_reps"] == 0 and b["families"]["A"]["false_rejects"] == 0
    fam = lambda t: {"false_rejects": 0, "tested_reps": t}     # noqa: E731
    audit = {"null_worlds": {"Rastgele zamanlı alarm": {"reps": 1000, "families": {"A": fam(1000), "B": fam(12)}}}}
    st = {c["label"]: c for c in evaluate_gate(plan, {}, audit)["checks"]}
    assert st["Etkisiz sentetik dünya: Rastgele zamanlı alarm (aile A)"]["status"] == "pass"
    bad = st["Etkisiz sentetik dünya: Rastgele zamanlı alarm (aile B)"]
    assert bad["status"] == "not_run" and "12 tekrarda" in bad["detail"]
    # yeterli sayida sinanan tekrar varsa oran onlar uzerinden hesaplanir: 30/500 = %6, 30/1000 = %3 degil
    audit["null_worlds"]["Rastgele zamanlı alarm"]["families"]["B"] = {"false_rejects": 30, "tested_reps": 500}
    c = [x for x in evaluate_gate(plan, {}, audit)["checks"] if "aile B" in x["label"]][0]
    assert c["status"] == "criterion_not_met" and "30/500" in c["detail"]


# --- PR 5 inceleme bulgulari: denetim sayiminin tek yorumu --------------------------------------

def _audit_file(k, reps, tested, fam="A"):
    from svk.simulation import audit_row
    return {"label": "t", "reps": reps, "gate_worlds": ["Rastgele zamanlı alarm"], "notes": {},
            "null_worlds": {"Rastgele zamanlı alarm": {"reps": reps, "families": {fam: audit_row(k, reps, 0.05, tested)}}}}


@pytest.mark.parametrize("k,reps,tested,crit", [(30, 1000, 500, "not_met"), (30, 1000, 1000, "met"), (11, 300, 210, "not_met")])
def test_audit_rate_is_the_same_everywhere(k, reps, tested, crit):
    """Bulgu 1: JSON, komut satiri, HTML ve karar kapisi ayni paydayi (sinanan tekrar) kullanir."""
    from svk.cli import _fpr_line
    from svk.report import _audit_html
    from svk.runner import evaluate_gate
    from svk.simulation import audit_row
    p = copy.deepcopy(BASE)
    p["hypotheses"], p["families"] = [p["hypotheses"][0]], {"A": {"alpha": 0.05}}
    plan = validate_plan(p)
    a = _audit_file(k, reps, tested)
    row = a["null_worlds"]["Rastgele zamanlı alarm"]["families"]["A"]
    assert row["denominator"] == tested and row["rate"] == pytest.approx(k / tested) and row["criterion"] == crit
    line = _fpr_line(row, reps)
    assert f"{k}/{tested} = {k / tested:.3f}" in line and (("KARSILANMADI" in line) == (crit == "not_met"))
    chk = evaluate_gate(plan, {}, a)["checks"][0]
    assert f"{k}/{tested}" in chk["detail"] and chk["criterion"] == crit
    html = _audit_html(a)
    assert ("Karşılanmadı" in html) == (crit == "not_met")
    assert f"%{k / tested * 100:.1f}".replace(".", ",") in html
    # dosyadaki turetilmis alanlar bozulsa da uc yer sayimdan ayni sonucu verir
    row.update(rate=0.0, criterion="met")
    assert ("KARSILANMADI" in _fpr_line(row, reps)) == (crit == "not_met")
    assert evaluate_gate(plan, {}, a)["checks"][0]["criterion"] == crit
    assert audit_row(k, reps, 0.05)["denominator"] == reps            # sinanan sayisi bilinmiyorsa toplam tekrar


def test_empty_audit_never_looks_passed():
    """Bulgu 2: hicbir tekrar sinanmadiysa JSON, komut satiri, HTML ve kapi 'karsilandi' demez."""
    from svk.cli import _fpr_line
    from svk.report import _audit_html
    from svk.runner import evaluate_gate
    from svk.simulation import fpr_audit
    plan = _plan()
    res = fpr_audit(plan, {"n_days": 40, "n_symbols": 8, "event_type": "baska"}, 3, 1)
    row = res["families"]["A"]
    assert row["tested_reps"] == 0 and row["rate"] is None and row["ci"] is None
    assert row["criterion"] == "not_tested" and row["statistical"] == "not_tested"
    line = _fpr_line(row, 3)
    assert "SINANMADI" in line and "karsilandi" not in line and "0.000" not in line
    a = {"label": "t", "reps": 3, "gate_worlds": ["Rastgele zamanlı alarm"], "notes": {},
         "null_worlds": {"Rastgele zamanlı alarm": res}}
    html = _audit_html(a)
    assert "Sınanmadı" in html and "Karşılandı" not in html and "%0,0" not in html.split("</table>")[0]
    for c in evaluate_gate(plan, {}, a)["checks"]:
        assert c["status"] == "not_run"
    # buyuk tekrar sayisinda da ayni: 1000 tekrar, 0 sinanan
    assert evaluate_gate(plan, {}, _audit_file(0, 1000, 0))["checks"][0]["status"] == "not_run"
    assert "Karşılandı" not in _audit_html(_audit_file(0, 1000, 0))


def test_below_min_effect_is_not_counted_as_false_confirmation(monkeypatch):
    """Bulgu 3: asgari etkinin altinda kalan anlamli sonuc ana analizde dogrulama degildir;
    denetim sayimi da ayni kurali kullanir."""
    import svk.simulation as sim
    plan = _plan(min_effect_rel=0.2)
    mk = lambda dec: {"members": [{"family": "A", "primary": True, "status": "tested", "decision": dec},     # noqa: E731
                                  {"family": "B", "primary": True, "status": "tested", "decision": "no_reject"}]}
    seq = iter([mk("reject_below_min_effect"), mk("reject_below_min_effect"), mk("reject"), mk("no_reject")])
    monkeypatch.setattr(sim, "_rep", lambda *a: next(seq))
    out = sim.fpr_audit(plan, {}, 4, 1)
    assert out["families"]["A"]["false_rejects"] == 1 and out["families"]["B"]["false_rejects"] == 0
    assert out["primary_rate"] == 0.25
    assert not sim.is_confirmation({"decision": "reject_below_min_effect"}) and sim.is_confirmation({"decision": "reject"})
    # uctan uca: gomulu etki sinirin altindayken (yaklasik %10) anlamli sonuclar sayima girmez
    monkeypatch.undo()
    w = {"n_days": 60, "n_symbols": 12, "event_rate": 1.0, "vol_effect": 0.1, "effect_bars": 30}
    got = sim.fpr_audit(plan, w, 6, 3)
    raw = [sim._rep(plan, w, 3 * 1_000_003 + i) for i in range(6)]
    below = sum(any(m["family"] == "A" and m["decision"] == "reject_below_min_effect" for m in r["members"]) for r in raw)
    conf = sum(any(m["family"] == "A" and m["decision"] == "reject" for m in r["members"]) for r in raw)
    assert below >= 3 and got["families"]["A"]["false_rejects"] == conf < below
