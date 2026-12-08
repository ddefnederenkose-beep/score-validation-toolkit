"""One configured daily run, for a scheduler (cron, systemd, Airflow, a container).

``python -m score_validation.walkforward --config walkforward.toml daily`` does, in order:

1. read new scores from every configured source and append them to the hash-chained ledger;
2. refresh prices (Yahoo chart endpoint, or leave it to another system that writes the files);
3. verify the ledger chain;
4. evaluate against the locked pre-registration plan (if one is configured) into
   ``reports/<YYYY-MM-DD>/``, with ``run.json`` summarising the run for monitoring.

Exit codes: 0 ok; 1 the ledger chain is broken or a source disagreed with an already logged
value (conflict); 2 configuration error; 3 completed with warnings (a source or some price
symbols failed). Running it twice on the same day is harmless: logged events are skipped.

``python -m score_validation.walkforward init <folder>`` creates the folder layout, an example
configuration and a plan template.
"""

from __future__ import annotations

import csv
import hashlib
import json
import platform
import subprocess
import tomllib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from score_validation.data.store import load_field
from score_validation.walkforward import study
from score_validation.walkforward.collector import Collector, InboxSource
from score_validation.walkforward.sources import CommandSource, HttpJsonSource


def plan_uses_ranges(plan: dict) -> bool:
    """True if any hypothesis uses a range-based outcome or control (needs highs and lows)."""
    names = {"fwd_pvol", "past_pvol", "atr_pct"}
    hs = plan.get("primary", []) + plan.get("secondary", [])
    return any(h.get("outcome") in names or h.get("control") in names for h in hs)


def evaluate_to_folder(log_dir: Path, prices: Path, plan_path: Path, out: Path, *,
                       suffix: str = "", sectors_path: Path | None = None, plots: bool = False,
                       echo=print) -> tuple[bool, pd.DataFrame]:
    """Evaluate the ledger against a locked plan; write report.md, CSVs and (optionally) PNGs to
    ``out``. Returns (ledger chain intact, hypotheses table)."""
    plan = study.load_plan(plan_path)
    records = Collector(log_dir).log.records()
    ok, chain = Collector(log_dir).log.verify()
    snap = study.snapshot_panel(records, plan)
    out = Path(out)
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
        echo("\n".join(lines))
        return ok, pd.DataFrame()
    tickers = sorted(snap["ticker"].unique())
    to_col = {t: t + suffix for t in tickers}
    closes = load_field(list(to_col.values()), "close", prices)
    last_bar = closes.index.max().date() if not closes.empty else None
    lines.append(f"- last price bar: {last_bar}")
    lines.append("- " + price_coverage(closes, list(to_col.values())))
    b = plan.get("baselines", {})
    kw = {"horizons": (1, 5, 20), "ticker_to_price": to_col, "past_vol": b.get("past_vol", 60),
          "mom": tuple(b.get("mom", (252, 21))), "ret_short": b.get("ret_short", 20),
          "past_pvol": b.get("past_pvol", 20), "atr": b.get("atr", 14)}
    if plan_uses_ranges(plan):
        kw["highs"] = load_field(list(to_col.values()), "high", prices)
        kw["lows"] = load_field(list(to_col.values()), "low", prices)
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
    if sectors_path and Path(sectors_path).exists():
        with open(sectors_path, encoding="utf-8") as f:
            sectors = {r["ticker"]: r["sector"] for r in csv.DictReader(f)}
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
    pairs = list(dict.fromkeys((h["score"], f"{h['outcome']}_{h['horizon']}")
                               for h in plan["primary"] + plan.get("secondary", [])))
    for sc, oc in pairs:
        if sc in panels["primary"] and oc in panels["primary"]:
            q = study.quintile_means(panels["primary"], sc, oc, min_names=min_names)
            q.assign(score=sc, outcome=oc).to_csv(out / f"quintiles_{sc}_{oc}.csv", index=False)
            qs.append((f"{sc} → {oc}", q))
    if plots:
        try:
            from score_validation.walkforward import plots
        except ImportError:
            echo("matplotlib is not installed; skipping plots")
        else:
            plots.hypothesis_forest(res, out / "hypotheses.png")
            ics = {h["id"]: study.daily_ic(panels["primary"], h["score"],
                                           f"{h['outcome']}_{h['horizon']}", min_names)
                   for h in plan["primary"] if h["kind"] == "ic"}
            if ics:
                plots.cumulative_ic(ics, out / "cumulative_ic.png", "Running mean IC (primary IC hypotheses)")
            if qs:
                plots.quintile_panels(qs, out / "quintiles.png")
            plots.staleness_panels(st, out / "staleness.png")
            lines += ["", "Figures: hypotheses.png, cumulative_ic.png, quintiles.png, staleness.png"]
    lines += ["", "## Provenance", ""]
    lines += [f"- {k}: {v}" for k, v in provenance(plan_path, records, prices,
                                                   list(to_col.values())).items()]
    text = "\n".join(lines) + "\n"
    (out / "report.md").write_text(text, encoding="utf-8")
    echo(text)
    return ok, res


def price_coverage(closes: pd.DataFrame, columns: list[str]) -> str:
    """One line: how many of ``columns`` have a bar on the latest date, and which lag behind."""
    if closes.empty:
        return f"price coverage: 0/{len(columns)} names have price files"
    last = closes.index.max()
    behind = []
    for c in columns:
        if c not in closes.columns:
            behind.append(f"{c} (no file)")
            continue
        seen = closes[c].dropna()
        if seen.empty or seen.index.max() < last:
            behind.append(f"{c} ({seen.index.max().date() if not seen.empty else 'no bars'})")
    have = len(columns) - len(behind)
    return (f"price coverage: {have}/{len(columns)} names have a bar on {last.date()}"
            + (f"; behind: {', '.join(behind)}" if behind else ""))


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def provenance(plan_path: Path, records: list[dict], prices: Path, price_columns: list[str]) -> dict:
    """What the report was computed from, so that it can be reproduced: plan file hash, ledger
    head, a hash over the price files used, code and library versions, and the time."""
    digest = hashlib.sha256()
    for c in sorted(price_columns):
        f = Path(prices) / f"{c}.csv"
        if f.exists():
            digest.update(f"{c}:{_sha256_file(f)}\n".encode())
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"],
                                cwd=Path(__file__).resolve().parent, capture_output=True,
                                text=True, timeout=5, check=False).stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        commit = "unknown"
    import numpy
    import scipy
    return {
        "plan file sha256": _sha256_file(plan_path),
        "ledger head": f"{records[-1]['hash']} ({len(records)} records)" if records else "empty",
        "price files sha256": f"{digest.hexdigest()} ({len(price_columns)} names)",
        "code": f"{commit}; python {platform.python_version()}, numpy {numpy.__version__}, "
                f"pandas {pd.__version__}, scipy {scipy.__version__}",
        "computed at (UTC)": datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S"),
    }


# --- configuration ----------------------------------------------------------------------------
class ConfigError(ValueError):
    pass


@dataclass
class Config:
    root: Path
    inbox: Path
    log: Path
    prices: Path
    reports: Path
    timezone: str = "UTC"
    price_suffix: str = ""
    extra_symbols: list[str] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)
    price_source: str = "yahoo"
    price_range: str = "5y"
    price_final_after: str = "18:30"
    price_command: list[str] = field(default_factory=list)
    plan: Path | None = None
    sectors: Path | None = None
    plots: bool = True


def load_config(path: str | Path) -> Config:
    """Read a TOML configuration. Relative paths are relative to the configuration file."""
    path = Path(path).resolve()
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    base = path.parent

    def p(value, default):
        v = Path(value if value is not None else default)
        return v if v.is_absolute() else (base / v).resolve()

    paths = raw.get("paths", {})
    root = p(paths.get("data"), "data")
    uni, pr, ev, sc = (raw.get(k, {}) for k in ("universe", "prices", "evaluation", "scores"))
    cfg = Config(
        root=root,
        inbox=p(paths.get("inbox"), root / "inbox"),
        log=p(paths.get("log"), root / "log"),
        prices=p(paths.get("prices"), root / "prices"),
        reports=p(paths.get("reports"), root / "reports"),
        timezone=uni.get("timezone", "UTC"),
        price_suffix=uni.get("price_suffix", ""),
        extra_symbols=list(uni.get("extra_symbols", [])),
        sources=list(sc.get("sources", [{"type": "inbox"}])),
        price_source=pr.get("source", "yahoo"),
        price_range=pr.get("range", "5y"),
        price_final_after=pr.get("final_after", "18:30"),
        price_command=list(pr.get("command", [])),
        plan=p(ev["plan"], None) if ev.get("plan") else None,
        sectors=p(ev["sectors"], None) if ev.get("sectors") else None,
        plots=bool(ev.get("plots", True)),
    )
    try:
        ZoneInfo(cfg.timezone)
    except Exception as exc:
        raise ConfigError(f"unknown time zone {cfg.timezone!r}") from exc
    if cfg.price_source not in {"yahoo", "files", "command"}:
        raise ConfigError("prices.source must be 'yahoo', 'files' or 'command'")
    if cfg.price_source == "command" and not cfg.price_command:
        raise ConfigError("prices.source = 'command' needs prices.command")
    for s in cfg.sources:
        if s.get("type") not in {"inbox", "command", "http"}:
            raise ConfigError(f"unknown score source type {s.get('type')!r}")
        if s["type"] == "command" and not s.get("command"):
            raise ConfigError("a 'command' score source needs 'command'")
        if s["type"] == "http" and not s.get("url"):
            raise ConfigError("an 'http' score source needs 'url'")
    return cfg


def build_sources(cfg: Config) -> list:
    out = []
    for i, s in enumerate(cfg.sources):
        name = s.get("name", f"{s['type']}{i}")
        if s["type"] == "inbox":
            src = InboxSource(Path(s["path"]) if s.get("path") else cfg.inbox)
            src.name = name
        elif s["type"] == "command":
            src = CommandSource(s["command"], fmt=s.get("format", "csv"), name=name,
                                timeout=s.get("timeout", 300), cwd=str(cfg.root))
        else:
            src = HttpJsonSource(s["url"], name=name, token_env=s.get("token_env"),
                                 headers=s.get("headers"), timeout=s.get("timeout", 60))
        out.append(src)
    return out


# --- daily run --------------------------------------------------------------------------------
def daily(cfg: Config, now: datetime | None = None, echo=print) -> int:
    import subprocess

    now = now or datetime.now(UTC)
    local = now.astimezone(ZoneInfo(cfg.timezone))
    for d in (cfg.inbox, cfg.log, cfg.prices, cfg.reports):
        d.mkdir(parents=True, exist_ok=True)
    summary: dict = {"started": local.isoformat(timespec="seconds"), "warnings": []}
    status = 0

    # 1. scores
    collector = Collector(cfg.log)
    res = collector.run(build_sources(cfg), now=now)
    summary["scores"] = {"new": res.new, "duplicate": res.duplicate,
                         "conflicts": res.conflicts, "skipped": res.skipped[:50]}
    echo(f"scores: {res.summary()}")
    if res.conflicts:
        status = 1
    if any("could not run" in s or "exit code" in s or "Error" in s or "not set" in s
           for s in res.skipped):
        summary["warnings"].append("a score source failed")
        status = status or 3

    # 2. prices
    records = collector.log.records()
    tickers = sorted({r["ticker"] for r in records if "ticker" in r})
    symbols = [t + cfg.price_suffix for t in tickers]
    symbols += [s for s in cfg.extra_symbols if s not in symbols]
    if cfg.price_source == "yahoo" and symbols:
        from score_validation.data import yahoo_chart

        hh, mm = (int(x) for x in cfg.price_final_after.split(":"))
        counts = yahoo_chart.update_many(symbols, cfg.prices, cfg.price_range,
                                         final_after=(hh, mm), log=lambda *_: None)
        summary["prices"] = counts
        echo(f"prices: {counts['ok']} ok, {counts['refused']} refused, {counts['error']} failed")
        if counts["error"] or counts["refused"]:
            summary["warnings"].append("some price symbols failed")
            status = status or 3
    elif cfg.price_source == "command":
        proc = subprocess.run(cfg.price_command, capture_output=True, text=True, cwd=cfg.root,
                              check=False)
        summary["prices"] = {"command_exit": proc.returncode}
        echo(f"prices: command exited {proc.returncode}")
        if proc.returncode != 0:
            summary["warnings"].append("price command failed")
            status = status or 3
    else:
        summary["prices"] = {"source": "files (maintained elsewhere)"}

    closes = load_field(symbols, "close", cfg.prices) if symbols else pd.DataFrame()
    summary["last_price_bar"] = str(closes.index.max().date()) if not closes.empty else None

    # 3. chain
    ok, chain = collector.log.verify()
    summary["ledger"] = chain
    echo(f"ledger: {chain}")
    if not ok:
        status = 1

    # 4. evaluation
    out = cfg.reports / local.strftime("%Y-%m-%d")
    out.mkdir(parents=True, exist_ok=True)
    if cfg.plan:
        _, res_df = evaluate_to_folder(cfg.log, cfg.prices, cfg.plan, out, suffix=cfg.price_suffix,
                                       sectors_path=cfg.sectors, plots=cfg.plots,
                                       echo=lambda *_: None)
        summary["hypotheses"] = (res_df[["id", "n_dates", "estimate", "p", "p_holm", "verdict"]]
                                 .to_dict("records") if not res_df.empty else [])
        echo(f"evaluation: {out / 'report.md'}")
    else:
        summary["warnings"].append("no evaluation.plan configured; logging only")
    summary["status"] = status
    (out / "run.json").write_text(json.dumps(summary, indent=2, default=str) + "\n",
                                  encoding="utf-8")
    return status


# --- init -------------------------------------------------------------------------------------
EXAMPLE_CONFIG = """# Walk-forward score validation: configuration.
# Paths are relative to this file. Run daily after the market close:
#   python -m score_validation.walkforward --config walkforward.toml daily

[paths]
data = "data"                 # inbox/, log/, prices/, reports/ live under it

[universe]
timezone = "Europe/Istanbul"  # decides which calendar day a score belongs to
price_suffix = ".IS"          # ticker + suffix = price symbol (Yahoo: ".IS" for Borsa Istanbul)
extra_symbols = ["XU030.IS", "XU100.IS"]   # benchmarks to keep prices for

# Score sources: any number, read in order. Each must return only scores that exist now.
[[scores.sources]]
type = "inbox"                # CSV/JSON files dropped in data/inbox/

# [[scores.sources]]
# type = "command"            # e.g. a database query that prints CSV with a header row
# name = "scores-db"
# command = ["python", "export_scores.py"]
# format = "csv"              # or "json"

# [[scores.sources]]
# type = "http"
# name = "scores-api"
# url = "https://internal.example/api/scores/latest"
# token_env = "SCORES_API_TOKEN"   # bearer token read from the environment

[prices]
source = "yahoo"              # yahoo | files (another system writes data/prices/<SYMBOL>.csv) | command
range = "5y"
final_after = "18:30"         # exchange-local time after which today's bar is complete
# command = ["python", "write_prices.py"]

[evaluation]
plan = "data/prereg/plan.json"     # the locked pre-registration; comment out to only log
sectors = "data/meta/sectors.csv"  # optional: ticker,sector
plots = true
"""

PLAN_TEMPLATE = {
    "id": "YYYY-MM-DD",
    "locked": "YYYY-MM-DD",
    "timezone": "Europe/Istanbul",
    "sample": {"first_asof": "YYYY-MM-DD", "last_asof": None, "min_observed_time": "18:10",
               "same_day_only": True, "daily": "last", "min_names": 20},
    "entry": {"primary": "same_close", "robustness": "next_close"},
    "baselines": {"past_vol": 60, "mom": [252, 21], "ret_short": 20},
    "alpha": 0.05, "sided": "two", "adjust": "holm",
    "primary": [
        {"id": "H1", "kind": "ic", "score": "<score name>", "outcome": "fwd_ret", "horizon": 1,
         "expected_sign": 1},
        {"id": "H2", "kind": "incremental", "score": "<score name>", "outcome": "fwd_vol",
         "horizon": 5, "control": "past_vol", "model": "loglin", "expected_sign": -1},
    ],
    "secondary": [],
}


def init(folder: str | Path, echo=print) -> int:
    folder = Path(folder)
    for sub in ("inbox", "log", "prices", "reports", "prereg", "meta"):
        (folder / "data" / sub).mkdir(parents=True, exist_ok=True)
    cfg = folder / "walkforward.toml"
    if not cfg.exists():
        cfg.write_text(EXAMPLE_CONFIG, encoding="utf-8")
    tpl = folder / "data" / "prereg" / "plan.template.json"
    if not tpl.exists():
        tpl.write_text(json.dumps(PLAN_TEMPLATE, indent=2) + "\n", encoding="utf-8")
    sectors = folder / "data" / "meta" / "sectors.csv"
    if not sectors.exists():
        sectors.write_text("ticker,sector\n", encoding="utf-8")
    echo(f"created {folder}/walkforward.toml and {folder}/data/{{inbox,log,prices,reports,prereg,meta}}")
    echo("next: edit walkforward.toml, write and lock data/prereg/plan.json (see docs/OPERATIONS.md)")
    return 0
