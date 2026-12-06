import io
import json
import sys
from datetime import UTC, datetime

import numpy as np
import pandas as pd
import pytest

from score_validation.data.bars import DailyBar
from score_validation.data.store import write_bars
from score_validation.walkforward.cli import main
from score_validation.walkforward.pipeline import ConfigError, daily, init, load_config
from score_validation.walkforward.sources import CommandSource, HttpJsonSource


# --- sources ----------------------------------------------------------------------------------
def test_command_source_reads_csv_and_reports_failures():
    script = "print('date,ticker,alpha\\n2026-12-07 18:20,AAA,1.5\\n2026-12-07 18:20,BBB,')"
    rows, skipped = CommandSource([sys.executable, "-c", script]).rows()
    assert [(r.ticker, r.score, r.value, r.observed_at) for r in rows] == [
        ("AAA", "alpha", 1.5, "2026-12-07 18:20")]
    assert skipped == []                       # the empty cell is missing data, not an error
    rows, skipped = CommandSource([sys.executable, "-c", "import sys; sys.exit(3)"]).rows()
    assert rows == [] and "exit code 3" in skipped[0]
    rows, skipped = CommandSource(["/no/such/program"]).rows()
    assert rows == [] and "could not run" in skipped[0]


def test_command_source_json_and_semicolon_csv():
    js = "import json; print(json.dumps({'rows': [{'date': '2026-12-07', 'ticker': 'A', 'score': 's', 'value': 2}]}))"
    rows, _ = CommandSource([sys.executable, "-c", js], fmt="json").rows()
    assert rows[0].value == 2.0
    semi = "print('date;ticker;s\\n2026-12-07;A;1,5')"
    rows, _ = CommandSource([sys.executable, "-c", semi]).rows()
    assert rows[0].value == 1.5


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_http_source_uses_token_from_environment(monkeypatch):
    seen = {}

    def opener(req, timeout):
        seen["auth"] = req.get_header("Authorization")
        return FakeResp(json.dumps([{"date": "2026-12-07 18:20", "ticker": "A", "s": 3}]).encode())

    src = HttpJsonSource("https://x.invalid/scores", token_env="TOK", opener=opener)
    rows, skipped = src.rows()
    assert rows == [] and "TOK is not set" in skipped[0]
    monkeypatch.setenv("TOK", "secret")
    rows, skipped = src.rows()
    assert seen["auth"] == "Bearer secret" and rows[0].value == 3.0 and skipped == []


# --- config -----------------------------------------------------------------------------------
def test_config_paths_are_relative_to_the_file_and_validated(tmp_path):
    (tmp_path / "c.toml").write_text('[paths]\ndata = "d"\n[universe]\ntimezone = "Europe/Istanbul"\n')
    cfg = load_config(tmp_path / "c.toml")
    assert cfg.inbox == (tmp_path / "d" / "inbox").resolve() and cfg.plan is None
    assert cfg.sources == [{"type": "inbox"}]
    (tmp_path / "bad.toml").write_text('[universe]\ntimezone = "Mars/Olympus"\n')
    with pytest.raises(ConfigError):
        load_config(tmp_path / "bad.toml")
    (tmp_path / "bad2.toml").write_text('[[scores.sources]]\ntype = "ftp"\n')
    with pytest.raises(ConfigError):
        load_config(tmp_path / "bad2.toml")


def test_init_creates_a_layout_that_loads(tmp_path):
    assert init(tmp_path / "proj", echo=lambda *_: None) == 0
    cfg = load_config(tmp_path / "proj" / "walkforward.toml")
    assert cfg.prices.exists() and (tmp_path / "proj/data/prereg/plan.template.json").exists()
    assert cfg.price_suffix == ".IS" and cfg.timezone == "Europe/Istanbul"


# --- daily end to end -------------------------------------------------------------------------
def test_daily_logs_verifies_evaluates_and_is_idempotent(tmp_path):
    rng = np.random.default_rng(0)
    idx = pd.bdate_range("2026-10-01", "2026-12-10")
    names = [f"T{i}" for i in range(25)]
    px = pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(0, 0.02, (len(idx), 25)), axis=0)),
                      index=idx, columns=names)
    init(tmp_path, echo=lambda *_: None)
    data = tmp_path / "data"
    for n in names:
        write_bars(n + ".IS", tuple(DailyBar(d.date(), float(v)) for d, v in px[n].items()),
                   data / "prices")
    day = idx[-6]
    stamp = day.strftime("%Y-%m-%d") + " 18:20"
    (data / "inbox" / "today.csv").write_text(
        "date,ticker,alpha\n" + "".join(f"{stamp},{n},{rng.normal():.3f}\n" for n in names))
    plan = {"id": "t", "sample": {"first_asof": "2026-01-01", "min_observed_time": "18:10",
                                  "same_day_only": True, "min_names": 20},
            "entry": {"primary": "same_close"}, "sided": "two", "adjust": "holm",
            "primary": [{"id": "H1", "kind": "ic", "score": "alpha", "outcome": "fwd_ret",
                         "horizon": 1, "expected_sign": 1}], "secondary": []}
    (data / "prereg" / "plan.json").write_text(json.dumps(plan))
    toml = (tmp_path / "walkforward.toml").read_text().replace('source = "yahoo"', 'source = "files"')
    (tmp_path / "walkforward.toml").write_text(toml)
    cfg = load_config(tmp_path / "walkforward.toml")
    when = datetime(day.year, day.month, day.day, 15, 30, tzinfo=UTC)   # 18:30 Istanbul
    assert daily(cfg, now=when, echo=lambda *_: None) == 0
    run = json.loads((cfg.reports / day.strftime("%Y-%m-%d") / "run.json").read_text())
    assert run["scores"]["new"] == 25 and run["status"] == 0
    assert run["hypotheses"][0]["id"] == "H1" and run["hypotheses"][0]["n_dates"] == 1
    assert (cfg.reports / day.strftime("%Y-%m-%d") / "report.md").exists()
    # second run the same day: nothing new, still fine
    assert daily(cfg, now=when, echo=lambda *_: None) == 0
    run = json.loads((cfg.reports / day.strftime("%Y-%m-%d") / "run.json").read_text())
    assert run["scores"]["new"] == 0 and run["scores"]["duplicate"] == 25
    # a source that disagrees with a logged value is a conflict: exit 1, nothing overwritten
    (data / "inbox" / "changed.csv").write_text(f"date,ticker,alpha\n{stamp},T0,99\n")
    assert daily(cfg, now=when, echo=lambda *_: None) == 1


def test_daily_cli_reports_config_errors(tmp_path, capsys):
    assert main(["daily"]) == 2
    (tmp_path / "c.toml").write_text('[prices]\nsource = "carrier-pigeon"\n')
    assert main(["--config", str(tmp_path / "c.toml"), "daily"]) == 2
    assert "configuration error" in capsys.readouterr().out
