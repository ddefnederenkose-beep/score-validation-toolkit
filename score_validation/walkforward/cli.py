"""Command line: ``python -m score_validation.walkforward run | report | evaluate | verify``."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from score_validation.data.store import load_field
from score_validation.walkforward.collector import Collector, InboxSource
from score_validation.walkforward.evaluate import coverage, ic_report, matured_panel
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
    """Evaluate the ledger against a locked plan and write a report folder."""
    import csv as _csv

    from score_validation.walkforward import study

    _, log_dir, prices = _paths(a)
    plan = study.load_plan(a.plan)
    records = Collector(log_dir).log.records()
    ok, chain = Collector(log_dir).log.verify()
    snap = study.snapshot_panel(records, plan)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    scores = [c for c in snap.columns if c not in ("date", "ticker")]
    lines = [f"# Walk-forward evaluation ({plan['id']})", "",
             f"- ledger: {len(records)} records; {chain}",
             f"- as-of dates in sample: {snap['date'].nunique() if not snap.empty else 0}"
             + (f" ({snap['date'].min().date()} to {snap['date'].max().date()})" if not snap.empty else ""),
             (f"- names per date: {snap.groupby('date').size().min() if not snap.empty else 0}"
              f"-{snap.groupby('date').size().max() if not snap.empty else 0}")]
    if snap.empty:
        lines.append("\nNo snapshot passes the plan's sample rules yet.")
        (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("\n".join(lines))
        return 0 if ok else 1
    tickers = sorted(snap["ticker"].unique())
    to_col = {t: t + a.yahoo_suffix for t in tickers}
    closes = load_field(list(to_col.values()), "close", prices)
    last_bar = closes.index.max().date() if not closes.empty else None
    lines.append(f"- last price bar: {last_bar}")
    b = plan.get("baselines", {})
    kw = {"horizons": (1, 5, 20), "ticker_to_price": to_col, "past_vol": b.get("past_vol", 60),
          "mom": tuple(b.get("mom", (252, 21))), "ret_short": b.get("ret_short", 20)}
    panels = {"primary": study.attach_outcomes(snap, closes, entry=plan["entry"]["primary"], **kw)}
    rob = plan["entry"].get("robustness")
    if rob:
        panels[rob] = study.attach_outcomes(snap, closes, entry=rob, **kw)
    res = study.evaluate_plan(plan, panels)
    res.to_csv(out / "hypotheses.csv", index=False)
    fmt = lambda x: "" if pd.isna(x) else (f"{x:.4f}" if isinstance(x, float) else str(x))
    cols = ["family", "id", "score", "outcome", "entry", "n_dates", "n_eff", "estimate", "se",
            "t", "p", "p_holm", "verdict"]
    lines += ["", "## Pre-registered hypotheses", "",
              "| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    lines += ["| " + " | ".join(fmt(r[c]) for c in cols) + " |" for _, r in res.iterrows()]
    lines += ["", ("Rows labelled *smoke test* have fewer than 10 effective observations; they say "
                   "nothing about the scores yet. *Not distinguishable* is not *no effect*.")]

    min_names = plan["sample"].get("min_names", 20)
    grid = study.ic_grid(panels["primary"], scores, (1, 5, 20), min_names)
    grid.to_csv(out / "exploratory_ic.csv", index=False)
    lines += ["", "## Exploratory: rank IC grid (no claims)", "",
              grid.to_string(index=False, float_format=lambda x: f"{x:.3f}") if not grid.empty
              else "nothing matured yet"]
    if a.sectors and Path(a.sectors).exists():
        with open(a.sectors, encoding="utf-8") as f:
            sectors = {r["ticker"]: r["sector"] for r in _csv.DictReader(f)}
        srows = []
        for sc in scores:
            for oc in ("fwd_ret_1", "fwd_ret_5"):
                ser = study.sector_neutral_ic(panels["primary"], sc, oc, sectors, min_names)
                mt = study.nw_mean_test(ser.to_numpy(), int(oc.rsplit("_", 1)[1]) - 1)
                srows.append({"score": sc, "outcome": oc, "n_dates": mt.n, "mean_ic": mt.mean,
                              "t": mt.t, "p": mt.p_two})
        sdf = pd.DataFrame(srows)
        sdf.to_csv(out / "exploratory_sector_neutral_ic.csv", index=False)
        lines += ["", "## Exploratory: sector-neutral IC", "",
                  sdf.to_string(index=False, float_format=lambda x: f"{x:.3f}")]
    st = study.staleness(snap, scores)
    st.to_csv(out / "staleness.csv", index=False)
    summ = st.groupby("score")[["share_tied", "share_unchanged", "rank_autocorr"]].mean()
    lines += ["", "## Coverage and staleness (mean over dates)", "",
              summ.to_string(float_format=lambda x: f"{x:.2f}"),
              "", "Largest group of identical values per date:", "",
              st[st["largest_tie"] > 2][["date", "score", "largest_tie", "tie_value"]]
              .to_string(index=False) if (st["largest_tie"] > 2).any() else "none above 2"]
    qs = []
    for sc, oc in (("composite", "fwd_ret_1"), ("technical", "fwd_ret_1"), ("risk", "fwd_vol_5")):
        if sc in panels["primary"] and oc in panels["primary"]:
            q = study.quintile_means(panels["primary"], sc, oc, min_names=min_names)
            q.assign(score=sc, outcome=oc).to_csv(out / f"quintiles_{sc}_{oc}.csv", index=False)
            qs.append((f"{sc} → {oc}", q))
    if a.plots:
        try:
            from score_validation.walkforward import plots
        except ImportError:
            print("matplotlib is not installed; skipping plots")
        else:
            plots.hypothesis_forest(res, out / "hypotheses.png")
            ics = {h["id"]: study.daily_ic(panels["primary"], h["score"],
                                           f"{h['outcome']}_{h['horizon']}", min_names)
                   for h in plan["primary"] if h["kind"] == "ic"}
            plots.cumulative_ic(ics, out / "cumulative_ic.png", "Running mean IC, 1-day return")
            plots.quintile_panels(qs, out / "quintiles.png")
            plots.staleness_panels(st, out / "staleness.png")
            lines += ["", "Figures: hypotheses.png, cumulative_ic.png, quintiles.png, staleness.png"]
    text = "\n".join(lines) + "\n"
    (out / "report.md").write_text(text, encoding="utf-8")
    print(text)
    return 0 if ok else 1


def cmd_verify(a) -> int:
    ok, message = Collector(Path(a.log_dir)).log.verify()
    print(message)
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m score_validation.walkforward")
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
    e.set_defaults(fn=cmd_evaluate)
    v = sub.add_parser("verify", help="check the ledger chain")
    v.set_defaults(fn=cmd_verify)
    a = p.parse_args(argv)
    return a.fn(a)
