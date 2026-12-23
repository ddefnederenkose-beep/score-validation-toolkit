"""Kucuk elle hesaplar ve bagimsiz kutuphane karsilastirmalari. Buradaki beklenen degerler
uretim islevleri cagrilmadan, elle ya da baska bir kutuphaneyle hesaplanmistir."""

import numpy as np
import pandas as pd
import pytest
from scipy import stats as sps

from svk.contracts import validate_plan
from svk.event import Grid, event_effects
from svk.io import load_prices, load_signals, locate
from svk.score import quantile_spread, spearman_ic
from svk.stats import binom_ci, holm, newey_west
from svk.vol import parkinson_var, window_vol

from conftest import base_plan


def test_ic_and_spread_hand_example():
    # skorlar 10,20,30,40; getiriler %1,%3,%2,%4 -> siralar (1,2,3,4) ve (1,3,2,4)
    # d = (0,-1,1,0), IC = 1 - 6*2/(4*15) = 0.8; iki dilimde ust (%2+%4)/2=%3, alt (%1+%3)/2=%2
    s, r = [10, 20, 30, 40], [0.01, 0.03, 0.02, 0.04]
    assert spearman_ic(s, r) == pytest.approx(0.8, abs=1e-12)
    assert quantile_spread(s, r, 2) == pytest.approx(0.01, abs=1e-15)


def test_ic_ties_and_constant():
    assert np.isnan(spearman_ic([5, 5, 5, 5], [1, 2, 3, 4]))
    s, r = [1, 1, 2, 3, 3, 4], [0.1, -0.2, 0.0, 0.3, 0.1, 0.2]
    assert spearman_ic(s, r) == pytest.approx(sps.spearmanr(s, r).statistic, abs=1e-12)
    # esit skorlar ayni dilimde kalir: 1,1 | 2 | 3,3,4 uc dilimde bolunmez
    assert np.isnan(quantile_spread([1, 1, 1, 1], [1, 2, 3, 4], 2))


def test_parkinson_formula():
    # tek bar: yuksek 102, dusuk 99 -> ln(102/99)^2 / (4 ln 2)
    v = parkinson_var([102.0], [99.0])[0]
    import math
    assert v == pytest.approx(math.log(102 / 99) ** 2 / (4 * math.log(2)), rel=1e-12)
    assert v == pytest.approx(3.2143e-4, rel=1e-4)      # elle: 0,029853^2 / 2,772589
    assert parkinson_var([100.0], [100.0])[0] == 0.0
    assert np.isnan(parkinson_var([100.0], [0.0])[0])
    assert window_vol([0.0001, 0.0003]) == pytest.approx(np.sqrt(0.0002))


def _write(tmp_path, bars, events):
    px = tmp_path / "bars.csv"
    pd.DataFrame(bars, columns=["timestamp", "symbol", "open", "high", "low", "close", "volume"]).to_csv(px, index=False)
    ev = tmp_path / "events.csv"
    pd.DataFrame(events, columns=["timestamp", "symbol", "event_type", "direction", "event_id"]).to_csv(ev, index=False)
    return px, ev


def test_ar_car_hand_example(tmp_path):
    # iki barda hisse +%2 ve -%1, endeks +%0,5 ve -%0,2 -> AR +1,5 ve -0,8 puan, CAR +0,7 puan
    d = "2026-12-16T"
    bars = [(d + "10:00:00+03:00", "AAA", 100, 100, 100, 100, 1), (d + "10:00:00+03:00", "INDEX", 200, 200, 200, 200, 1),
            (d + "10:05:00+03:00", "AAA", 100, 102, 100, 102, 1), (d + "10:05:00+03:00", "INDEX", 200, 201, 200, 201, 1),
            (d + "10:10:00+03:00", "AAA", 102, 102, 100.98, 100.98, 1), (d + "10:10:00+03:00", "INDEX", 201, 201, 200.598, 200.598, 1)]
    px, ev = _write(tmp_path, bars, [(d + "10:02:00+03:00", "AAA", "anomaly", 1, "e1")])
    plan = validate_plan(base_plan(hypotheses=[{"id": "H1", "event_type": "anomaly", "target": "car",
                                                "horizons": [2], "primary": 2, "direction": "positive", "family": "A"}]))
    panel, _ = load_prices(px, plan)
    sig, _ = load_signals(ev, plan)
    loc = locate(sig, panel, plan)
    assert (loc["ca"].iloc[0], loc["ce"].iloc[0]) == (0, 1)       # 10.02 alarmi: giris 10.05 bari
    eff = event_effects(Grid(panel, plan), loc, "car", 2, plan)
    assert eff["reason"].iloc[0] == ""
    assert eff["effect"].iloc[0] == pytest.approx(0.007, abs=1e-12)


def test_holm_matches_statsmodels():
    from statsmodels.stats.multitest import multipletests
    p = [0.01, 0.04, 0.03, 0.2, 0.0005]
    assert holm(p) == pytest.approx(multipletests(p, method="holm")[1].tolist(), abs=1e-15)
    # hesaplanamayan uye aile boyutunu azaltmaz: 3 uyeli ailede en kucuk p 3 ile carpilir
    assert holm([0.01, None, 0.5])[0] == pytest.approx(0.03)


@pytest.mark.parametrize("lag", [0, 1, 4])
@pytest.mark.parametrize("correction", [False, True])
def test_newey_west_matches_statsmodels(lag, correction):
    import statsmodels.api as sm
    x = np.random.default_rng(5).normal(0.02, 0.2, 60)
    x[1:] += 0.4 * x[:-1]
    m, se = newey_west(x, lag, small_sample=correction)
    fit = sm.OLS(x, np.ones(len(x))).fit(cov_type="HAC", cov_kwds={"maxlags": lag, "use_correction": correction})
    assert m == pytest.approx(fit.params[0], abs=1e-14)
    assert se == pytest.approx(fit.bse[0], rel=1e-10)
    if lag == 0 and correction:                                # klasik tek ornek t-testi
        assert m / se == pytest.approx(sps.ttest_1samp(x, 0).statistic, rel=1e-12)


def test_binom_example_from_plan():
    # 2.000 etkisiz tekrarda 100 yanlis ret %5 eder
    lo, hi = binom_ci(100, 2000)
    assert lo < 0.05 < hi
    assert lo == pytest.approx(sps.beta.ppf(0.025, 100, 1901), abs=1e-12)
