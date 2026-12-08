# score-validation-toolkit

Tools for testing whether a stock score or signal predicts what happens next, without
look-ahead and with honest statistics. This is a toolkit, not a model or a strategy: it contains
no scores, no data and no results.

*Türkçe özet aşağıda.*

## Install

```bash
pip install -e ".[dev]"
pytest
```

Requires Python 3.12+, numpy, pandas and scipy.

## Modules

| Module | What it does |
|---|---|
| `score_validation.ic` | Spearman rank IC between a score and the outcome, per period, plus a bootstrap interval and the top-group excess outcome. |
| `score_validation.signals` | Price signals (momentum, short-term returns, volatility, distance from the 52-week high, liquidity), eligibility filters, and a cross-sectional percentile-rank score. Useful as a simple baseline for comparing other scores. |
| `score_validation.windows` | Rolling evaluation windows whose as-of date is strictly before entry, plus weight capping. |
| `score_validation.leakage` | Point-in-time guards: an effective cutoff, a visibility mask that never shows a target its own record, and a provenance check that raises `LeakageError`. |
| `score_validation.ledger` | An append-only, hash-chained log with a code lock, so predictions or scores can be recorded before outcomes are known and checked later for tampering. |
| `score_validation.stats.bootstrap` | Paired (optionally clustered) bootstrap interval for the difference between two variants scored on the same units, and a placebo shuffle. |
| `score_validation.stats.deflated_sharpe` | Probabilistic and deflated Sharpe ratio, which discount a result for the number of variants tried. |
| `score_validation.stats.hac` | OLS with Newey-West (HAC) standard errors. |
| `score_validation.metrics` | Sharpe, Sortino, max drawdown, Calmar, and benchmark-relative return, tracking error, information ratio and beta. |
| `score_validation.data` | Daily price storage on disk, conversion to USD (including minor units such as pence), robust CSV reading and retries. |
| `score_validation.walkforward` | Logs scores into the ledger as they are produced, keeps prices current, and reports coverage and rank IC for the scores whose outcomes have happened. |

## Examples

**Rank IC per period.** Does a higher score come with a higher next-period return?

```python
import numpy as np
import pandas as pd
from score_validation.ic import boot, rank_ic_by_period, top_excess

rng = np.random.default_rng(0)
panel = pd.DataFrame({
    "date": np.repeat(pd.date_range("2025-01-31", periods=12, freq="ME"), 50),
    "score": rng.normal(size=600),
})
panel["fwd_ret"] = 0.01 * panel["score"] + rng.normal(0, 0.05, 600)

ic = rank_ic_by_period(panel, "score", "fwd_ret", "date")  # one value per date
low, high = boot(ic)                                       # 95% interval of the mean IC
excess = top_excess(panel, "score", "fwd_ret", within="date")  # top 10% vs. all
```

**Price-signal baseline.**

```python
from score_validation.signals import ScreenConfig, build_screen

idx = pd.bdate_range("2024-01-01", periods=300)
closes = pd.DataFrame({"AAA": np.linspace(100, 150, 300), "BBB": np.linspace(100, 90, 300)},
                      index=idx)
screen = build_screen(closes, volumes=None, weights={"mom_12_1": 0.7, "ret_3m": 0.3},
                      config=ScreenConfig())
# columns include: ticker, mom_12_1, ret_3m, vol_3m, eligible, excluded_because, score
```

**Windows that cannot see the future.**

```python
from score_validation.windows import window_plan

benchmark = pd.Series(np.linspace(100, 120, 300), index=idx)
for start, entry, end, as_of in window_plan(closes, benchmark, step=20,
                                            window_days=21, min_history_days=253):
    history = closes.loc[:as_of]  # only data known before the window opens
```

**Leakage guards.**

```python
from score_validation.leakage import check_provenance, effective_cutoff, to_ns, visible_mask

cutoff = effective_cutoff("2026-06-10 20:30", lag=pd.Timedelta(hours=1))
ids = np.array(["a", "b", "target"])
known_at = to_ns(["2026-05-01", "2026-06-11", "2026-06-11"])
mask = visible_mask(ids, known_at, cutoff, target_id="target")  # only "a" is visible
used = check_provenance("target", ids[mask])  # raises LeakageError if the target leaked
```

**Tamper-evident log.**

```python
import tempfile
from score_validation.ledger import PredictionLog

log = PredictionLog(tempfile.mkdtemp(), version="v1")
log.append({"logged_at": "2026-01-05T09:00:00+00:00", "event_key": "AAA:2026-01-06", "score": 0.7})
ok, message = log.verify()  # False if any earlier line was edited or deleted
```

**Comparing two variants, and correcting for many trials.**

```python
from score_validation.stats.bootstrap import paired_bootstrap
from score_validation.stats.deflated_sharpe import deflated_sharpe_ratio, per_period_sharpe

# Scores are lower-better: pass negated returns per unit (e.g. per week).
a = {f"w{i}": -r for i, r in enumerate(rng.normal(0.000, 0.02, 52))}
b = {f"w{i}": -r for i, r in enumerate(rng.normal(0.002, 0.02, 52))}
result = paired_bootstrap(a, b)  # result.b_improves: is B reliably better?

returns = rng.normal(0.0005, 0.01, 500)
trial_sharpes = [per_period_sharpe(rng.normal(0, 0.01, 500)) for _ in range(20)]
dsr = deflated_sharpe_ratio(per_period_sharpe(returns), trial_sharpes, n_obs=500)
```

**Regression with autocorrelated errors.**

```python
from score_validation.stats.hac import ols_hac

X = rng.normal(size=(300, 2))
y = X @ np.array([0.5, -0.2]) + rng.normal(0, 0.1, 300)
betas, std_errors = ols_hac(y, X, lags=5)  # intercept is fitted but not returned
```

## Walk-forward logging

Log scores the day they are produced and test them once their outcomes have happened. Records
are hash-chained and stamped with the time they were logged, so a result cannot be back-fitted.

```bash
# put exported scores in data/inbox/ (CSV or JSON, wide or long, see score_validation/walkforward/records.py)
python -m score_validation.walkforward --yahoo-suffix .IS run      # log new scores, refresh prices
python -m score_validation.walkforward --yahoo-suffix .IS report   # coverage and rank IC (needs: pip install yfinance)
python -m score_validation.walkforward verify                      # is the ledger chain intact?
```

Run `run` once a day after the close, for example from cron: `30 19 * * 1-5 cd /path/to/repo && python -m score_validation.walkforward --yahoo-suffix .IS run`.
A computer that is asleep at that time skips the run; the missing day then shows up in the coverage table.

Rules the report enforces: records logged more than `--max-lag-days` after their as-of date are
excluded (a back-filled dump is not walk-forward); the entry price is the first close after the
day a record was logged; only horizons that have fully traded count; the first value logged for
an event is the one that counts. Empty cells are missing data, never 0. With a few weeks of data,
only the 1- and 5-day horizons have enough dates; `n_eff` says how many independent dates a
confidence interval rests on.

A source other than a folder (a database export, an API client) is any object with a `name` and a
`rows()` method returning `(list[ScoreRow], list[str])`.

### Running it every day

```bash
python -m score_validation.walkforward init /srv/walkforward     # layout, example config, plan template
python -m score_validation.walkforward --config /srv/walkforward/walkforward.toml daily
```

`daily` logs new scores from the configured sources (inbox folder, a command such as a database
export, or an HTTP API), refreshes prices, verifies the ledger and evaluates against the locked
plan into `reports/<date>/` with a `run.json` for monitoring. A `Dockerfile` and cron/systemd
examples are included; [docs/OPERATIONS.md](docs/OPERATIONS.md) is the runbook (connecting
sources, locking a plan, monitoring, hand-over, troubleshooting).

### Prices without yfinance

`scripts/fetch_prices.py` downloads daily bars from Yahoo's chart endpoint with the standard
library only (split- and dividend-adjusted closes, plus raw bars and dividend/split events), and
`scripts/install_price_schedule.sh` runs it on weekdays with launchd on macOS. A shorter or older
download never overwrites a longer file.

### Pre-registered evaluation

Write the plan before looking at outcomes, record its SHA-256 in [PREREGISTRATIONS.md](PREREGISTRATIONS.md),
then evaluate against it:

```bash
python -m score_validation.walkforward --yahoo-suffix .IS --tz Europe/Istanbul \
    evaluate --plan data/prereg/plan.json --out data/reports/latest --sectors data/meta/sectors.csv --plots
```

The plan (JSON) fixes which snapshots count (first/last as-of date, earliest observation time,
same-day only), the entry rule, and the primary and secondary hypotheses. Two kinds are supported:
`ic` (mean daily Spearman IC) and `incremental` (Fama-MacBeth coefficient of the score after a
baseline such as past volatility; use `model: "loglin"` for volatility or `"rank_poly3"` for
returns, because a plain rank-on-rank control lets a score that merely re-measures the baseline
look informative, see `test_null_size_of_incremental_models`). Inference is a Newey-West t-test of
the daily series (lag = horizon - 1) with Holm adjustment across the primary family; the family is
the plan's primary list, so a primary that cannot be computed yet still counts (as p = 1). The
output folder holds `report.md`, `manifest.json`, CSVs (hypotheses, exploratory IC grid,
sector-neutral IC, quintiles, staleness) and, with `--plots` and matplotlib, four PNG figures. The
report also checks the price files (bars that are not finite and positive or whose close lies
outside the day's range) and lists weekdays on which no price file has a bar, for a person to
confirm as exchange holidays.

Three options keep repeated looks honest:

- `--blind`: a quality-only report for routine checks (coverage, maturity, price and calendar
  checks, staleness). Estimates, p-values, verdicts and exploratory tables are not written.
- `--cutoff YYYY-MM-DD`: only records logged and price bars dated on or before that day, so a read
  produced late, or reproduced months later, sees the same data.
- `--official --cutoff ... --registry PREREGISTRATIONS.md`: a formal read. Refused (exit code 4,
  nothing written) unless the ledger chain is intact, the output folder is new, and the plan's
  SHA-256 is in the registry. The plan, sector file and price files used are copied to
  `inputs/` next to the report.

## Credit

These tools were developed during the Bocconi team's work for the Bloomberg Global Trading
Challenge 2026. Team: Defne Deren Köse, Christina Christodoulou, Zeynep Dide Cavus, Antonios
Papatzanakis.
[PROVENANCE.md](PROVENANCE.md) lists where every file came from and what was changed.

This repository contains no market data. Price files are written by the user, locally, and
`data/` is ignored by git.

---

## Türkçe özet

Bir hisse skorunun ya da sinyalinin sonraki getiriyi tahmin edip etmediğini, geleceği görmeden ve
sağlam istatistiklerle test etmek için araç seti. Model ya da strateji değildir; içinde skor, veri
veya sonuç yoktur.

| Modül | Ne yapar |
|---|---|
| `ic` | Skor ile sonuç arasında dönem bazında Spearman rank IC, bootstrap aralığı, en iyi grubun fazla getirisi |
| `signals` | Fiyat sinyalleri, uygunluk filtreleri ve kesitsel yüzdelik sıra skoru (karşılaştırma için basit taban çizgisi) |
| `windows` | Giriş gününden önceki veriyle sınırlı kayan değerlendirme pencereleri, ağırlık sınırı |
| `leakage` | Zaman noktası korumaları: efektif kesim zamanı, hedefin kendi kaydını gizleme, provenance kontrolü |
| `ledger` | Ekleme-yalnız, hash zincirli kayıt ve kod kilidi |
| `stats.bootstrap` | İki varyant için eşleştirilmiş (isteğe bağlı kümeli) bootstrap ve plasebo |
| `stats.deflated_sharpe` | Denenen varyant sayısına göre düzeltilmiş Sharpe (PSR, DSR) |
| `stats.hac` | Newey-West standart hatalı OLS |
| `metrics` | Mutlak ve benchmark'a göre performans ölçüleri |
| `data` | Fiyat saklama, USD'ye çevirme, CSV okuma, yeniden deneme |

Kullanım örnekleri yukarıdaki İngilizce bölümde.

**Walk-forward kayıt:** `python -m score_validation.walkforward run` skorları günlük kaydeder
(`data/inbox/` içindeki CSV/JSON dosyalarından), fiyatları günceller; `report` olgunlaşmış skorların
kapsama ve rank IC raporunu verir; `verify` hash zincirini doğrular. Geriye dönük doldurulmuş
kayıtlar (as-of tarihinden 1 günden fazla sonra loglananlar) varsayılan olarak dışarıda bırakılır.
`evaluate`, sonuçlara bakmadan önce yazılıp hash'i [PREREGISTRATIONS.md](PREREGISTRATIONS.md)'ye
kaydedilen bir plana (JSON) göre değerlendirir: Newey-West t testi, Holm düzeltmesi, artımlı
(Fama-MacBeth) testler, sektör-nötr IC, quintile'lar, bayatlık ölçüleri ve isteğe bağlı grafikler.

**Kaynak ve emek:** Bu araçlar, Bocconi takımının Bloomberg Global Trading Challenge 2026 çalışması
sırasında geliştirildi. Takım: Defne Deren Köse, Christina Christodoulou, Zeynep Dide Cavus,
Antonios Papatzanakis. Her dosyanın kaynağı ve yapılan değişiklikler [PROVENANCE.md](PROVENANCE.md) dosyasında.
