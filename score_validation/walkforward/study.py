"""Evaluate logged scores against a locked pre-registration plan.

Everything here returns plain DataFrames, so the CLI, the plots and the tests read the same
numbers.

The plan is a JSON file (see ``PREREGISTRATIONS.md``). It fixes, before outcomes are seen:

* which snapshots count (first/last as-of date, earliest observation time on the as-of day,
  same-day only, one snapshot per day);
* the entry rule, the primary and secondary hypotheses, the sidedness and the multiplicity
  adjustment.

Statistics:

* ``ic`` hypotheses: mean over dates of the daily cross-sectional Spearman IC;
* ``incremental`` hypotheses: mean over dates of the score's coefficient in a daily regression
  that controls for a baseline (Fama-MacBeth); see ``daily_incremental`` for the models;
* inference: t-statistic of the mean with Newey-West standard errors, lag = horizon - 1, and a
  Student-t p-value with (dates - 1) degrees of freedom; or, with ``"inference":
  "ticker_permutation"`` on a hypothesis, a permutation p-value for that t (use it whenever
  outcomes overlap, i.e. horizon > 1: the t-test over-rejects there in small samples).
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats as sps

SMOKE_N_EFF = 10


# --- plan and sample ---------------------------------------------------------------------------
def load_plan(path: str | Path) -> dict:
    return parse_plan(Path(path).read_text(encoding="utf-8"), path)


def parse_plan(text: str, path: str | Path = "<plan>") -> dict:
    """A plan from its JSON text (so a caller can hash and parse the same bytes)."""
    plan = json.loads(text)
    for key in ("sample", "entry", "primary"):
        if key not in plan:
            raise ValueError(f"plan {path} has no '{key}' section")
    return plan


def snapshot_panel(records: list[dict], plan: dict) -> pd.DataFrame:
    """One row per (date, ticker) with one column per score, after the plan's sample rules.

    A snapshot counts for as-of date d only if it was observed on d itself (``same_day_only``)
    at or after ``min_observed_time``, and was written to the ledger no more than
    ``max_log_lag_days`` (default 0: the same calendar day in the plan's ``timezone``) after d.
    The second rule matters for sources whose ``date`` is the time a score was *produced*
    (a database): a score fetched the next morning is not walk-forward. Of several snapshots,
    the last observed one is kept.

    ``sample.exceptions`` lists single snapshots, each named by ``asof`` and the exact
    ``observed_at`` string in the ledger, that an amended plan admits although they break the
    three timing rules above (for example a reading taken after midnight when the scheduled one
    failed). Nothing else about them is relaxed: ticker list and date range still apply. Each
    exception must say why in ``reason``; an exception that matches no record changes nothing.
    """
    s = plan["sample"]
    rows = [r for r in records if "event_key" in r and "observed_at" in r]
    if not rows:
        return pd.DataFrame(columns=["date", "ticker"])
    df = pd.DataFrame(rows)
    df["observed"] = pd.to_datetime(df["observed_at"])
    df["date"] = pd.to_datetime(df["asof"]).dt.normalize()
    keep = pd.Series(True, index=df.index)
    admitted = pd.Series(False, index=df.index)
    for ex in s.get("exceptions") or []:
        if not ex.get("reason"):
            raise ValueError(f"plan exception {ex!r} has no 'reason'")
        admitted |= ((df["date"] == pd.Timestamp(ex["asof"]))
                     & (df["observed_at"].astype(str) == str(ex["observed_at"])))
    if s.get("same_day_only", True):
        keep &= df["observed"].dt.normalize() == df["date"]
    if s.get("min_observed_time"):
        hh, mm = (int(x) for x in s["min_observed_time"].split(":"))
        minutes = df["observed"].dt.hour * 60 + df["observed"].dt.minute
        keep &= minutes >= hh * 60 + mm
    if "logged_at" in df:
        tz = plan.get("timezone", "UTC")
        logged_day = (pd.to_datetime(df["logged_at"], utc=True).dt.tz_convert(tz)
                      .dt.tz_localize(None).dt.normalize())
        lag = (logged_day - df["date"]).dt.days
        keep &= (lag >= 0) & (lag <= int(s.get("max_log_lag_days", 0)))
    keep |= admitted
    if s.get("tickers"):
        keep &= df["ticker"].isin(list(s["tickers"]))
    if s.get("first_asof"):
        keep &= df["date"] >= pd.Timestamp(s["first_asof"])
    if s.get("last_asof"):
        keep &= df["date"] <= pd.Timestamp(s["last_asof"])
    df = df[keep]
    if df.empty:
        return pd.DataFrame(columns=["date", "ticker"])
    order = "observed"
    pick = (df.sort_values(order).groupby(["date", "ticker", "score"]).tail(1)
            if s.get("daily", "last") == "last"
            else df.sort_values(order).groupby(["date", "ticker", "score"]).head(1))
    wide = pick.pivot_table(index=["date", "ticker"], columns="score", values="value",
                            aggfunc="last").reset_index()
    wide.columns.name = None
    return wide.sort_values(["date", "ticker"]).reset_index(drop=True)


# --- outcomes and baselines --------------------------------------------------------------------
def attach_outcomes(
    snap: pd.DataFrame,
    closes: pd.DataFrame,
    *,
    horizons: tuple[int, ...] = (1, 5, 20),
    entry: str = "same_close",
    ticker_to_price: dict[str, str] | None = None,
    past_vol: int = 60,
    mom: tuple[int, int] = (252, 21),
    ret_short: int = 20,
    highs: pd.DataFrame | None = None,
    lows: pd.DataFrame | None = None,
    past_pvol: int = 20,
    atr: int = 14,
) -> pd.DataFrame:
    """Add entry date, forward returns/volatility/drawdown and price baselines to each row.

    ``closes`` is dates x price columns of adjusted closes. With ``same_close`` the entry is the
    close of the as-of day itself (a row is dropped if that day did not trade); with
    ``next_close`` it is the first close after it. Baselines use prices up to and including the
    entry day only. Forward values are NaN until the horizon has fully traded.

    With ``highs`` and ``lows`` (same layout, adjusted by the same factor as the closes) it also
    adds range-based measures. A day's Parkinson variance is ln(high/low)^2 / (4 ln 2);
    ``fwd_pvol_<h>`` is the square root of its mean over the h days after entry, ``past_pvol``
    the same over the ``past_pvol`` days ending on the entry day, and ``atr_pct`` the mean true
    range of the last ``atr`` days divided by the entry close. Days with a missing or
    non-positive high/low make the value NaN.
    """
    if entry not in {"same_close", "next_close"}:
        raise ValueError("entry must be 'same_close' or 'next_close'")
    out = []
    for ticker, g in snap.groupby("ticker"):
        col = (ticker_to_price or {}).get(ticker, ticker)
        if col not in closes.columns:
            continue
        px = closes[col].dropna().sort_index()
        if px.empty:
            continue
        idx = px.index
        vals = px.to_numpy(float)
        logr = np.diff(np.log(vals), prepend=np.nan)
        simple = np.concatenate([[np.nan], vals[1:] / vals[:-1] - 1])
        g = g.copy()
        dates = g["date"].to_numpy()
        if entry == "same_close":
            pos = idx.searchsorted(dates, side="left")
            ok = (pos < len(idx)) & (idx[np.minimum(pos, len(idx) - 1)] == g["date"].to_numpy())
        else:
            pos = idx.searchsorted(dates, side="right")
            ok = pos < len(idx)
        g, pos = g[ok], pos[ok]
        if g.empty:
            continue
        g["entry_date"] = idx[pos]
        n = len(vals)
        for h in horizons:
            fr = np.full(len(pos), np.nan)
            fv = np.full(len(pos), np.nan)
            dd = np.full(len(pos), np.nan)
            for i, p in enumerate(pos):
                if p + h < n:
                    fr[i] = vals[p + h] / vals[p] - 1
                    path = vals[p:p + h + 1]
                    dd[i] = float(np.min(path / np.maximum.accumulate(path)) - 1)
                    if h >= 3:
                        fv[i] = float(np.std(simple[p + 1:p + h + 1], ddof=1))
            g[f"fwd_ret_{h}"] = fr
            g[f"fwd_abs_{h}"] = np.abs(fr)
            g[f"fwd_vol_{h}"] = fv
            g[f"fwd_dd_{h}"] = dd
        pv = np.full(len(pos), np.nan)
        mm = np.full(len(pos), np.nan)
        rs = np.full(len(pos), np.nan)
        for i, p in enumerate(pos):
            if p - past_vol + 1 >= 1:
                pv[i] = float(np.std(logr[p - past_vol + 1:p + 1], ddof=1))
            if p - mom[0] >= 0:
                mm[i] = vals[p - mom[1]] / vals[p - mom[0]] - 1
            if p - ret_short >= 0:
                rs[i] = vals[p] / vals[p - ret_short] - 1
        g["past_vol"], g["mom"], g["ret_short"] = pv, mm, rs
        if highs is not None and lows is not None and col in highs and col in lows:
            hi = highs[col].reindex(idx).to_numpy(float)
            lo = lows[col].reindex(idx).to_numpy(float)
            okr = np.isfinite(hi) & np.isfinite(lo) & (hi > 0) & (lo > 0) & (hi >= lo)
            pk = np.where(okr, np.log(np.where(okr, hi, 1) / np.where(okr, lo, 1)) ** 2
                          / (4 * math.log(2)), np.nan)
            prev = np.concatenate([[np.nan], vals[:-1]])
            tr = np.where(okr, np.nanmax(np.vstack([hi - lo, np.abs(hi - prev),
                                                    np.abs(lo - prev)]), axis=0), np.nan)
            for h in horizons:
                fp = np.full(len(pos), np.nan)
                for i, p in enumerate(pos):
                    if p + h < n:
                        w = pk[p + 1:p + h + 1]
                        if np.all(np.isfinite(w)):
                            fp[i] = float(np.sqrt(w.mean()))
                g[f"fwd_pvol_{h}"] = fp
            pp = np.full(len(pos), np.nan)
            at = np.full(len(pos), np.nan)
            for i, p in enumerate(pos):
                if p - past_pvol + 1 >= 0:
                    w = pk[p - past_pvol + 1:p + 1]
                    if np.all(np.isfinite(w)):
                        pp[i] = float(np.sqrt(w.mean()))
                if p - atr + 1 >= 1:
                    w = tr[p - atr + 1:p + 1]
                    if np.all(np.isfinite(w)) and vals[p] > 0:
                        at[i] = float(w.mean() / vals[p])
            g["past_pvol"], g["atr_pct"] = pp, at
        out.append(g)
    if not out:
        return pd.DataFrame()
    return pd.concat(out).sort_values(["date", "ticker"]).reset_index(drop=True)


# --- inference --------------------------------------------------------------------------------
@dataclass(frozen=True)
class MeanTest:
    n: int
    mean: float
    se: float
    t: float
    p_two: float

    def p(self, sided: str = "two", expected_sign: int = 1) -> float:
        if sided == "two" or not math.isfinite(self.t):
            return self.p_two
        tt = self.t * (1 if expected_sign >= 0 else -1)
        return float(sps.t.sf(tt, self.n - 1))


def nw_mean_test(x, lag: int = 0) -> MeanTest:
    """Mean of a series and its Newey-West (Bartlett kernel) standard error, with the n/(n-1)
    correction so that ``lag=0`` reproduces the one-sample t-test."""
    v = np.asarray(x, float)
    v = v[np.isfinite(v)]
    n = len(v)
    if n < 3:
        return MeanTest(n, float(v.mean()) if n else math.nan, math.nan, math.nan, math.nan)
    m = v.mean()
    e = v - m
    lrv = e @ e / n
    for k in range(1, min(lag, n - 1) + 1):
        lrv += 2 * (1 - k / (lag + 1)) * (e[k:] @ e[:-k]) / n
    lrv *= n / (n - 1)          # small-sample correction: lag 0 equals the classical t-test
    se = math.sqrt(max(lrv, 0.0) / n)
    t = m / se if se > 0 else math.nan
    p = float(2 * sps.t.sf(abs(t), n - 1)) if math.isfinite(t) else math.nan
    return MeanTest(n, float(m), se, t, p)


def holm(pvalues: list[float], m: int | None = None) -> list[float]:
    """Holm step-down adjusted p-values. NaN entries stay NaN.

    ``m`` is the size of the family. By default it is the number of finite p-values; pass the
    number of hypotheses the plan names to keep the family fixed: a hypothesis that cannot be
    computed yet (too few matured dates) then still counts, as if its p-value were 1, so the
    others are not adjusted over a smaller family than the one that was registered.
    """
    idx = [i for i, p in enumerate(pvalues) if p is not None and math.isfinite(p)]
    order = sorted(idx, key=lambda i: pvalues[i])
    m = len(order) if m is None else int(m)
    if m < len(order):
        raise ValueError("family size m is smaller than the number of p-values")
    adj = [math.nan] * len(pvalues)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * pvalues[i]))
        adj[i] = running
    return adj


def lag1_autocorr(x) -> float:
    """First-order autocorrelation of a daily series (NaN below 4 values). A diagnostic for
    serial dependence in daily IC series of 1-day hypotheses; it does not change any p-value."""
    v = np.asarray(x, float)
    v = v[np.isfinite(v)]
    if len(v) < 4 or v[:-1].std() == 0 or v[1:].std() == 0:
        return math.nan
    return float(np.corrcoef(v[:-1], v[1:])[0, 1])


def _rank01(s: pd.Series) -> pd.Series:
    n = s.notna().sum()
    if n < 2:
        return s * np.nan
    return (s.rank(method="average") - 1) / (n - 1)


def daily_ic(panel: pd.DataFrame, score: str, outcome: str, min_names: int) -> pd.Series:
    def one(g):
        d = g[[score, outcome]].dropna()
        if len(d) < min_names or d[score].nunique() < 2 or d[outcome].nunique() < 2:
            return np.nan
        return d[score].corr(d[outcome], method="spearman")
    return panel.groupby("date")[[score, outcome]].apply(one).dropna()


def daily_incremental(panel: pd.DataFrame, score: str, outcome: str, control: str,
                      min_names: int, model: str = "loglin") -> pd.Series:
    """Per date, the coefficient on rank(score) after controlling for ``control``.

    ``model="loglin"``: OLS of log(outcome) on log(control) and rank(score); for positive
    quantities such as volatility, where the relation is close to log-linear.
    ``model="rank_poly3"``: OLS of rank(outcome) on a cubic in rank(control) and rank(score).
    ``model="rank"``: rank(outcome) on rank(control) and rank(score). In simulations this one
    credits a score that only re-measures the control with part of the control's non-linear
    effect (false-positive rates far above the nominal level), so prefer the other two.
    Ranks are scaled to [0, 1]. A date where score and control are collinear gives NaN.
    """
    def one(g):
        d = g[[score, outcome, control]].dropna()
        if model == "loglin":
            d = d[(d[outcome] > 0) & (d[control] > 0)]
        if len(d) < min_names or d[score].nunique() < 2:
            return np.nan
        s = _rank01(d[score]).to_numpy()
        if model == "loglin":
            y = np.log(d[outcome].to_numpy())
            cols = [np.log(d[control].to_numpy())]
        elif model in ("rank", "rank_poly3"):
            y = _rank01(d[outcome]).to_numpy()
            c = _rank01(d[control]).to_numpy()
            cols = [c] if model == "rank" else [c, c ** 2, c ** 3]
        else:
            raise ValueError(f"unknown model {model!r}")
        X = np.column_stack([np.ones(len(d)), *cols, s])
        if np.linalg.matrix_rank(X) < X.shape[1]:
            return np.nan
        beta, *_ = np.linalg.lstsq(X, y, rcond=None)
        return float(beta[-1])
    return panel.groupby("date")[[score, outcome, control]].apply(one).dropna()


def sector_neutral_ic(panel: pd.DataFrame, score: str, outcome: str, sectors: dict[str, str],
                      min_names: int) -> pd.Series:
    """Daily IC after subtracting each sector's mean rank of score and outcome."""
    p = panel.assign(sector=panel["ticker"].map(sectors).fillna("?"))

    def one(g):
        d = g[[score, outcome, "sector"]].dropna()
        if len(d) < min_names:
            return np.nan
        a = d[score].rank() - d.assign(r=d[score].rank()).groupby("sector")["r"].transform("mean")
        b = d[outcome].rank() - d.assign(r=d[outcome].rank()).groupby("sector")["r"].transform("mean")
        if a.std() == 0 or b.std() == 0:
            return np.nan
        return a.corr(b)
    return p.groupby("date")[[score, outcome, "sector"]].apply(one).dropna()


# --- permutation inference --------------------------------------------------------------------
def _coef(kind: str, model: str, s: np.ndarray, y: np.ndarray, c: np.ndarray | None) -> float:
    """One date's statistic from plain arrays; mirrors ``daily_ic`` / ``daily_incremental``."""
    if len(np.unique(s)) < 2:
        return np.nan
    n = len(s)
    rs = (sps.rankdata(s) - 1) / (n - 1)
    if kind == "ic":
        if len(np.unique(y)) < 2:
            return np.nan
        return float(np.corrcoef(rs, sps.rankdata(y))[0, 1])
    if model == "loglin":
        yy, cols = np.log(y), [np.log(c)]
    else:
        yy = (sps.rankdata(y) - 1) / (n - 1)
        rc = (sps.rankdata(c) - 1) / (n - 1)
        cols = [rc] if model == "rank" else [rc, rc ** 2, rc ** 3]
    X = np.column_stack([np.ones(n), *cols, rs])
    if np.linalg.matrix_rank(X) < X.shape[1]:
        return np.nan
    return float(np.linalg.lstsq(X, yy, rcond=None)[0][-1])


def permutation_test(panel: pd.DataFrame, h: dict, min_names: int, lag: int,
                     n_perm: int = 2000, seed: int = 0) -> tuple[float, float]:
    """(observed Newey-West t, permutation p-value) for one hypothesis.

    The ticker labels of the score are permuted, with the same permutation on every date, and
    the Newey-West t of the daily series is recomputed. This keeps each score series' own
    persistence and the overlap of the outcomes, and only breaks the link between which name
    has which score. In simulations on real prices the plain Newey-West t-test with overlapping
    5-day outcomes rejected a no-information score 13-23% of the time at a nominal 5%; this
    test stayed at or below 5%. Two-sided: p = (1 + #{|t_perm| >= |t_obs|}) / (n_perm + 1).
    """
    outcome = f"{h['outcome']}_{h['horizon']}"
    kind, model, control = h["kind"], h.get("model", "rank"), h.get("control")
    cols = [h["score"], outcome] + ([control] if kind == "incremental" else [])
    if panel.empty or any(c not in panel for c in cols):
        return np.nan, np.nan
    wide = {c: panel.pivot(index="date", columns="ticker", values=c) for c in cols}
    S = wide[h["score"]].to_numpy(float)
    Y = wide[outcome].to_numpy(float)
    C = wide[control].to_numpy(float) if kind == "incremental" else None
    base = np.isfinite(Y)
    if C is not None:
        base &= np.isfinite(C)
        if model == "loglin":
            base &= (Y > 0) & (C > 0)

    def tstat(Sm: np.ndarray) -> float:
        vals = []
        for t in range(Sm.shape[0]):
            m = base[t] & np.isfinite(Sm[t])
            if m.sum() < min_names:
                continue
            v = _coef(kind, model, Sm[t, m], Y[t, m], C[t, m] if C is not None else None)
            if np.isfinite(v):
                vals.append(v)
        return nw_mean_test(np.array(vals), lag).t

    t_obs = tstat(S)
    if not math.isfinite(t_obs):
        return t_obs, np.nan
    rng = np.random.default_rng(seed)
    hits = 1
    for _ in range(n_perm):
        tb = tstat(S[:, rng.permutation(S.shape[1])])
        hits += math.isfinite(tb) and abs(tb) >= abs(t_obs)
    return t_obs, hits / (n_perm + 1)


# --- hypothesis evaluation --------------------------------------------------------------------
def _series_for(h: dict, panels: dict[str, pd.DataFrame], min_names: int) -> pd.Series:
    panel = panels[h.get("entry", "primary")]
    outcome = f"{h['outcome']}_{h['horizon']}"
    if panel.empty or outcome not in panel or h["score"] not in panel:
        return pd.Series(dtype=float)
    if h["kind"] == "ic":
        return daily_ic(panel, h["score"], outcome, min_names)
    if h["kind"] == "incremental":
        return daily_incremental(panel, h["score"], outcome, h["control"], min_names,
                                 model=h.get("model", "rank"))
    raise ValueError(f"unknown hypothesis kind {h['kind']!r}")


def evaluate_plan(plan: dict, panels: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """One row per primary and secondary hypothesis. ``panels`` maps 'primary' and the entry
    names used by secondary hypotheses (e.g. 'next_close') to outcome panels."""
    min_names = plan["sample"].get("min_names", 20)
    sided = plan.get("sided", "two")
    alpha = plan.get("alpha", 0.05)
    rows = []
    for family in ("primary", "secondary"):
        for h in plan.get(family, []):
            s = _series_for(h, panels, min_names)
            lag = max(int(h["horizon"]) - 1, 0)
            mt = nw_mean_test(s.to_numpy(), lag)
            n_eff = len(s) / int(h["horizon"])
            p = mt.p(sided, h.get("expected_sign", 1))
            inference = h.get("inference", "nw_t")
            if inference == "ticker_permutation":
                _, p = permutation_test(panels[h.get("entry", "primary")], h, min_names, lag,
                                        n_perm=int(plan.get("permutations", 2000)),
                                        seed=int(plan.get("seed", 0)) + len(rows))
            elif inference != "nw_t":
                raise ValueError(f"unknown inference {inference!r}")
            rows.append({
                "family": family, "id": h["id"], "kind": h["kind"], "score": h["score"],
                "outcome": f"{h['outcome']}_{h['horizon']}", "entry": h.get("entry", plan["entry"]["primary"]),
                "n_dates": mt.n, "n_eff": n_eff, "estimate": mt.mean, "se": mt.se, "t": mt.t,
                "p": p, "inference": inference, "expected_sign": h.get("expected_sign", 1),
                "ic_ac1": lag1_autocorr(s.to_numpy()),
            })
    res = pd.DataFrame(rows)
    if res.empty:
        return res
    prim = res["family"] == "primary"
    res["p_holm"] = np.nan
    if plan.get("adjust", "holm") == "holm":
        # The family is the plan's primary list, fixed in advance: a primary that is not
        # computable yet still counts in m (see ``holm``).
        res.loc[prim, "p_holm"] = holm(res.loc[prim, "p"].tolist(), m=int(prim.sum()))
    else:
        res.loc[prim, "p_holm"] = res.loc[prim, "p"]

    def verdict(r):
        if r["n_dates"] < 3:
            return "not enough matured dates"
        label = "smoke test" if r["n_eff"] < SMOKE_N_EFF else "result"
        p = r["p_holm"] if r["family"] == "primary" else r["p"]
        if not math.isfinite(p):
            return f"{label}: not computable"
        if p >= alpha:
            return f"{label}: not distinguishable from zero with this sample"
        sign_ok = np.sign(r["estimate"]) == np.sign(r["expected_sign"])
        return f"{label}: significant, {'expected' if sign_ok else 'OPPOSITE'} sign"
    res["verdict"] = res.apply(verdict, axis=1)
    return res


# --- exploratory and data quality -------------------------------------------------------------
def ic_grid(panel: pd.DataFrame, scores: list[str], horizons: tuple[int, ...],
            min_names: int) -> pd.DataFrame:
    rows = []
    for sc in scores:
        for h in horizons:
            for oc in ("fwd_ret", "fwd_vol", "fwd_dd"):
                col = f"{oc}_{h}"
                if col not in panel or (oc == "fwd_vol" and h < 3):
                    continue
                s = daily_ic(panel, sc, col, min_names)
                mt = nw_mean_test(s.to_numpy(), max(h - 1, 0))
                rows.append({"score": sc, "outcome": col, "n_dates": mt.n, "n_eff": mt.n / h,
                             "mean_ic": mt.mean, "se": mt.se, "t": mt.t, "p": mt.p_two,
                             "ic_ir": (s.mean() / s.std()) if len(s) > 2 and s.std() > 0 else np.nan})
    return pd.DataFrame(rows)


def quintile_means(panel: pd.DataFrame, score: str, outcome: str, q: int = 5,
                   min_names: int = 20) -> pd.DataFrame:
    """Mean outcome per score quintile (1 = lowest), averaged over dates."""
    parts = []
    for d, g in panel.groupby("date"):
        g = g[[score, outcome]].dropna()
        if len(g) < min_names:
            continue
        r = g[score].rank(method="average", pct=True)
        b = np.ceil(r * q).clip(1, q).astype(int)
        parts.append(g.groupby(b)[outcome].mean().rename(d))
    if not parts:
        return pd.DataFrame(columns=["quintile", "mean", "n_dates"])
    m = pd.concat(parts, axis=1)
    return pd.DataFrame({"quintile": m.index, "mean": m.mean(axis=1).to_numpy(),
                         "n_dates": m.notna().sum(axis=1).to_numpy()})


def staleness(snap: pd.DataFrame, scores: list[str]) -> pd.DataFrame:
    """Per date and score: share of names whose value is unchanged since the previous date, share
    sharing a value with at least one other name, the largest such group, and the Spearman
    autocorrelation of the score's ranks with the previous date."""
    rows = []
    dates = sorted(snap["date"].unique())
    for sc in scores:
        prev = None
        for d in dates:
            cur = snap.loc[snap["date"] == d].set_index("ticker")[sc].dropna()
            counts = cur.value_counts()
            rec = {"date": pd.Timestamp(d).date(), "score": sc, "n": len(cur),
                   "share_tied": float((cur.map(counts) > 1).mean()) if len(cur) else np.nan,
                   "largest_tie": int(counts.max()) if len(counts) else 0,
                   "tie_value": float(counts.idxmax()) if len(counts) and counts.max() > 1 else np.nan,
                   "share_unchanged": np.nan, "rank_autocorr": np.nan}
            if prev is not None:
                common = cur.index.intersection(prev.index)
                if len(common):
                    rec["share_unchanged"] = float((cur[common] == prev[common]).mean())
                    if len(common) > 2:
                        rec["rank_autocorr"] = cur[common].corr(prev[common], method="spearman")
            rows.append(rec)
            prev = cur
    return pd.DataFrame(rows)
