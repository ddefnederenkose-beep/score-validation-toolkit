# Provenance

Where each file came from, and what was changed. Status is one of:

- **Copied as is** (*olduğu gibi kopyalandı*): logic unchanged; only import paths, docstrings,
  comments or error-message wording changed.
- **Partly taken / adapted** (*parçası alındı / uyarlandı*): some functions taken from a larger
  file; project-specific parts removed and names generalised, logic of what was kept unchanged
  except where listed.
- **New code** (*yeni kod*): written for this repository.

## Source repositories

| Name | What it is | Revision used |
|---|---|---|
| `bocconi-gtc` | The Bocconi team's private repository for the Bloomberg Global Trading Challenge 2026 | branch `main` @ `563143f1`; branch `backtest-selection` @ `262db6cc` |
| `earnings-engine` | A private research repository (earnings-reaction forecasting) | branch `main` @ `f346931` |

The commit given per file below is the last commit that changed that file in the source
repository. Files present on both `bocconi-gtc` branches were identical on both unless noted.

Some `bocconi-gtc` files were themselves ported from earlier projects. Their headers say so
(`agenthon-t2@6b6baad`, `Liquidity-Arena@50250a9`, `exp-markets@9047006`), and those lines are
kept unchanged.

## Package files

| File | Status | Source (repo, branch, file @ commit) | Changes |
|---|---|---|---|
| `score_validation/stats/bootstrap.py` | Copied as is | bocconi-gtc, main = backtest-selection, `src/gtc/stats/paired_bootstrap.py` @ `8a7bb3a3` | One docstring line generalised. Upstream header (`agenthon-t2@6b6baad`) kept. |
| `score_validation/stats/deflated_sharpe.py` | Copied as is | bocconi-gtc, both branches, `src/gtc/risk/deflated_sharpe.py` @ `102994b8` | Docstrings: "GTC note/addition" wording generalised; reference to `gtc.risk.metrics` now `score_validation.metrics`. Upstream header (`Liquidity-Arena@50250a9`) kept. |
| `score_validation/metrics.py` | Copied as is | bocconi-gtc, both branches, `src/gtc/risk/metrics.py` @ `8a7bb3a3` | Module docstring and one section comment: competition and benchmark names replaced by "a benchmark". Upstream header (`Liquidity-Arena@50250a9`) kept. |
| `score_validation/data/bars.py` | Partly taken / adapted | bocconi-gtc, both branches, `src/gtc/data/bars.py` @ `8a7bb3a3`; `QuoteMeta` from `src/gtc/data/yahoo_prices.py` @ `102994b8` | `QuoteMeta` moved here (its docstring generalised) so the store does not depend on a price fetcher; the fetcher itself was not taken. Upstream header (`exp-markets@9047006`) kept. |
| `score_validation/data/store.py` | Copied as is | bocconi-gtc, both branches, `src/gtc/data/store.py` @ `c92e2916` | Imports (`QuoteMeta` now from `bars`). Module docstring and three error messages no longer point to a fetch script that is not part of this package. |
| `score_validation/data/fx.py` | Copied as is | bocconi-gtc, **main**, `src/gtc/data/fx.py` @ `df3be82a` | One docstring line generalised. (The `main` version was used; it is newer than `backtest-selection`'s.) |
| `score_validation/data/csvio.py` | Copied as is | bocconi-gtc, both branches, `src/gtc/csvio.py` @ `102994b8` | Docstring: example file types and an example column name generalised. Moved from the package root into `data/`. |
| `score_validation/data/retry.py` | Copied as is | bocconi-gtc, both branches, `src/gtc/data/retry.py` @ `102994b8` | Import path only. |
| `score_validation/signals.py` | Partly taken / adapted | bocconi-gtc, **main**, `src/gtc/screen.py` @ `6490ae3a` | See [signals.py](#signalspy) below. |
| `score_validation/windows.py` | Partly taken / adapted | bocconi-gtc, both branches, `src/gtc/rolling.py` @ `fafeb24d` | See [windows.py](#windowspy) below. |
| `score_validation/ic.py` | Partly taken / adapted | earnings-engine, main, `scripts/backtest_v1.py` @ `ea483f5` | See [ic.py](#icpy) below. |
| `score_validation/ledger.py` | Partly taken / adapted | earnings-engine, main, `src/earnings/predlog.py` @ `ce3ddad` | `PredictionLog.scoreable()` removed (it joined the log to one specific event source). The docstring bullet describing it now states the scoring rule generally. Everything else unchanged. |
| `score_validation/stats/hac.py` | Partly taken / adapted | earnings-engine, main, `src/earnings/exposure.py` @ `9267ce2` | Only `ols_hac`, unchanged; new module docstring. The factor-exposure code around it was not taken. |
| `score_validation/leakage.py` | New code | Adapted from the pattern in earnings-engine, main, `src/earnings/features.py` @ `ce3ddad` (`FeatureBuilder.build`, `LeakageError`, `_ns`) and `src/earnings/clock.py` @ `ce3ddad` (`to_utc`) | Generic functions for the same rules: effective cutoff, visibility mask (with optional duplicate-record rule), provenance check. |
| `pyproject.toml`, `.gitignore`, `README.md`, `PROVENANCE.md`, `__init__.py` files | New code | — | — |

### signals.py

Taken unchanged: `price_signals`, `_ret`, `TRADING_DAYS`, and the bodies of the exclusion loop and
the percentile-rank scoring loop from `build_screen`.

Removed (project-specific): the security universe and the fund filter; identifier, name, country,
currency and sector columns; analyst-estimate and earnings-date fields and the
`earnings_in_window` flag; the competition window dates (also from `ScreenConfig`); the fixed
`WEIGHTS`.

Changed:
- `build_screen(closes, volumes, weights, config=None, tickers=None)`: rows come from `tickers`
  (default: the columns of `closes`) instead of a universe; `weights` is required and has no
  default.
- The output column `yahoo_ticker` is now `ticker`.
- The exclusion loop is now `exclusion_reasons()` and the scoring loop `percentile_score()`;
  `build_screen` calls both. `percentile_score` works on a copy of the frame it is given.
- Module and function docstrings rewritten generically; one comment now names the price source.

### windows.py

Taken: `window_plan`, `_cap_and_redistribute` (now `cap_and_redistribute`), `_nth_day_after`
(now `nth_day_after`). Function bodies unchanged.

Changed: `window_plan` takes `window_days` and `min_history_days` as keyword arguments; the
defaults (23 and 253) are the source's module constants, so default behaviour is unchanged.

Not taken: the signal table, `Rule`, `pick`, `weights_for`, `run_rule_window` and price lookup,
which depend on the competition's order and tracking rules.

### ic.py

- `boot`: body unchanged. In the source script the random generator was one module-level
  `np.random.default_rng(23)` shared by every call; here it is an `rng` argument, and when
  omitted a new generator seeded with 23 is created on each call.
- `top_excess`: body unchanged; the top fraction (0.10) and minimum group size (2) are now the
  `top_frac` and `min_k` arguments with those defaults.
- `rank_ic`: the Spearman correlation the source computed inline (`corr(method="spearman")`).
- `rank_ic_by_period`: **new code**.

## Tests

| File | Status | Source |
|---|---|---|
| `tests/test_bootstrap.py` | Copied as is | bocconi-gtc, both branches, `tests/test_paired_bootstrap.py` @ `8a7bb3a3` |
| `tests/test_deflated_sharpe.py` | Copied as is | bocconi-gtc, both branches, `tests/test_deflated_sharpe.py` @ `102994b8` |
| `tests/test_metrics.py` | Copied as is | bocconi-gtc, both branches, `tests/test_metrics.py` @ `8a7bb3a3` |
| `tests/test_csvio.py` | Copied as is | bocconi-gtc, both branches, `tests/test_csvio.py` @ `102994b8` |
| `tests/test_ledger.py` | Copied as is | earnings-engine, main, `tests/test_predlog.py` @ `ce3ddad` |
| `tests/test_fx_store_retry.py` | Partly taken / adapted | bocconi-gtc, main, `tests/test_fx_store_retry.py` @ `df3be82a`: the command-line test and the price-payload parsing test removed |
| `tests/test_signals.py` | Partly taken / adapted | bocconi-gtc, main, `tests/test_screen.py` @ `6490ae3a`: tests needing the universe, analyst data or earnings dates removed or rewritten for the generic functions (same data and assertions where possible) |
| `tests/test_windows.py` | Partly taken / adapted | bocconi-gtc, both branches, `tests/test_rolling.py` @ `fafeb24d`: tests of `pick`/`weights_for` removed; the last two tests are **new** |
| `tests/test_hac.py` | Partly taken / adapted | earnings-engine, main, `tests/test_exposure.py` @ `670cf61`: only the `ols_hac` test |
| `tests/test_leakage.py` | New code | Scenarios mirror earnings-engine `tests/test_asof.py` @ `ce3ddad` |
| `tests/test_ic.py` | New code | — |

| `score_validation/walkforward/*`, `tests/test_walkforward.py` | New code | Written for this package; uses `ledger`, `ic` and `data`. `PredictionLog.append_many` is also new. |

## Not taken

Strategy and model code (forecasting models, backtest trial runners, competition order and
tracking rules), all data files, results, reports and experiment logs, and anything tied to a
specific data vendor's file format.
