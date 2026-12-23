"""Kabul 02 icin on kosul: mevcut skor calismasinin hesap yolu (score_validation, salt okunur
referans) ile bu kitin ayni veride ayni gunluk IC'yi verdigi sentetik veride gosterilir.

Gercek Quantex verisiyle tekrar uretim burada yapilmaz: o veri yetkili ortamda durur ve acilma
tarihinden once sonuc uretilmez.
"""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
if (ROOT / "score_validation").is_dir():
    sys.path.insert(0, str(ROOT))
study = pytest.importorskip("score_validation.walkforward.study")

from svk.cli import main  # noqa: E402
from svk.contracts import validate_plan  # noqa: E402
from svk.synth import make_world, write_csv  # noqa: E402

from conftest import base_plan  # noqa: E402


def test_same_close_daily_ic_equals_existing_study_code(tmp_path):
    plan = base_plan(signal_kind="score", bar_minutes=1440, entry={"rule": "same_close"},
                     score={"min_names": 20},
                     hypotheses=[{"id": "H1", "target": "ic", "horizons": [1, 5], "primary": 1,
                                  "direction": "two_sided", "family": "A", "min_days": 20}])
    plan.pop("benchmark_symbol")
    vp = validate_plan(plan)
    panel, sig, _ = make_world(vp, {"kind": "score", "n_symbols": 30, "n_days": 45, "score_ic": 0.08}, 21)
    sp, pp = write_csv(panel, sig, vp, tmp_path, "score")
    # birkac skoru sil ve esit deger olustur: eksik ve esit degerlerde de ayni sonuc beklenir
    sc = pd.read_csv(sp)
    sc = sc.drop(sc.sample(40, random_state=1).index)
    sc.loc[sc.sample(60, random_state=2).index, "value"] = 50.0
    sc.to_csv(sp, index=False)
    (tmp_path / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    assert main(["lock", "--plan", str(tmp_path / "plan.json"), "--out", str(tmp_path / "locks")]) == 0
    assert main(["run", "--lock", str(tmp_path / "locks" / "t1.lock"), "--signals", str(sp), "--prices", str(pp),
                 "--out", str(tmp_path / "r.html"), "--json", str(tmp_path / "r.json"), "--synthetic"]) == 0
    res = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))

    px = pd.read_csv(pp)
    closes = px.assign(date=pd.to_datetime(px["timestamp"])).pivot(index="date", columns="symbol", values="close")
    snap = pd.DataFrame({"date": pd.to_datetime(sc["timestamp"].str[:10]), "ticker": sc["symbol"], "S": sc["value"]})
    old = study.attach_outcomes(snap, closes, horizons=(1, 5), entry="same_close")
    for k in (1, 5):
        ref = study.daily_ic(old, "S", f"fwd_ret_{k}", min_names=20)
        m = next(x for x in res["members"] if x["horizon"] == k)
        assert m["n_days"] == len(ref)                              # uygun tarihler birebir
        assert abs(m["effect"] - ref.mean()) < 1e-10               # yuvarlama oncesi IC toleransi
        t = study.nw_mean_test(ref.to_numpy(), lag=k - 1)
        assert m["t"] == pytest.approx(t.t, rel=1e-9)
