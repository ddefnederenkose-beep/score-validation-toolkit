"""Olay calismasi cikarimi: kontrol katkili gun kumesi testi.

Buradaki sentetik dunya kitin kendi ureticisinden (svk.synth) bagimsiz yazilmistir: kalin
kuyruklu, gunler arasi oynakligi degisen bir panel, rastgele olaylar ve onceki 20 gunun ayni
penceresinden kurulan kontroller. Amac, yontemin yalnizca kendi ureticimizde degil, kontrol
pencerelerinin paylasildigi her duzende daha tutucu oldugunu gostermek.
"""

import copy

import numpy as np
import pytest
from scipy import stats as sps

from svk.cli import DEMO_PLANS
from svk.contracts import PlanError, validate_plan
from svk.event import Grid, drop_overlaps, event_effects
from svk.io import locate
from svk.runner import analyze
from svk.stats import cluster_attr_test, cluster_boot_t
from svk.synth import make_world


def _independent_world(rng, n_sym=8, n_days=60, n_slots=6, n_events=90, L=20, effect=0.0):
    """Hucre degeri = o gunun ortak soku + kalin kuyruklu hisse gurultusu.

    Olay rastgele bir (hisse, gun, dilim) hucresidir. Kontrolleri ayni hisse ve dilimin onceki
    L gunudur; baska bir olaya ait hucreler kontrol olamaz. Etki = olay - kontrol ortalamasi.
    Ayni gunu kontrol olarak kullanan butun olaylar o gunun ortak sokunu paylasir.
    """
    g = rng.standard_t(5, size=n_days) * 0.8                       # gunun ortak soku
    x = g[None, :, None] + rng.standard_t(4, size=(n_sym, n_days, n_slots))
    cells = rng.choice(n_sym * (n_days - L) * n_slots, size=n_events, replace=False)
    s, rest = np.divmod(cells, (n_days - L) * n_slots)
    d, c = np.divmod(rest, n_slots)
    d = d + L
    is_event = np.zeros(x.shape, bool)
    is_event[s, d, c] = True
    v, cd, cv = [], [], []
    for si, di, ci in zip(s, d, c):
        days = np.arange(di - L, di)[~is_event[si, di - L:di, ci]]
        ctl = x[si, days, ci]
        v.append(x[si, di, ci] + effect - ctl.mean())
        cd.append(days)
        cv.append(-(ctl - ctl.mean()) / len(ctl))
    return np.array(v), d, np.concatenate(cd), np.concatenate(cv)


def test_control_attribution_keeps_the_estimate_and_adds_shared_control_noise():
    v, d, cd, cv = _independent_world(np.random.default_rng(1))
    old = cluster_boot_t(v, d, n_resamples=199, block_days=1, rng=np.random.default_rng(0), direction="positive")
    new = cluster_attr_test(v, d, cd, cv, n_resamples=199, rng=np.random.default_rng(0), direction="positive")
    assert new["effect"] == pytest.approx(old["effect"], abs=1e-12)     # katkilar olay basina sifir toplar
    assert new["n"] == old["n"] and new["n_days"] == old["n_days"]
    assert new["n_cluster_days"] > new["n_days"]                         # kontrol gunleri de kume
    assert new["p"] == max(new["p_t"], new["p_wild"])
    # kontrol katkisi verilmezse duz gun kumesi t testi
    plain = cluster_attr_test(v, d, n_resamples=199, rng=np.random.default_rng(0), direction="positive")
    assert plain["se"] == pytest.approx(old["se"]) and plain["n_cluster_days"] == plain["n_days"]
    assert plain["p_t"] == pytest.approx(sps.t.sf(plain["t"], plain["n_days"] - 1))


def test_directions_are_consistent():
    v, d, cd, cv = _independent_world(np.random.default_rng(2), effect=0.4)
    r = {k: cluster_attr_test(v, d, cd, cv, n_resamples=499, rng=np.random.default_rng(3), direction=k)
         for k in ("positive", "negative", "two_sided")}
    assert r["positive"]["p_t"] + r["negative"]["p_t"] == pytest.approx(1.0)
    assert r["two_sided"]["p_t"] == pytest.approx(2 * min(r["positive"]["p_t"], r["negative"]["p_t"]))
    assert r["positive"]["ci"][0] < r["positive"]["effect"] < r["positive"]["ci"][1]


def test_independent_null_world_new_method_is_not_liberal():
    """Kitin ureticisinden bagimsiz dunyada, etki yokken 600 deneme: oran %5'in ustunde degil."""
    reps, new = 600, 0
    for i in range(reps):
        v, d, cd, cv = _independent_world(np.random.default_rng(1000 + i))
        new += cluster_attr_test(v, d, cd, cv, n_resamples=199, rng=np.random.default_rng(i),
                                 direction="positive")["p"] <= 0.05
    assert sps.binomtest(int(new), reps, 0.05, alternative="greater").pvalue > 0.05, new


def test_independent_world_power_is_not_lost():
    """Ayni dunyada gercek etki varken yeni yontem eskisinden belirgin bicimde az yakalamaz."""
    reps, old, new = 200, 0, 0
    for i in range(reps):
        v, d, cd, cv = _independent_world(np.random.default_rng(5000 + i), effect=0.6)
        old += cluster_boot_t(v, d, n_resamples=199, block_days=1, rng=np.random.default_rng(i),
                              direction="positive")["p"] <= 0.05
        new += cluster_attr_test(v, d, cd, cv, n_resamples=199, rng=np.random.default_rng(i),
                                 direction="positive")["p"] <= 0.05
    assert new / reps > 0.6 and new >= old - 0.1 * reps, (new, old)


def _plan(**inf):
    raw = copy.deepcopy(DEMO_PLANS["anomaly"])
    raw["inference"] = {**raw.get("inference", {}), **inf}
    return validate_plan(raw)


def test_event_effects_attributions_sum_to_zero_and_use_past_days_only():
    plan = _plan()
    panel, sig, _ = make_world(plan, {"n_days": 40, "n_symbols": 6, "vol_effect": 0.5}, 3)
    loc = drop_overlaps(locate(sig, panel, plan), 12)
    grid = Grid(panel, plan)
    grid.mark_events(loc, 12)
    eff = event_effects(grid, loc, "parkinson_delta_vs_control", 6, plan)
    ok = eff["reason"] == ""
    assert ok.sum() > 20
    assert len(eff.attrs["control_day"]) == len(eff.attrs["control_value"]) > 0
    assert abs(eff.attrs["control_value"].sum()) < 1e-9
    assert eff.attrs["control_day"].max() < eff.loc[ok, "day"].max()
    assert eff.attrs["control_day"].min() >= 0


def test_plan_selects_method_and_old_one_stays_available():
    world = {"n_days": 40, "n_symbols": 8, "vol_effect": 0.8}
    new = analyze(_plan(), *make_world(_plan(), world, 5)[:2])
    old = analyze(_plan(event_method="bootstrap_t"), *make_world(_plan(), world, 5)[:2])
    pick = lambda r: r["members"]  # noqa: E731
    m_new, m_old = pick(new)[0], pick(old)[0]
    assert "p_wild" in m_new and "p_t" in m_new and "p_wild" not in m_old
    assert m_new["effect"] == pytest.approx(m_old["effect"])
    assert m_new["p"] == max(m_new["p_t"], m_new["p_wild"])
    assert validate_plan(copy.deepcopy(DEMO_PLANS["anomaly"]))["inference"]["event_method"] == "control_attribution"
    with pytest.raises(PlanError):
        _plan(event_method="hac")
