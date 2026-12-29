#!/usr/bin/env python3
"""Matriks planlarini bastan sona sentetik veriyle calistirir (kurulum sonrasi prova).

Gercek veriye dokunmaz. Kurgusal bir dunya uretir, dosyalari Matriks'in bildirdigi bicimde yazar
(1 dakikalik bar, UTC ve saniye alti damga, onem derecesi, yon etiketi, yarim gunlu takvim),
dort plani kilitler, yontem denetimini ve analizi calistirir, dort HTML rapor uretir.

    python examples/matriks/ornek_uret.py --out prova
    python examples/matriks/ornek_uret.py --out prova --audit-reps 200     # yontem denetimiyle (uzun surer)

Kurgusal alarm: skorunun yarisi 5 dakikalik fiyat araliginin olagan duzeye oranindan, yarisi fiyattan
bagimsiz bir bilesenden gelir. Her alarmdan sonraki 30 dakikaya yuzde 50 oynaklik artisi ve kucuk bir
yonlu getiri gomulmustur; raporlarin bunu bulmasi beklenir. Sayilar hicbir gercek sistemi temsil etmez.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from svk.cli import main as svk
from svk.contracts import validate_plan
from svk.synth import make_world, write_csv

HERE = Path(__file__).resolve().parent
WORLD = {"event_type": "composite", "n_days": 60, "n_symbols": 12, "event_rate": 1.0, "alarm": "mixed",
         "price_weight": 0.5, "mix_bar": 5, "mix_lookback": 12, "dir_from_move": True, "neutral_share": 0.25,
         "vol_effect": 0.5, "drift_effect": 0.0002, "effect_bars": 30}
HALF_DAY, HALF_CLOSE = 40, "13:00"          # 41. islem gunu yarim gun


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=28)
    ap.add_argument("--audit-reps", type=int, default=0, help="0: yontem denetimi calistirilmaz (karar en fazla kosullu olur)")
    a = ap.parse_args()
    out = Path(a.out)
    (out / "veri").mkdir(parents=True, exist_ok=True)
    plans = {f.stem.replace("plan-", ""): json.loads(f.read_text(encoding="utf-8")) for f in sorted(HERE.glob("plan-*.json"))}
    base = validate_plan(json.loads(json.dumps(plans["mutlak"])))
    panel, sig, _ = make_world(base, WORLD, a.seed)

    # dosyalar: UTC ve saniye alti damga, onem derecesi, yarim gunlu takvim
    sp, pp = write_csv(panel, sig, base, out / "veri", "event")
    bars = pd.read_csv(pp)
    ts = pd.to_datetime(bars["timestamp"], utc=True)
    half = pd.Timestamp(panel.days[HALF_DAY]).strftime("%Y-%m-%d")
    local = ts.dt.tz_convert(base["timezone"])
    keep = ~((local.dt.strftime("%Y-%m-%d") == half) & (local.dt.strftime("%H:%M") >= HALF_CLOSE))
    bars["timestamp"] = ts.dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    bars[keep].to_csv(pp, index=False)
    ev = pd.read_csv(sp, dtype=str, keep_default_na=False)
    rng = np.random.default_rng([a.seed, 5])
    frac = rng.integers(0, 1000, len(ev))
    ev["timestamp"] = [f"{t:%Y-%m-%dT%H:%M:%S}.{f:03d}Z" for t, f in zip(pd.to_datetime(ev["timestamp"], utc=True), frac)]
    ev["severity"] = rng.choice(["düşük", "orta", "yüksek", "kritik"], len(ev), p=[0.4, 0.3, 0.2, 0.1])
    ev = ev[keep_events(ev, half, base["timezone"])]
    ev.to_csv(sp, index=False)
    cal = out / "veri" / "takvim.csv"
    pd.DataFrame({"date": [pd.Timestamp(d).strftime("%Y-%m-%d") for d in panel.days],
                  "close": [HALF_CLOSE if i == HALF_DAY else "" for i in range(len(panel.days))]}).to_csv(cal, index=False)

    rows = []
    for name, plan in plans.items():
        d = out / name
        d.mkdir(exist_ok=True)
        plan["owner"] = "prova (sentetik)"
        plan["plan_id"] = plan["plan_id"] + "-prova"
        (d / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
        lock = d / "kilit" / f'{plan["plan_id"]}.lock'
        if not lock.exists():
            assert svk(["lock", "--plan", str(d / "plan.json"), "--out", str(d / "kilit"), "--approver", "prova"]) == 0
        args = ["run", "--lock", str(lock), "--signals", str(sp), "--prices", str(pp), "--calendar", str(cal),
                "--out", str(d / "rapor.html"), "--json", str(d / "sonuc.json"), "--synthetic"]
        if a.audit_reps:
            assert svk(["audit", "--lock", str(lock), "--out", str(d / "denetim.json"), "--reps", str(a.audit_reps)]) == 0
            args += ["--audit", str(d / "denetim.json")]
        code = svk(args)
        res = json.loads((d / "sonuc.json").read_text(encoding="utf-8"))
        rows.append((name, code, res["decision"]))
    print()
    for name, code, dec in rows:
        print(f"{name:8s} cikis kodu {code}  karar: {dec}  rapor: {out / name / 'rapor.html'}")
    return 0


def keep_events(ev: pd.DataFrame, half: str, tz: str) -> pd.Series:
    """Yarim gunde erken kapanistan sonraya dusen kurgusal alarmlari atar."""
    local = pd.to_datetime(ev["timestamp"], utc=True).dt.tz_convert(tz)
    return ~((local.dt.strftime("%Y-%m-%d") == half) & (local.dt.strftime("%H:%M") >= HALF_CLOSE))


if __name__ == "__main__":
    raise SystemExit(main())
