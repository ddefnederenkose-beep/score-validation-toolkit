"""Command line: ``python -m score_validation.walkforward init | daily | run | report | evaluate |
verify``. ``daily`` with ``--config`` is the one command a scheduler needs."""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from score_validation.data.store import load_field
from score_validation.walkforward.collector import Collector, InboxSource
from score_validation.walkforward.evaluate import coverage, ic_report, matured_panel
from score_validation.walkforward.pipeline import evaluate_to_folder
from score_validation.walkforward.prices import YahooFetcher, refresh_prices


def _paths(a):
    return Path(a.inbox), Path(a.log_dir), Path(a.prices)


def cmd_run(a) -> int:
    inbox, log_dir, prices = _paths(a)
    collector = Collector(log_dir)
    result = collector.run([InboxSource(inbox)], datetime.now(UTC))
    print("scores:", result.summary())
    for line in result.conflicts[:10] + result.skipped[:10]:
        print("  ", line)
    ok, message = collector.log.verify()
    print("ledger:", message)
    if a.no_prices:
        return 0 if ok else 1
    tickers = sorted({r["ticker"] for r in collector.log.records() if "ticker" in r})
    problems = refresh_prices(YahooFetcher(), [t + a.yahoo_suffix for t in tickers], prices)
    print(f"prices: {len(tickers) - len(problems)}/{len(tickers)} tickers updated")
    for t, why in list(problems.items())[:10]:
        print("  ", t, why)
    return 0 if ok else 1


def cmd_report(a) -> int:
    _, log_dir, prices = _paths(a)
    records = Collector(log_dir).log.records()
    if not records:
        print("nothing logged yet")
        return 0
    cov = coverage(records, a.tz)
    print("COVERAGE\n" + cov.to_string(index=False))
    tickers = sorted({r["ticker"] for r in records if "ticker" in r})
    closes = load_field([t + a.yahoo_suffix for t in tickers], "close", prices)
    to_col = {t: t + a.yahoo_suffix for t in tickers}
    frames = []
    for h in [int(x) for x in a.horizons.split(",")]:
        panel, info = matured_panel(
            records, closes, h, entry=a.entry, max_lag_days=a.max_lag_days, tz=a.tz,
            ticker_to_price=to_col)
        print(f"\nhorizon {h}d: {len(panel)} matured observations; left out: "
              f"{info['backfilled']} back-filled, {info['immature']} not yet matured, "
              f"{info['no_prices']} without prices")
        frames.append(panel)
    panel = pd.concat([f for f in frames if not f.empty]) if any(not f.empty for f in frames) \
        else pd.DataFrame()
    report = ic_report(panel, min_names=a.min_names)
    if report.empty:
        print("\nno horizon has enough matured observations yet")
        return 0
    print("\nRANK IC\n" + report.to_string(index=False, float_format=lambda x: f"{x:.3f}"))
    if (report["n_eff"] < 10).any():
        print("\nNote: n_eff < 10 on some rows. Treat those as a smoke test, not a result.")
    return 0


def cmd_evaluate(a) -> int:
    """Evaluate the ledger against a locked plan and write a report folder.

    Exit codes: 0 ok; 1 the ledger chain is broken (the report says so in its first lines);
    4 an official read (or a blind report into a folder holding results) was refused
    and nothing was written."""
    import shlex
    from datetime import date

    from score_validation.walkforward.pipeline import OfficialReadRefused, ReadRefused

    _, log_dir, prices = _paths(a)
    try:
        ok, _ = evaluate_to_folder(
            log_dir, prices, Path(a.plan), Path(a.out), suffix=a.yahoo_suffix,
            sectors_path=Path(a.sectors) if a.sectors else None, plots=a.plots,
            cutoff=date.fromisoformat(a.cutoff) if a.cutoff else None, blind=a.blind,
            official=a.official, registry=Path(a.registry) if a.registry else None,
            command=shlex.join(["python", "-m", "score_validation.walkforward", *a.argv]))
    except OfficialReadRefused as exc:
        print(f"OFFICIAL READ REFUSED: {exc}")
        return 4
    except ReadRefused as exc:
        print(f"REPORT REFUSED: {exc}")
        return 4
    return 0 if ok else 1


def cmd_daily(a) -> int:
    from score_validation.walkforward.pipeline import ConfigError, daily, load_config

    if not a.config:
        print("daily needs --config walkforward.toml (create one with: init <folder>)")
        return 2
    try:
        cfg = load_config(a.config)
    except ConfigError as exc:
        print(f"configuration error: {exc}")
        return 2
    return daily(cfg)


def cmd_init(a) -> int:
    from score_validation.walkforward.pipeline import init

    return init(a.folder)


def cmd_verify(a) -> int:
    ok, message = Collector(Path(a.log_dir)).log.verify()
    print(message)
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m score_validation.walkforward")
    p.add_argument("--config", default="", help="TOML configuration (needed by 'daily')")
    p.add_argument("--inbox", default="data/inbox")
    p.add_argument("--log-dir", default="data/log")
    p.add_argument("--prices", default="data/prices")
    p.add_argument("--yahoo-suffix", default="", help="appended to a ticker for Yahoo, e.g. .IS")
    p.add_argument("--tz", default="UTC", help="time zone that decides which day a record belongs to")
    sub = p.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="log new scores and refresh prices")
    r.add_argument("--no-prices", action="store_true")
    r.set_defaults(fn=cmd_run)
    q = sub.add_parser("report", help="coverage and rank IC of the scores that have matured")
    q.add_argument("--horizons", default="1,5,20")
    q.add_argument("--entry", default="next_close", choices=["next_close", "same_close"])
    q.add_argument("--max-lag-days", type=int, default=1)
    q.add_argument("--min-names", type=int, default=5)
    q.set_defaults(fn=cmd_report)
    e = sub.add_parser("evaluate", help="evaluate against a locked plan and write a report folder")
    e.add_argument("--plan", required=True, help="pre-registration JSON")
    e.add_argument("--out", required=True, help="folder for report.md, CSVs and figures")
    e.add_argument("--sectors", default="", help="CSV with ticker,sector for sector-neutral IC")
    e.add_argument("--plots", action="store_true", help="also write PNG figures (needs matplotlib)")
    e.add_argument("--cutoff", default="", help="YYYY-MM-DD: use only records logged and price "
                   "bars dated on or before this day (deferred or reproduced reads)")
    e.add_argument("--blind", action="store_true", help="quality-only report: no estimates, "
                   "p-values, verdicts or exploratory tables (routine weekly checks)")
    e.add_argument("--official", action="store_true", help="formal read: needs --cutoff and "
                   "--registry, an intact chain and a new output folder; copies inputs")
    e.add_argument("--registry", default="", help="PREREGISTRATIONS.md that must list the plan's "
                   "SHA-256 (official reads)")
    e.set_defaults(fn=cmd_evaluate)
    dly = sub.add_parser("daily", help="the configured daily run: log, prices, verify, evaluate")
    dly.set_defaults(fn=cmd_daily)
    ini = sub.add_parser("init", help="create a folder layout, example config and plan template")
    ini.add_argument("folder")
    ini.set_defaults(fn=cmd_init)
    v = sub.add_parser("verify", help="check the ledger chain")
    v.set_defaults(fn=cmd_verify)
    a = p.parse_args(argv)
    a.argv = list(sys.argv[1:] if argv is None else argv)
    return a.fn(a)
