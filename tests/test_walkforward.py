import json
from datetime import UTC, date, datetime

import numpy as np
import pandas as pd
import pytest

from score_validation.data.bars import DailyBar, PriceFetchError
from score_validation.data.store import load_bars, load_field, write_bars
from score_validation.ledger import PredictionLog
from score_validation.walkforward import (
    Collector,
    InboxSource,
    ScoreRow,
    coverage,
    ic_report,
    matured_panel,
    refresh_prices,
    rows_from_dicts,
)
from score_validation.walkforward.cli import main


class ListSource:
    name = "list"

    def __init__(self, rows):
        self._rows = rows

    def rows(self):
        return self._rows, []


def evening(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, 20, 0, tzinfo=UTC)


# --- parsing ----------------------------------------------------------------------------------
def test_wide_rows_skip_text_and_missing():
    rows, skipped = rows_from_dicts([
        {"Date": "2026-12-01", "Ticker": " aaa ", "tech": "62.5", "bias": "BULLISH", "risk": ""},
    ])
    assert [(r.ticker, r.score, r.value) for r in rows] == [("AAA", "tech", 62.5)]
    assert len(skipped) == 1 and "bias" in skipped[0]


def test_long_rows_and_european_decimals():
    rows, _ = rows_from_dicts(
        [{"date": "2026-12-01 10:30", "ticker": "BBB", "score": "risk", "value": "1.030,5"}],
        delimiter=";")
    assert rows[0].value == 1030.5 and rows[0].observed_at == "2026-12-01 10:30"
    assert rows[0].asof == date(2026, 12, 1)


def test_bad_date_is_reported_not_raised():
    rows, skipped = rows_from_dicts([{"date": "yesterday", "ticker": "A", "x": 1}])
    assert rows == [] and "date" in skipped[0]


def test_nan_is_missing_not_zero():
    rows, skipped = rows_from_dicts([{"date": "2026-12-01", "ticker": "A", "x": float("nan")}])
    assert rows == [] and skipped == []


# --- collector --------------------------------------------------------------------------------
def test_collector_is_idempotent_and_chain_verifies(tmp_path):
    rows = [ScoreRow(date(2026, 12, 1), "AAA", "tech", 60.0), ScoreRow(date(2026, 12, 1), "BBB", "tech", 40.0)]
    c = Collector(tmp_path)
    first = c.run([ListSource(rows)], evening(date(2026, 12, 1)))
    second = c.run([ListSource(rows)], evening(date(2026, 12, 2)))
    assert (first.new, second.new, second.duplicate) == (2, 0, 2)
    assert c.log.verify()[0]
    assert all(r["logged_at"].startswith("2026-12-01") for r in c.log.records())


def test_first_value_wins_and_conflict_is_reported(tmp_path):
    c = Collector(tmp_path)
    c.run([ListSource([ScoreRow(date(2026, 12, 1), "AAA", "tech", 60.0)])], evening(date(2026, 12, 1)))
    res = c.run([ListSource([ScoreRow(date(2026, 12, 1), "AAA", "tech", 99.0)])], evening(date(2026, 12, 2)))
    assert res.new == 0 and len(res.conflicts) == 1
    assert [r["value"] for r in c.log.records()] == [60.0]


def test_naive_clock_is_refused(tmp_path):
    with pytest.raises(ValueError):
        Collector(tmp_path).run([], datetime(2026, 12, 1))


def test_tampering_is_detected(tmp_path):
    c = Collector(tmp_path)
    c.run([ListSource([ScoreRow(date(2026, 12, 1), t, "s", 1.0 + i) for i, t in enumerate("ABC")])],
          evening(date(2026, 12, 1)))
    path = c.log.path
    path.write_text(path.read_text().replace('"value":1.0', '"value":9.0', 1))
    assert not c.log.verify()[0]


def test_append_many_matches_append(tmp_path):
    a, b = PredictionLog(tmp_path / "a", "v"), PredictionLog(tmp_path / "b", "v")
    recs = [{"i": i} for i in range(5)]
    for r in recs:
        a.append(r)
    b.append_many(recs)
    assert a.path.read_text() == b.path.read_text() and b.verify()[0]


def test_inbox_reads_csv_and_json(tmp_path):
    inbox = tmp_path / "in"
    inbox.mkdir()
    (inbox / "a.csv").write_text("date;ticker;tech\n2026-12-01;AAA;62,5\n", encoding="utf-8")
    (inbox / "b.json").write_text(json.dumps({"rows": [{"date": "2026-12-01", "ticker": "BBB", "tech": 40}]}))
    (inbox / "notes.txt").write_text("ignored")
    rows, skipped = InboxSource(inbox).rows()
    assert sorted((r.ticker, r.value) for r in rows) == [("AAA", 62.5), ("BBB", 40.0)] and not skipped


# --- evaluation -------------------------------------------------------------------------------
def make_world(signal: float, n_days=90, n_names=30, seed=3):
    """Scores are logged each evening; day t+2's return depends on score t (entry is day t+1)."""
    rng = np.random.default_rng(seed)
    days = pd.bdate_range("2026-01-05", periods=n_days)
    names = [f"S{i:02d}" for i in range(n_names)]
    scores = pd.DataFrame(rng.normal(size=(n_days, n_names)), index=days, columns=names)
    rets = pd.DataFrame(rng.normal(0, 0.02, (n_days, n_names)), index=days, columns=names)
    rets.iloc[2:] += signal * scores.iloc[:-2].to_numpy()
    closes = 100 * (1 + rets).cumprod()
    records = []
    for d in days:
        rows = [ScoreRow(d.date(), n, "alpha", float(scores.loc[d, n])) for n in names]
        records += [{"logged_at": evening(d.date()).isoformat(), "event_key": r.event_key,
                     "asof": r.asof.isoformat(), "observed_at": "", "ticker": r.ticker,
                     "score": r.score, "value": r.value, "source": "t"} for r in rows]
    return records, closes


def test_planted_signal_is_found_with_next_close_entry():
    records, closes = make_world(signal=0.02)
    panel, info = matured_panel(records, closes, 1)
    rep = ic_report(panel, outcomes=("fwd_ret",)).iloc[0]
    assert rep["mean_ic"] > 0.3 and rep["ci_low"] > 0.2
    assert info["backfilled"] == 0


def test_same_close_entry_misses_the_planted_signal():
    # With entry at the same day's close the one-day return is the day-(t+1) return, which was built
    # to be unrelated to score t. This guards the alignment of score time and entry time.
    records, closes = make_world(signal=0.02)
    panel, _ = matured_panel(records, closes, 1, entry="same_close")
    assert abs(ic_report(panel, outcomes=("fwd_ret",)).iloc[0]["mean_ic"]) < 0.1


def test_no_signal_gives_interval_around_zero():
    records, closes = make_world(signal=0.0)
    panel, _ = matured_panel(records, closes, 5)
    rep = ic_report(panel, outcomes=("fwd_ret",)).iloc[0]
    assert abs(rep["mean_ic"]) < 0.08 and rep["ci_low"] < 0 < rep["ci_high"]


def test_backfilled_records_are_excluded():
    records, closes = make_world(signal=0.02)
    # every record logged ten days after its as-of date, i.e. a back-filled dump
    late = [{**r, "logged_at": evening(date.fromisoformat(r["asof"]) + pd.Timedelta(days=10)).isoformat()}
            for r in records]
    panel, info = matured_panel(late, closes, 1)
    assert panel.empty and info["backfilled"] == len(records)
    panel, _ = matured_panel(late, closes, 1, max_lag_days=10_000)
    assert not panel.empty  # the exclusion is the rule, not a limitation


def test_recent_records_have_not_matured():
    records, closes = make_world(signal=0.0, n_days=30)
    panel, info = matured_panel(records, closes, 20)
    assert info["immature"] > 0
    last_entry = panel["entry_date"].max()
    assert closes.index.get_loc(last_entry) + 20 < len(closes)


def test_missing_prices_are_counted():
    records, closes = make_world(signal=0.0, n_days=30)
    panel, info = matured_panel(records, closes.drop(columns=["S00"]), 1)
    assert info["no_prices"] == 30 and "S00" not in set(panel["ticker"])


def test_forward_volatility_is_measured_after_entry():
    records, closes = make_world(signal=0.0, n_days=40, n_names=6)
    panel, _ = matured_panel(records, closes, 5)
    row = panel.iloc[0]
    px = closes[row["ticker"]]
    p = px.index.get_loc(row["entry_date"])
    expected = px.pct_change().iloc[p + 1: p + 6].std()
    assert row["fwd_vol"] == pytest.approx(expected)


def test_coverage_counts_missing_days():
    records, _ = make_world(signal=0.0, n_days=10, n_names=3)
    gap_day = pd.bdate_range("2026-01-05", periods=10)[4].date().isoformat()
    records = [r for r in records if r["asof"] != gap_day]
    row = coverage(records).iloc[0]
    assert (row["days_logged"], row["days_missing"], row["n_tickers"]) == (9, 1, 3)


def test_invalid_options_raise():
    with pytest.raises(ValueError):
        matured_panel([], pd.DataFrame(), 1, entry="tomorrow")
    with pytest.raises(ValueError):
        matured_panel([], pd.DataFrame(), 0)


# --- prices -----------------------------------------------------------------------------------
class FakeFetcher:
    def __init__(self, fail=()):
        self.fail, self.calls = set(fail), []

    def fetch(self, ticker, start, end):
        self.calls.append((ticker, start, end))
        if ticker in self.fail:
            raise PriceFetchError("boom")
        days = pd.bdate_range(start, end)
        return tuple(DailyBar(d.date(), 100.0 + i) for i, d in enumerate(days))


def test_refresh_merges_and_isolates_failures(tmp_path):
    write_bars("OLD", (DailyBar(date(2026, 11, 2), 50.0), DailyBar(date(2026, 11, 3), 51.0)), tmp_path)
    fetcher = FakeFetcher(fail={"BAD"})
    problems = refresh_prices(fetcher, ["NEW", "OLD", "BAD"], tmp_path, today=date(2026, 11, 10),
                              sleep=lambda s: None)
    assert list(problems) == ["BAD"]
    old = load_bars("OLD", tmp_path)
    # fetching resumes 7 days before the last stored bar (2026-11-03), so Oct 27 onward is new
    assert old.index.min() == pd.Timestamp("2026-10-27") and old.index.max() == pd.Timestamp("2026-11-10")
    assert old.loc["2026-11-02", "close"] == pytest.approx(104.0)  # the stored 50.0 was replaced
    assert not load_field(["NEW"], "close", tmp_path).empty


# --- command line -----------------------------------------------------------------------------
def test_cli_run_verify_report(tmp_path, capsys):
    inbox, log_dir, prices = tmp_path / "in", tmp_path / "log", tmp_path / "px"
    inbox.mkdir()
    names = [f"N{i}" for i in range(6)]
    days = pd.bdate_range("2026-01-05", periods=40)
    lines = ["date,ticker,alpha"] + [f"{d.date()},{n},{i}" for d in days for i, n in enumerate(names)]
    (inbox / "scores.csv").write_text("\n".join(lines))
    for n in names:
        write_bars(n + ".IS", tuple(DailyBar(d.date(), 100.0 + j) for j, d in enumerate(
            pd.bdate_range("2026-01-02", periods=80))), prices)
    base = ["--inbox", str(inbox), "--log-dir", str(log_dir), "--prices", str(prices),
            "--yahoo-suffix", ".IS"]
    assert main(base + ["run", "--no-prices"]) == 0
    assert main(base + ["verify"]) == 0
    assert main(base + ["run", "--no-prices"]) == 0
    out = capsys.readouterr().out
    assert "240 new" in out and "0 new, 240 already logged" in out
    assert main(base + ["--tz", "UTC", "report", "--horizons", "1"]) == 0
    out = capsys.readouterr().out
    assert "COVERAGE" in out and "back-filled" in out
