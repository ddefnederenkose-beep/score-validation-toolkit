"""Formal reads, blind weekly checks, cutoffs, fixed Holm family and data-quality lines."""

import hashlib
import json
import math
from datetime import UTC, date, datetime

import numpy as np
import pandas as pd
import pytest
from test_study import PLAN, synthetic

from score_validation.data.bars import DailyBar
from score_validation.data.store import write_bars
from score_validation.walkforward import Collector, ScoreRow
from score_validation.walkforward.cli import main
from score_validation.walkforward.pipeline import calendar_gaps, cut_records, price_sanity
from score_validation.walkforward.records import rows_from_dicts
from score_validation.walkforward.study import evaluate_plan, holm, lag1_autocorr


class _ListSource:
    name = "list"

    def __init__(self, rows):
        self._rows = rows

    def rows(self):
        return self._rows, []


def _setup(tmp_path):
    px, recs = synthetic(n_scored=30)
    prices = tmp_path / "prices"
    prices.mkdir()
    for col in px.columns:
        write_bars(col + ".X", tuple(DailyBar(d.date(), float(v)) for d, v in px[col].items()), prices)
    rows = [ScoreRow(pd.Timestamp(r["asof"]).date(), r["ticker"], r["score"], r["value"],
                     observed_at=r["observed_at"]) for r in recs]
    log = tmp_path / "log"
    Collector(log).run([_ListSource(rows)], now=datetime(2027, 1, 1, tzinfo=UTC))
    plan = {**PLAN, "id": "test", "sample": {**PLAN["sample"], "first_asof": "2025-01-01",
                                             "max_log_lag_days": 100000}}
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan))
    registry = tmp_path / "PREREGISTRATIONS.md"
    registry.write_text(f"| test | plan.json | `{hashlib.sha256(plan_path.read_bytes()).hexdigest()}` |\n")
    base = ["--log-dir", str(log), "--prices", str(prices), "--yahoo-suffix", ".X", "evaluate",
            "--plan", str(plan_path)]
    return base, registry, px


def test_official_read_writes_manifest_and_copies_inputs(tmp_path):
    base, registry, px = _setup(tmp_path)
    out = tmp_path / "official"
    code = main(base + ["--out", str(out), "--official", "--cutoff", "2027-01-01",
                        "--registry", str(registry)])
    assert code == 0
    man = json.loads((out / "manifest.json").read_text())
    assert man["mode"] == "official read" and man["cutoff (as-of and logged on or before)"] == "2027-01-01"
    assert "evaluate" in man["command"] and man["plan file sha256"] in registry.read_text()
    assert (out / "inputs" / "plan.json").exists()
    assert len(list((out / "inputs" / "prices").glob("*.csv"))) == px.shape[1]
    # Written once: a second official read into the same folder is refused.
    assert main(base + ["--out", str(out), "--official", "--cutoff", "2027-01-01",
                        "--registry", str(registry)]) == 4


@pytest.mark.parametrize("extra", [
    [],                                           # no cutoff
    ["--cutoff", "2027-01-01"],                   # no registry
])
def test_official_read_refused_without_cutoff_or_registry(tmp_path, extra):
    base, _, _ = _setup(tmp_path)
    out = tmp_path / "o"
    assert main(base + ["--out", str(out), "--official", *extra]) == 4
    assert not out.exists()


def test_official_read_refused_when_plan_hash_is_not_registered(tmp_path):
    base, registry, _ = _setup(tmp_path)
    registry.write_text("| other | x.json | `" + "0" * 64 + "` |\n")
    out = tmp_path / "o"
    assert main(base + ["--out", str(out), "--official", "--cutoff", "2027-01-01",
                        "--registry", str(registry)]) == 4
    assert not out.exists()


def test_official_read_refused_when_chain_is_broken(tmp_path):
    base, registry, _ = _setup(tmp_path)
    ledger = next((tmp_path / "log").glob("*.jsonl"))
    lines = ledger.read_text().splitlines()
    rec = json.loads(lines[5])
    rec["value"] = rec["value"] + 1
    lines[5] = json.dumps(rec)
    ledger.write_text("\n".join(lines) + "\n")
    out = tmp_path / "o"
    assert main(base + ["--out", str(out), "--official", "--cutoff", "2027-01-01",
                        "--registry", str(registry)]) == 4
    # A non-official report is still written but flags the broken chain on top.
    assert main(base + ["--out", str(out)]) == 1
    assert "LEDGER CHAIN BROKEN" in (out / "report.md").read_text()


def test_blind_report_withholds_results(tmp_path):
    base, _, _ = _setup(tmp_path)
    out = tmp_path / "weekly"
    assert main(base + ["--out", str(out), "--blind"]) == 0
    text = (out / "report.md").read_text()
    res = pd.read_csv(out / "hypotheses.csv")
    assert {"estimate", "p", "p_holm", "verdict", "t"}.isdisjoint(res.columns)
    assert res.set_index("id").loc["H1", "n_dates"] == 30
    assert "Exploratory" not in text and "maturity only (blind)" in text
    assert not list(out.glob("exploratory_*.csv")) and not list(out.glob("quintiles_*.csv"))
    assert "price sanity" in text and "calendar:" in text


def test_cutoff_drops_later_records_and_price_bars(tmp_path):
    base, _, _ = _setup(tmp_path)
    out = tmp_path / "cut"
    # Every record was logged on 2027-01-01, so a cutoff the day before leaves nothing.
    assert main(base + ["--out", str(out), "--cutoff", "2026-12-31"]) == 0
    assert "No snapshot passes" in (out / "report.md").read_text()


def test_cut_records_is_a_prefix_and_detects_out_of_order_rows():
    recs = [{"logged_at": f"2026-12-0{d}T16:00:00+00:00", "hash": str(d)} for d in (1, 2, 3)]
    kept, prefix = cut_records(recs, date(2026, 12, 2), "Europe/Istanbul")
    assert [r["hash"] for r in kept] == ["1", "2"] and prefix
    kept, prefix = cut_records([recs[2], recs[0]], date(2026, 12, 2), "Europe/Istanbul")
    assert not prefix


def test_holm_keeps_the_registered_family_size():
    # H3p not computable yet: the other two are still adjusted over three hypotheses.
    out = holm([0.01, 0.02, math.nan], m=3)
    assert out[0] == pytest.approx(0.03) and out[1] == pytest.approx(0.04) and math.isnan(out[2])
    with pytest.raises(ValueError):
        holm([0.01, 0.02], m=1)


def test_evaluate_plan_uses_the_full_primary_family_when_one_is_not_computable():
    px, recs = synthetic(n_scored=30)
    from score_validation.walkforward.study import attach_outcomes, snapshot_panel
    snap = snapshot_panel(recs, PLAN)
    panel = attach_outcomes(snap, px)
    plan = {**PLAN, "primary": PLAN["primary"][:2] + [
        {"id": "H9", "kind": "ic", "score": "good", "outcome": "fwd_ret", "horizon": 999,
         "expected_sign": 1}]}
    res = evaluate_plan(plan, {"primary": panel, "next_close": panel}).set_index("id")
    assert not math.isfinite(res.loc["H9", "p"])
    assert res.loc["H1", "p"] < res.loc["H2", "p"]          # H1 is the smallest p-value
    assert res.loc["H1", "p_holm"] == pytest.approx(min(1.0, 3 * res.loc["H1", "p"]))


def test_dash_placeholders_are_missing_not_text():
    rows, skipped = rows_from_dicts([
        {"date": "2026-12-08 18:21", "ticker": "AGHOL", "technical": "—", "risk": "---",
         "composite": "–", "fundamental": "-"},
        {"date": "2026-12-08 18:21", "ticker": "AKBNK", "technical": "22.2", "risk": "-5"},
    ])
    assert skipped == []
    assert [(r.ticker, r.score, r.value) for r in rows] == [("AKBNK", "technical", 22.2),
                                                           ("AKBNK", "risk", -5.0)]


def test_price_sanity_and_calendar_gaps():
    idx = pd.to_datetime(["2026-10-27", "2026-10-28", "2026-10-30", "2026-11-02"])
    closes = pd.DataFrame({"A": [1.0, 1.1, 1.2, 1.3], "B": [2.0, -1.0, 2.1, np.inf]}, index=idx)
    highs = closes + 0.05
    lows = closes - 0.05
    lows.loc["2026-10-27", "A"] = 1.5            # low above high and close
    line = price_sanity(closes, highs, lows)
    assert line.startswith("price sanity: 3 bad bars in 2 names")
    assert price_sanity(closes[["A"]].iloc[1:], highs[["A"]], lows[["A"]]).startswith(
        "price sanity: no bad bars")
    gap = calendar_gaps(closes, "2026-10-27")
    assert "2026-10-29" in gap and "2026-10-31" not in gap


def test_lag1_autocorr():
    x = np.cumsum(np.random.default_rng(1).normal(size=200))
    assert lag1_autocorr(x) > 0.8
    assert math.isnan(lag1_autocorr([1, 2]))


def test_official_read_is_computed_from_the_archived_copies(tmp_path):
    base, registry, _ = _setup(tmp_path)
    out = tmp_path / "official"
    assert main(base + ["--out", str(out), "--official", "--cutoff", "2027-01-01",
                        "--registry", str(registry)]) == 0
    man = json.loads((out / "manifest.json").read_text())
    digest = hashlib.sha256()
    for f in sorted((out / "inputs" / "prices").glob("*.csv")):
        digest.update(f"{f.stem}:{hashlib.sha256(f.read_bytes()).hexdigest()}\n".encode())
    assert man["price files sha256"].startswith(digest.hexdigest())
    assert man["plan file sha256"] == hashlib.sha256(
        (out / "inputs" / "plan.json").read_bytes()).hexdigest()


def test_empty_official_read_still_writes_manifest_and_plan(tmp_path):
    base, registry, _ = _setup(tmp_path)
    out = tmp_path / "official"
    # Every record was logged on 2027-01-01: a cutoff the day before leaves an empty sample.
    assert main(base + ["--out", str(out), "--official", "--cutoff", "2026-12-31",
                        "--registry", str(registry)]) == 0
    assert "No snapshot passes" in (out / "report.md").read_text()
    assert json.loads((out / "manifest.json").read_text())["mode"] == "official read"
    assert (out / "inputs" / "plan.json").exists()


def test_blind_report_refuses_a_folder_with_unblinded_results(tmp_path):
    base, _, _ = _setup(tmp_path)
    out = tmp_path / "reused"
    assert main(base + ["--out", str(out)]) == 0
    assert list(out.glob("exploratory_*.csv"))
    before = (out / "report.md").read_text()
    assert main(base + ["--out", str(out), "--blind"]) == 4
    assert (out / "report.md").read_text() == before


def test_blind_report_refuses_a_folder_with_a_stale_hypotheses_file(tmp_path):
    base, _, _ = _setup(tmp_path)
    out = tmp_path / "stale"
    out.mkdir()
    (out / "hypotheses.csv").write_text("id,estimate\nH1,0.5\n")
    # Empty sample (cutoff before every record) must not leave the old estimates beside it.
    assert main(base + ["--out", str(out), "--cutoff", "2026-12-31", "--blind"]) == 4
    assert not (out / "report.md").exists()


def test_cutoff_with_no_price_files_still_writes_the_report(tmp_path):
    base, _, _ = _setup(tmp_path)
    for f in (tmp_path / "prices").glob("*.csv"):
        f.unlink()
    out = tmp_path / "noprices"
    main(base + ["--out", str(out), "--cutoff", "2027-01-01", "--blind"])
    assert "price coverage: 0/" in (out / "report.md").read_text()


def test_infinite_high_or_low_is_a_bad_bar():
    idx = pd.to_datetime(["2026-10-27", "2026-10-28"])
    closes = pd.DataFrame({"A": [100.0, 101.0]}, index=idx)
    highs = pd.DataFrame({"A": [np.inf, 102.0]}, index=idx)
    lows = pd.DataFrame({"A": [99.0, -np.inf]}, index=idx)
    assert price_sanity(closes, highs, lows).startswith("price sanity: 2 bad bars in 1 names")
