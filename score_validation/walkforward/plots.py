"""Static figures for a walk-forward study (PNG, light theme). Needs ``matplotlib``
(``pip install matplotlib``); everything else in the package works without it.

Colors follow a validated categorical order (slot 1 blue, slot 2 orange); text stays in neutral
inks, grids are recessive, marks are thin. Every figure states its sample size so a reader never
mistakes a smoke test for a result.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

BLUE, ORANGE, GRAY = "#257de0", "#f47230", "#9c9c9c"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"


def _mpl():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({
        "figure.facecolor": "white", "axes.facecolor": "white", "savefig.facecolor": "white",
        "axes.edgecolor": GRID, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
        "text.color": INK, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
        "axes.spines.top": False, "axes.spines.right": False, "font.size": 10,
        "axes.titlesize": 11, "axes.titleweight": "bold", "legend.frameon": False,
    })
    return plt


def hypothesis_forest(res: pd.DataFrame, path: Path) -> Path:
    """Estimate and 95% interval (±1.96 Newey-West s.e.) per hypothesis, zero line."""
    plt = _mpl()
    d = res.iloc[::-1].reset_index(drop=True)
    fig, ax = plt.subplots(figsize=(7.5, 0.45 * len(d) + 1.6))
    for i, r in d.iterrows():
        color = BLUE if r["family"] == "primary" else GRAY
        if np.isfinite(r["se"]):
            ax.plot([r["estimate"] - 1.96 * r["se"], r["estimate"] + 1.96 * r["se"]], [i, i],
                    color=color, lw=2, solid_capstyle="round")
        if np.isfinite(r["estimate"]):
            ax.plot(r["estimate"], i, "o", ms=8, color=color, mec="white", mew=2)
    ax.axvline(0, color=INK2, lw=1)
    labels = [f"{r['id']}  {r['score']} → {r['outcome']}  (dates {int(r['n_dates'])})"
              for _, r in d.iterrows()]
    ax.set_yticks(range(len(d)), labels)
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("estimate (IC or coefficient), 95% interval")
    ax.set_title("Pre-registered hypotheses", loc="left")
    fig.text(0.01, 0.01, "blue: primary (Holm-adjusted family) · gray: secondary · "
             "no interval = fewer than 3 matured dates", color=INK2, fontsize=8.5)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path


def cumulative_ic(series: dict[str, pd.Series], path: Path, title: str) -> Path:
    """Running mean of each daily IC series (one line per hypothesis)."""
    plt = _mpl()
    fig, ax = plt.subplots(figsize=(7.5, 3.6))
    for (name, s), color in zip(series.items(), (BLUE, ORANGE)):
        if s.empty:
            continue
        run = s.sort_index().expanding().mean()
        ax.plot(run.index, run.to_numpy(), color=color, lw=2, label=f"{name} (dates {len(s)})")
        ax.annotate(name, (run.index[-1], run.iloc[-1]), xytext=(4, 0),
                    textcoords="offset points", color=INK2, fontsize=9, va="center")
    ax.axhline(0, color=INK2, lw=1)
    ax.set_ylabel("running mean IC")
    ax.set_title(title)
    ax.legend(loc="upper left")
    _date_axis(ax, [i for s in series.values() for i in s.index])
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path


def quintile_panels(panels: list[tuple[str, pd.DataFrame]], path: Path) -> Path:
    """Mean outcome by score quintile, one small panel per (title, table)."""
    plt = _mpl()
    fig, axes = plt.subplots(1, len(panels), figsize=(3.2 * len(panels), 3.2), squeeze=False)
    for ax, (title, q) in zip(axes[0], panels):
        if q.empty:
            ax.text(0.5, 0.5, "not enough dates", ha="center", va="center",
                    transform=ax.transAxes, color=INK2)
        else:
            ax.bar(q["quintile"], q["mean"], width=0.7, color=BLUE, edgecolor="white", linewidth=2)
            ax.axhline(0, color=INK2, lw=1)
            ax.set_xticks(q["quintile"])
            ax.set_xlabel(f"score quintile (dates {int(q['n_dates'].max())})")
        ax.set_title(title, fontsize=10)
        ax.grid(axis="x", visible=False)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path


def _date_axis(ax, dates) -> None:
    """Daily ticks for short spans, automatic ticks otherwise; never ticks inside a day, and a
    one-day padding so a single point does not blow the axis out to years."""
    import matplotlib.dates as mdates
    d = pd.to_datetime(pd.Series(list(dates))).dropna()
    if d.empty:
        return
    lo, hi = d.min() - pd.Timedelta(days=1), d.max() + pd.Timedelta(days=1)
    ax.set_xlim(lo, hi)
    span = (hi - lo).days
    ax.xaxis.set_major_locator(mdates.DayLocator(interval=max(1, span // 6)))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))


def staleness_panels(st: pd.DataFrame, path: Path) -> Path:
    """Per score: share of names tied with another name, and share unchanged since the last date."""
    plt = _mpl()
    scores = list(dict.fromkeys(st["score"]))
    fig, axes = plt.subplots(1, len(scores), figsize=(3.2 * len(scores), 3.0), sharey=True,
                             squeeze=False)
    for ax, sc in zip(axes[0], scores):
        g = st[st["score"] == sc]
        x = pd.to_datetime(g["date"])
        ax.plot(x, g["share_tied"], "-o", color=BLUE, lw=2, ms=5, label="tied with another name")
        ax.plot(x, g["share_unchanged"], "-o", color=ORANGE, lw=2, ms=5,
                label="unchanged since last date")
        ax.set_title(sc, fontsize=10)
        ax.set_ylim(-0.02, 1.02)
        _date_axis(ax, x)
        ax.tick_params(axis="x", labelrotation=45, labelsize=8)
    axes[0][0].set_ylabel("share of names")
    axes[0][0].legend(loc="upper left", fontsize=8)
    fig.suptitle("Coverage and staleness", fontweight="bold", fontsize=11)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path
