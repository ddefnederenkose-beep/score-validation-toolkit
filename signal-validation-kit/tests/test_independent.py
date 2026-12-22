"""Bagimsiz hesaplar: uretim islevlerini cagirmadan, CSV dosyalarindan pandas ve scipy ile ayni
sayilara ulasilir. Ayrica bilinen etki ve etkisiz dunya kontrolleri."""

import json

import numpy as np
import pandas as pd
import pytest
from scipy.stats import spearmanr

from svk.cli import DEMO_PLANS, main
from svk.contracts import validate_plan
from svk.runner import analyze
from svk.synth import make_world


def test_daily_ic_matches_independent_pandas_path(tmp_path):
    assert main(["demo", "--case", "score", "--out", str(tmp_path)]) == 0
    res = json.loads((tmp_path / "result.json").read_text(encoding="utf-8"))
    px = pd.read_csv(tmp_path / "bars.csv")
    sc = pd.read_csv(tmp_path / "scores.csv")
    px["date"] = pd.to_datetime(px["timestamp"])
    op = px.pivot(index="date", columns="symbol", values="open")
    cl = px.pivot(index="date", columns="symbol", values="close")
    sc["date"] = pd.to_datetime(sc["timestamp"].str[:10])
    val = sc.pivot(index="date", columns="symbol", values="value")
    for k in (1, 5):
        # skor t gunu kapanmadan damgalanir; giris t+1 acilisi, cikis t+k kapanisi
        fwd = cl.shift(-k) / op.shift(-1) - 1
        ics, spreads = [], []
        for d in val.index:
            r = fwd.loc[d, val.columns].dropna()
            if len(r) < 5:
                continue
            v = val.loc[d, r.index]
            ics.append(spearmanr(v, r).statistic)
            g = np.ceil(v.rank() / len(v) * 5)
            spreads.append(r[g == 5].mean() - r[g == 1].mean())
        m = next(x for x in res["members"] if x["hypothesis"] == "H1" and x["horizon"] == k)
        assert m["n_days"] == len(ics)
        assert m["effect"] == pytest.approx(np.mean(ics), abs=1e-10)
        if k == 1:
            m2 = next(x for x in res["members"] if x["hypothesis"] == "H2")
            assert m2["effect"] == pytest.approx(np.mean(spreads), abs=1e-10)


def test_event_vol_effect_matches_independent_loop(demo):
    """Bir olay icin Parkinson farki ve kontrol ortalamasi, duz dongulerle CSV'den hesaplanir."""
    out, res = demo
    px = pd.read_csv(out / "bars.csv")
    ev = pd.read_csv(out / "events.csv")
    px["t"] = pd.to_datetime(px["timestamp"])
    ev["t"] = pd.to_datetime(ev["timestamp"])
    k, bar = 6, pd.Timedelta(minutes=5)
    days = sorted(px["t"].dt.date.unique())

    def pvol(sym, start):
        w = px[(px["symbol"] == sym) & (px["t"] >= start) & (px["t"] < start + k * bar)]
        if len(w) != k or w["t"].dt.date.nunique() != 1:
            return None
        return float(np.sqrt((np.log(w["high"] / w["low"]) ** 2 / (4 * np.log(2))).mean()))

    busy = {(r.symbol, r.t.date()): r.t for r in ev.itertuples()}
    effects = []
    for r in ev.itertuples():
        alarm_bar = r.t.floor("5min")
        entry = alarm_bar + bar
        pre, post = pvol(r.symbol, alarm_bar - k * bar), pvol(r.symbol, entry)
        if pre is None or post is None:
            continue
        ctl = []
        for d in days[max(0, days.index(r.t.date()) - 20):days.index(r.t.date())]:
            shift = pd.Timestamp(d) - pd.Timestamp(r.t.date())
            other = busy.get((r.symbol, d))
            if other is not None:
                ob = other.floor("5min")
                # kontrol araligi [onceki pencere basi, sonraki pencere sonu) olay barlarina degmemeli
                lo, hi = alarm_bar + shift - k * bar, entry + shift + k * bar
                if ob < hi and ob + bar + 12 * bar > lo:
                    continue
            a, b = pvol(r.symbol, alarm_bar + shift - k * bar), pvol(r.symbol, entry + shift)
            if a is not None and b is not None:
                ctl.append(b - a)
        if len(ctl) >= 5:
            effects.append((post - pre) - np.mean(ctl))
    m = next(x for x in res["members"] if x["horizon"] == k)
    assert m["n"] == len(effects)
    assert m["effect"] == pytest.approx(np.mean(effects), rel=1e-9)


def test_known_effect_found_and_seeded_runs_repeat():
    plan = validate_plan(DEMO_PLANS["anomaly"])
    a = analyze(plan, *make_world(plan, {"vol_effect": 0.3}, 11)[:2])
    b = analyze(plan, *make_world(plan, {"vol_effect": 0.3}, 11)[:2])
    assert a["members"] == b["members"]
    prim = next(m for m in a["members"] if m["primary"])
    assert prim["decision"] == "reject" and prim["effect"] > 0


def test_too_few_days_is_insufficient_not_negative():
    plan = validate_plan(DEMO_PLANS["anomaly"])
    res = analyze(plan, *make_world(plan, {"vol_effect": 0.5, "n_days": 20}, 2)[:2])  # ilk 5 gunun kontrolu yok
    assert all(m["decision"] == "insufficient_data" and m["p_adj"] is None for m in res["members"])


@pytest.mark.slow
def test_null_world_false_positive_rate_small_run():
    from svk.simulation import fpr_audit
    plan = validate_plan(DEMO_PLANS["anomaly"])
    r = fpr_audit(plan, {}, 200, 9)["families"]["A"]
    assert r["ci"][0] <= 0.05


def test_decay_uses_common_sample_and_matches_pandas():
    """Sonumlenme: yalnizca butun ufuklarin hesaplanabildigi kesitler; ortalama, pandas ile ayri
    hesaplanan gunluk IC'lerin ayni gunlerdeki ortalamasina esittir."""
    import copy

    from scipy.stats import spearmanr

    from svk.cli import DEMO_PLANS
    from svk.contracts import validate_plan
    from svk.runner import analyze
    from svk.synth import make_world

    vp = validate_plan(copy.deepcopy(DEMO_PLANS["score"]))
    panel, sig, _ = make_world(vp, {"kind": "score", "n_symbols": 12, "n_days": 30, "score_ic": 0.1}, 8)
    res = analyze(vp, panel, sig)
    dc = next(d for d in res["decay"] if d["hypothesis"] == "H1")
    S = 12
    val = sig.pivot(index="ts", columns="symbol", values="value").to_numpy()
    o, c = panel.o[:S, 0, :].T, panel.c[:S, 0, :].T
    D = val.shape[0] - 5                                   # 5 gunluk ufkun olustugu gunler
    assert dc["n_common"] == D and [r["n_own"] for r in dc["rows"]] == [val.shape[0] - 1, D]
    for r in dc["rows"]:
        k = r["k"]
        ics = [spearmanr(val[d], c[d + k] / o[d + 1] - 1).statistic for d in range(D)]
        assert r["mean"] == pytest.approx(np.mean(ics), rel=1e-9)
