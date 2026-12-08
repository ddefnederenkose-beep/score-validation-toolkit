# Operating the walk-forward validation

This is the runbook for whoever owns the daily run: how it works, how to connect your own score
and price systems, how to lock a plan, how to monitor, and what to do when something breaks.

## 1. What it does

Every trading day after the close, one command:

1. **logs** the scores that exist now into an append-only, hash-chained ledger (`data/log/`);
2. **refreshes prices** (adjusted daily bars) into `data/prices/`;
3. **verifies** the ledger chain;
4. **evaluates** the logged scores against a **locked pre-registration plan** and writes
   `data/reports/<YYYY-MM-DD>/` (`report.md`, CSVs, PNGs, `run.json`).

The point is evidence that cannot be back-fitted: a score is judged only against prices that
traded *after* it was logged, the rules were fixed before any outcome was seen, and the ledger
shows if anything was edited.

```
 score system ──(inbox / command / http)──┐
                                          ├─► daily ─► ledger (hash chain) ─┐
 price system ──(yahoo / files / command)─┘                                 ├─► evaluate ─► reports/<date>/
                                    locked plan (data/prereg/*.json) ───────┘
```

## 2. Install

```bash
git clone <this repository> && cd score-validation-toolkit
python3.12 -m venv .venv && .venv/bin/pip install -e ".[plots]"
.venv/bin/python -m score_validation.walkforward init /srv/walkforward
```

`init` creates `walkforward.toml`, `data/{inbox,log,prices,reports,prereg,meta}` and a plan
template. Or use the container: `docker build -t score-validation .` then
`docker run --rm -v /srv/walkforward:/work score-validation` (runs `daily`).

## 3. Connect your score system

Pick the source closest to where scores already live, in `walkforward.toml`:

| `type` | When | What it must return |
|---|---|---|
| `inbox` | another job drops files | CSV/JSON files in `data/inbox/` |
| `command` | scores are in a database | a command that prints CSV (header row) or JSON to stdout; see `examples/export_scores_from_db.py` |
| `http` | scores are behind an API | a URL returning JSON rows; bearer token from `token_env` |

Row layout (any source): wide `date, ticker, <score_a>, <score_b>, ...` or long
`date, ticker, score, value`. `date` is `YYYY-MM-DD HH:MM` in exchange-local time: **the time
the snapshot was read** (when the export ran), not when each score was produced. A plan's
observation rule ("read after 18:10 on the as-of day") refers to that time; scores produced
earlier in the day are part of the evening snapshot. Empty cell = missing (never write 0 for "no
data"); text cells are skipped and reported. Any extra column is read as a score, so keep
production timestamps in your own system, not in the export.

**The one rule that matters:** a source returns only the scores that exist *now* (the latest per
ticker and score). Never point it at a history table. The ledger stamps every new row with the time
it was written; the evaluation counts a snapshot only if it was observed on its as-of day after
the configured time **and** written to the ledger that same day. Back-filled rows are kept in
the ledger (it is append-only) but never enter a test.

The first value logged for an event (`score|ticker|observed time`) is final. A later source that
disagrees is a **conflict**: not written, reported, and `daily` exits 1.

## 4. Connect your price system

`[prices] source =`

- `yahoo`: built-in, standard library only. Downloads the full history each run (adjusted series
  are rescaled after dividends) and refuses a shorter or older download.
- `files`: your system writes `data/prices/<SYMBOL>.csv` with `date,close,high,low,volume`
  (adjusted closes) and `_quote_meta.csv`; `daily` only reads them.
- `command`: `daily` runs your command, which writes those files.

Symbol = ticker + `price_suffix`. Benchmarks go in `extra_symbols`.

## 5. Lock a plan before looking

1. Copy `data/prereg/plan.template.json` to `data/prereg/<date>_prereg.json` and fill it:
   sample rules, entry (`same_close` when scores are read after the close), primary hypotheses
   (`ic` or `incremental`), `alpha`, `sided`, `adjust`.
2. Write a human-readable `<date>_prereg.md` next to it: the reasoning, what was seen before.
3. `sha256sum` both and commit the hashes to `PREREGISTRATIONS.md` (or any timestamped place your
   organisation trusts). Point `evaluation.plan` at the JSON.
4. Never edit a locked plan. A change is a new dated plan that says what changed and why, written
   before the outcomes it affects were seen.

Hypothesis kinds:

- `ic`: mean of the daily cross-sectional Spearman IC between a score and an outcome.
- `incremental`: mean of the daily coefficient of rank(score) after a baseline (`past_vol`,
  `ret_short`, `mom`). Use `model = "loglin"` for volatility outcomes and `"rank_poly3"` for
  returns; the plain `"rank"` model inflates false positives (see the simulation test).

Outcomes: `fwd_ret_<h>`, `fwd_abs_<h>` (absolute return), `fwd_vol_<h>` (h ≥ 3), `fwd_dd_<h>`.
Inference: Newey-West t-test of the daily series with lag `h - 1`; Holm across the primary
family. For any horizon above 1 add `"inference": "ticker_permutation"` to the hypothesis: with
overlapping outcomes and few dates the t-test rejected no-information scores 13-23% of the time
at a nominal 5% in simulations on real prices, while the permutation test held the level.
`sample.tickers` pins the universe. Rows with fewer than 10 effective
observations are labelled *smoke test*.

## 6. Schedule

Run after the close on trading days; see `examples/crontab.txt` or
`examples/walkforward.{service,timer}`. A second morning run is harmless (logged events are
skipped) and picks up late price corrections. A machine that is asleep or offline misses the day;
the gap shows up in the coverage table. A missed day cannot be recovered honestly.

## 7. Monitor

`data/reports/<date>/run.json` after every run:

| field | look for |
|---|---|
| `status` | 0 ok · 1 ledger broken or conflict · 2 config error (process exit only) · 3 warnings |
| `scores.new` | about (names × scores) on a trading day; 0 on holidays |
| `scores.conflicts` | must be empty |
| `last_price_bar` | the last trading day |
| `ledger` | "N records, chain intact" |
| `hypotheses` | verdicts; they change slowly |

Alert on exit codes 1 and 2 always, on 3 if it repeats, and when `scores.new` is 0 on a trading day.

## 8. Back up and hand over

The evidence is `data/log/` (ledger), `data/prereg/` (plans) and the hash record. Back them up
daily; never "fix" a ledger line (`verify` would show it). To move the system, copy the whole
`data/` folder and the configuration; `verify` on the new machine must report the same record
count and "chain intact".

## 9. Troubleshooting

| symptom | cause and fix |
|---|---|
| `chain broken at line N` | the ledger was edited or truncated: restore from backup; never re-hash |
| conflicts every day | the source re-states old scores with new values; it must return the current snapshot with its own timestamp |
| all prices `error` with DNS errors | no network on the host |
| `CERTIFICATE_VERIFY_FAILED` | the Python installation has no CA bundle (python.org builds: run its *Install Certificates* step); never disable TLS verification |
| `refused` in `_fetch_log.csv` | the vendor returned a shorter/older series; the file was kept; retry later |
| every hypothesis "not enough matured dates" | normal for the first days; 1-day results need ≥ 3 dates, 5-day ones a week more |
