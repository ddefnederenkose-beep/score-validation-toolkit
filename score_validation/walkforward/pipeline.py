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
import shutil
import subprocess
import tomllib
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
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


class ReadRefused(RuntimeError):
    """A report was asked for but a precondition failed; nothing was written."""


class OfficialReadRefused(ReadRefused):
    """An official read was asked for but a precondition failed; nothing was written."""


# Files that carry estimates or results; a blind report refuses a folder that holds any.
_RESULT_FILES = ("hypotheses.png", "cumulative_ic.png", "quintiles.png")
_RESULT_PREFIXES = ("exploratory_", "quintiles_")


def _safe_name(ticker: str) -> bool:
    """A price column that is a plain file name (no folder parts), so it stays in ``prices``."""
    return bool(ticker) and Path(ticker).name == ticker and not ticker.startswith(".") \
        and "\\" not in ticker


def _logged_day(rec: dict, tz: str):
    return (pd.Timestamp(rec["logged_at"]).tz_convert(tz).tz_localize(None).normalize()
            if "logged_at" in rec else None)


def cut_records(records: list[dict], cutoff: date, tz: str) -> tuple[list[dict], bool]:
    """Records written on or before ``cutoff`` (calendar day in ``tz``), and whether they form a
    prefix of the ledger (they should: the ledger is append-only and written in time order)."""
    limit = pd.Timestamp(cutoff)
    keep = [i for i, r in enumerate(records)
            if _logged_day(r, tz) is None or _logged_day(r, tz) <= limit]
    return [records[i] for i in keep], keep == list(range(len(keep)))


def price_sanity(closes: pd.DataFrame, highs: pd.DataFrame | None,
                 lows: pd.DataFrame | None) -> str:
    """One line: bars whose close/high/low is not finite and positive, or whose close lies
    outside [low, high] (all three are adjusted by the same factor)."""
    bad: dict[str, int] = {}
    for c in closes.columns:
        px = closes[c].dropna()
        flag = ~np.isfinite(px) | (px <= 0)
        if highs is not None and lows is not None and c in highs and c in lows:
            hi = highs[c].reindex(px.index)
            lo = lows[c].reindex(px.index)
            ok = np.isfinite(hi) & np.isfinite(lo)
            flag |= np.isinf(hi) | np.isinf(lo)
            flag |= ok & ((hi <= 0) | (lo <= 0) | (hi < lo)
                          | (px > hi * (1 + 1e-4)) | (px < lo * (1 - 1e-4)))
        if int(flag.sum()):
            bad[c] = int(flag.sum())
    if not bad:
        return f"price sanity: no bad bars in {len(closes.columns)} names"
    worst = ", ".join(f"{k} ({v})" for k, v in sorted(bad.items(), key=lambda x: -x[1])[:5])
    return (f"price sanity: {sum(bad.values())} bad bars in {len(bad)} names: {worst}"
            " (check the price files before reading the results)")


def calendar_gaps(closes: pd.DataFrame, start) -> str:
    """One line: weekdays from ``start`` to the last bar on which no price file has a bar.
    The price files are the trading calendar; such a day is an exchange holiday or a day the
    provider missed for every name, and only a person can tell which."""
    if closes.empty:
        return "calendar: no price bars"
    span = pd.bdate_range(pd.Timestamp(start), closes.index.max())
    gaps = span.difference(closes.index)
    if not len(gaps):
        return f"calendar: every weekday since {pd.Timestamp(start).date()} has price bars"
    days = ", ".join(str(d.date()) for d in gaps)
    return (f"calendar: weekdays without any price bar since {pd.Timestamp(start).date()}: {days}"
            " (confirm each is an exchange holiday)")


def evaluate_to_folder(log_dir: Path, prices: Path, plan_path: Path, out: Path, *,
                       suffix: str = "", sectors_path: Path | None = None, plots: bool = False,
                       echo=print, cutoff: date | None = None, blind: bool = False,
                       official: bool = False, registry: Path | None = None,
                       command: str = "") -> tuple[bool, pd.DataFrame]:
    """Evaluate the ledger against a locked plan; write report.md, CSVs, manifest.json and
    (optionally) PNGs to ``out``. Returns (ledger chain intact, hypotheses table).

    ``cutoff``: use only ledger records written on or before this day and price bars up to it,
    so that a report produced later (a deferred read, a reproduction) sees the same data.
    ``blind``: a quality-only report for routine weekly checks; estimates, p-values, verdicts and
    the exploratory tables are not computed into the report, so nobody sees interim results.
    ``official``: a formal read. Refused (``OfficialReadRefused``, nothing written) unless a
    cutoff is given, ``out`` is new or empty, the ledger chain is intact, the records up to the
    cutoff are a prefix of the ledger, and the plan file's SHA-256 appears in ``registry``
    (``PREREGISTRATIONS.md``). The plan, the sector file and every price file are copied to
    ``out/inputs/`` first and the read is computed from those copies, so the archive holds
    exactly the bytes that were used and the read can be reproduced after prices are revised.
    A blind report is refused if ``out`` already holds result files from an unblinded run.
    """
    plan_bytes = Path(plan_path).read_bytes()
    plan_sha = hashlib.sha256(plan_bytes).hexdigest()
    plan = study.parse_plan(plan_bytes.decode("utf-8"), plan_path)
    tz = plan.get("timezone", "UTC")
    all_records = Collector(log_dir).log.records()
    ok, chain = Collector(log_dir).log.verify()
    records, is_prefix = (cut_records(all_records, cutoff, tz) if cutoff
                          else (all_records, True))
    out = Path(out)
    if official:
        problems = []
        if cutoff is None:
            problems.append("an official read needs --cutoff")
        if out.exists() and any(out.iterdir()):
            problems.append(f"{out} already holds files (official reads are written once)")
        if not ok:
            problems.append(f"ledger: {chain}")
        if not is_prefix:
            problems.append("records up to the cutoff are not a prefix of the ledger")
        if registry is None or not Path(registry).exists():
            problems.append("an official read needs --registry PREREGISTRATIONS.md")
        elif plan_sha not in Path(registry).read_text(encoding="utf-8"):
            problems.append(f"plan SHA-256 {plan_sha} is not in {registry}")
        if problems:
            raise OfficialReadRefused("; ".join(problems))
    if blind and out.exists():
        stale = sorted(f.name for f in out.iterdir()
                       if f.name in _RESULT_FILES or f.name.startswith(_RESULT_PREFIXES))
        if stale:
            raise ReadRefused(f"{out} holds result files from an unblinded run "
                              f"({', '.join(stale)}); write the blind report to a new folder")
    snap = study.snapshot_panel(records, plan)
    if cutoff is not None and not snap.empty:
        snap = snap[snap["date"] <= pd.Timestamp(cutoff)].reset_index(drop=True)
    out.mkdir(parents=True, exist_ok=True)
    inputs = out / "inputs"
    if official:
        # Archive first and compute from the archive: the read and its inputs are the same bytes.
        (inputs / "prices").mkdir(parents=True, exist_ok=True)
        plan_path = inputs / Path(plan_path).name
        plan_path.write_bytes(plan_bytes)
        if sectors_path and Path(sectors_path).exists():
            shutil.copy2(sectors_path, inputs / Path(sectors_path).name)
            sectors_path = inputs / Path(sectors_path).name
    scores = [c for c in snap.columns if c not in ("date", "ticker")]
    min_names = plan["sample"].get("min_names", 20)
    per_date = snap.groupby("date").size() if not snap.empty else pd.Series(dtype=int)
    mode = "official read" if official else ("weekly check, blind" if blind else "interim")
    lines = [f"# Walk-forward evaluation ({plan['id']}; {mode})", ""]
    if not ok:
        lines += ["**LEDGER CHAIN BROKEN: do not use this report.**", ""]
    lines += [f"- ledger: {len(all_records)} records; {chain}"
              + (f"; {len(records)} written on or before the cutoff {cutoff}" if cutoff else ""),
              f"- as-of dates in sample: {snap['date'].nunique() if not snap.empty else 0}"
              + (f" ({snap['date'].min().date()} to {snap['date'].max().date()})" if not snap.empty else ""),
              (f"- names per date: {per_date.min() if len(per_date) else 0}"
               f"-{per_date.max() if len(per_date) else 0}; dates with at least {min_names} "
               f"names (min_names): {int((per_date >= min_names).sum())} of {len(per_date)}")]

    def finish(price_columns: list[str], res: pd.DataFrame) -> tuple[bool, pd.DataFrame]:
        prov = provenance(plan_path, records, prices, price_columns, sectors_path=sectors_path)
        prov["mode"] = mode
        prov["cutoff (as-of and logged on or before)"] = str(cutoff) if cutoff else "none"
        prov["ledger records after the cutoff (not used)"] = len(all_records) - len(records)
        if command:
            prov["command"] = command
        lines.extend(["", "## Provenance", ""])
        lines.extend(f"- {k}: {v}" for k, v in prov.items())
        if official:
            lines.append("- inputs: the plan, sector file and price files were copied to inputs/ "
                         "before the read, and the read was computed from those copies")
        (out / "manifest.json").write_text(json.dumps(prov, indent=2, default=str) + "\n",
                                           encoding="utf-8")
        text = "\n".join(lines) + "\n"
        (out / "report.md").write_text(text, encoding="utf-8")
        echo(text)
        return ok, res

    if snap.empty:
        lines.append("\nNo snapshot passes the plan's sample rules yet.")
        return finish([], pd.DataFrame())
    tickers = sorted(snap["ticker"].unique())
    to_col = {t: t + suffix for t in tickers if _safe_name(t + suffix)}
    if len(to_col) < len(tickers):
        lines.append("- skipped tickers that are not plain file names: "
                     + ", ".join(t for t in tickers if t not in to_col))
        snap = snap[snap["ticker"].isin(list(to_col))].reset_index(drop=True)
    if official:
        for c in sorted(to_col.values()):
            f = Path(prices) / f"{c}.csv"
            if f.exists():
                shutil.copy2(f, inputs / "prices" / f.name)
        prices = inputs / "prices"
    closes = load_field(list(to_col.values()), "close", prices)
    highs = lows = None
    if plan_uses_ranges(plan):
        highs = load_field(list(to_col.values()), "high", prices)
        lows = load_field(list(to_col.values()), "low", prices)
    if cutoff is not None:
        lim = pd.Timestamp(cutoff)
        cut = lambda df: df if df is None or df.empty else df[df.index <= lim]
        closes, highs, lows = cut(closes), cut(highs), cut(lows)
    last_bar = closes.index.max().date() if not closes.empty else None
    lines.append(f"- last price bar: {last_bar}" + (f" (cutoff {cutoff})" if cutoff else ""))
    lines.append("- " + price_coverage(closes, list(to_col.values())))
    lines.append("- " + price_sanity(closes, highs, lows))
    lines.append("- " + calendar_gaps(closes, snap["date"].min()))
    b = plan.get("baselines", {})
    kw = {"horizons": (1, 5, 20), "ticker_to_price": to_col, "past_vol": b.get("past_vol", 60),
          "mom": tuple(b.get("mom", (252, 21))), "ret_short": b.get("ret_short", 20),
          "past_pvol": b.get("past_pvol", 20), "atr": b.get("atr", 14)}
    if highs is not None:
        kw["highs"], kw["lows"] = highs, lows
    panels = {"primary": study.attach_outcomes(snap, closes, entry=plan["entry"]["primary"], **kw)}
    rob = plan["entry"].get("robustness")
    if rob:
        panels[rob] = study.attach_outcomes(snap, closes, entry=rob, **kw)
    fmt = lambda x: "" if pd.isna(x) else (f"{x:.4f}" if isinstance(x, float) else str(x))
    if blind:
        res = _maturity_table(plan, panels, min_names)
        res.to_csv(out / "hypotheses.csv", index=False)
        cols = list(res.columns)
        lines += ["", "## Pre-registered hypotheses: maturity only (blind)", "",
                  "| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
        lines += ["| " + " | ".join(fmt(r[c]) for c in cols) + " |" for _, r in res.iterrows()]
        lines += ["", ("Blind report: estimates, p-values, verdicts and exploratory tables are "
                       "withheld on purpose. Results are read only at the formal reads.")]
    else:
        res = study.evaluate_plan(plan, panels)
        res.to_csv(out / "hypotheses.csv", index=False)
        cols = ["family", "id", "score", "outcome", "entry", "n_dates", "n_eff", "estimate", "se",
                "t", "p", "p_holm", "verdict"]
        lines += ["", "## Pre-registered hypotheses", "",
                  "| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
        lines += ["| " + " | ".join(fmt(r[c]) for c in cols) + " |" for _, r in res.iterrows()]
        n_prim = len(plan.get("primary", []))
        lines += ["", ("Rows labelled *smoke test* have fewer than 10 effective observations; they say "
                       "nothing about the scores yet. *Not distinguishable* is not *no effect*. "
                       f"Holm is applied over the {n_prim} registered primaries; one that is not "
                       "computable yet counts as p = 1. Rows marked *not computable* had no usable "
                       "dates (constant scores, ties, collinear controls) and are not results.")]
        ac = res[(res["family"] == "primary") & (res["outcome"].str.endswith("_1"))]
        ac = ac[ac["ic_ac1"].abs() > 0.3] if "ic_ac1" in ac else ac.iloc[0:0]
        if not ac.empty:
            lines += ["", "Serial-dependence warning (diagnostic, p-values unchanged): daily series "
                      "with lag-1 autocorrelation above 0.3: "
                      + ", ".join(f"{r['id']} ({r['ic_ac1']:.2f})" for _, r in ac.iterrows())
                      + ". Read their p-values with care; the locked test is not changed."]

    if not blind:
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
    pairs = [] if blind else list(dict.fromkeys((h["score"], f"{h['outcome']}_{h['horizon']}")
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
            if not blind:
                plots.hypothesis_forest(res, out / "hypotheses.png")
            ics = {} if blind else {
                h["id"]: study.daily_ic(panels["primary"], h["score"],
                                        f"{h['outcome']}_{h['horizon']}", min_names)
                for h in plan["primary"] if h["kind"] == "ic"}
            if ics:
                plots.cumulative_ic(ics, out / "cumulative_ic.png", "Running mean IC (primary IC hypotheses)")
            if qs:
                plots.quintile_panels(qs, out / "quintiles.png")
            plots.staleness_panels(st, out / "staleness.png")
            lines += ["", "Figures: " + ("staleness.png" if blind else
                                     "hypotheses.png, cumulative_ic.png, quintiles.png, staleness.png")]
    return finish(list(to_col.values()), res)


def _maturity_table(plan: dict, panels: dict[str, pd.DataFrame], min_names: int) -> pd.DataFrame:
    """Per hypothesis, only how many dates have matured: what a blind check may see."""
    rows = []
    for family in ("primary", "secondary"):
        for h in plan.get(family, []):
            n = len(study._series_for(h, panels, min_names))
            rows.append({"family": family, "id": h["id"], "score": h["score"],
                         "outcome": f"{h['outcome']}_{h['horizon']}",
                         "entry": h.get("entry", plan["entry"]["primary"]), "n_dates": n,
                         "n_eff": n / int(h["horizon"])})
    return pd.DataFrame(rows)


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


def provenance(plan_path: Path, records: list[dict], prices: Path, price_columns: list[str],
               sectors_path: Path | None = None) -> dict:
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
        "sector file sha256": (_sha256_file(sectors_path)
                               if sectors_path and Path(sectors_path).exists() else "none"),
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
