# Signal validation kit (svk)

[Türkçe](README.tr.md) · [Interactive guide](https://sinyal-dogrulama-kiti.onrender.com) (in Turkish)

`svk` tests whether a trading signal says anything about what happens next. It takes a signal
file, a price file and a hypothesis plan that was locked before the data was opened, and writes
a single HTML report that opens without an internet connection.

It handles two kinds of signal:

- **Scores**: a number per stock per day or hour, such as a 0 to 100 rating.
- **Events**: alarms at a point in time, with an optional direction, such as an intraday anomaly alert.

The kit is a Python command-line tool with an optional local
[MCP](https://modelcontextprotocol.io) server. It makes no network calls. Every example and
every number on this page comes from synthetic data. The command output, the reports and the
detailed docs are in Turkish.

## Why it exists

It is easy to "confirm" a signal that knows nothing. An alarm triggered by a price jump is
followed by high volatility simply because volatility persists. In simulations with no
effect present, comparing the alarm with normal days at the same time of day still confirmed it
in 300 out of 300 runs.

The kit is built to catch this. It fixes the hypotheses in advance, runs placebo tests on the
real data, measures its own false positive rate, and withholds an unconditional "confirmed"
until every required check has passed.

## Quick start

Requires Python 3.12 or later.

```bash
git clone https://github.com/ddefnederenkose-beep/score-validation-toolkit.git
cd score-validation-toolkit/signal-validation-kit
python3 -m venv .venv
.venv/bin/pip install .
.venv/bin/svk demo --case anomaly --out demo/
```

Open `demo/report.html`. The demo generates synthetic prices and alarms with a known effect,
locks a plan and runs the analysis. On Windows, use `.venv\Scripts\` instead of `.venv/bin/`
(not yet tested there).

| Demo | What it shows | Decision |
|---|---|---|
| `--case anomaly` | Alarms followed by a built-in 30% rise in volatility | `confirmed_conditional` |
| `--case score` | A daily score with a built-in relation to next-day returns | `confirmed_conditional` |
| `--case race` | An alarm that only repeats a price move, against a simple rule | `not_confirmed` |

The first two are conditional because the demo skips the method audit. Add `--audit-reps 200`
to include it, which takes a few minutes.

## Sample reports

| Report | Decision |
|---|---|
| [Daily score](https://sinyal-dogrulama-kiti.onrender.com/skor-report.html) | Confirmed |
| [Intraday alarm, without a method audit](https://sinyal-dogrulama-kiti.onrender.com/anomali-report.html) | Conditional |
| [Price-triggered alarm against a simple rule](https://sinyal-dogrulama-kiti.onrender.com/yaris-report.html) | Not confirmed |

The [`examples/`](examples) folder has more reports to download, including one where the
result passes the threshold but the kit marks it unreliable
(`ornek-rapor-tetiklenen-alarm-sentetik.html`).

## Workflow

```bash
svk lint        --plan plan.json
svk sufficiency --plan plan.json --symbols 30 --days 30,60,120 --out sufficiency.json
svk lock        --plan plan.json --out locks/ --approver "name"
svk audit       --lock locks/<plan_id>.lock --out audit.json --final
svk run         --lock locks/<plan_id>.lock --signals events.csv --prices bars.csv \
                --audit audit.json --out report.html
```

1. **Lint** looks for design problems, such as a plan that could never reject. A plan with
   errors cannot be locked unless you override it.
2. **Sufficiency** estimates by simulation how many days are needed to detect an effect of a given size.
3. **Lock** stores the plan, its defaults and the method version with a SHA-256 hash, and adds
   a row to a hash-chained ledger. Commit both files before opening the data, since the commit
   date is what shows the plan came first.
4. **Audit** runs the locked plan on synthetic data with no effect and counts false confirmations.
5. **Run** checks the lock, then writes the report. If the plan has changed, it computes no
   result, exits with code 2 and writes a report listing the changed fields.

| Decision | Meaning |
|---|---|
| `confirmed` | Passed the threshold after correction, and passed every required check |
| `confirmed_conditional` | Passed the threshold, but a check is missing, inconclusive or short of its criterion |
| `confirmed_unreliable` | Passed the threshold, but a check failed |
| `not_confirmed` | Did not pass the threshold |

Too little data is reported separately and is not treated as a negative result. File formats
and plan fields are described in [docs/girdi-formati.md](docs/girdi-formati.md) (Turkish).

## Methods

**Event signals**
- Abnormal and cumulative abnormal returns (AR/CAR), market-adjusted or with a market model
  estimated on earlier days.
- Parkinson (high-low) volatility before and after the alarm, compared with the same stock at
  the same time on earlier days without an alarm.
- Inference clustered by day, which also accounts for events that share control days. The
  p-value is the larger of a t-test and a wild cluster bootstrap-t.
- An optional race against a simple price rule, to test whether the alarm adds anything to it.

**Score signals**
- Spearman rank information coefficient (IC), its decay over longer horizons, and the return
  spread between top and bottom quantiles.
- Inference by symbol permutation: whole score histories are reassigned between stocks, which
  keeps each score's persistence over time. Newey-West is available as an alternative.

**Safeguards**
- Entry is always at the first full bar after the signal, unless a daily plan explicitly
  enters at the same close.
- Holm correction across all hypotheses and horizons in a family.
- For alarms, placebo tests on the window before the alarm, on another stock and on the previous day.
- A diagnostic for how well the price move alone predicts the alarm.
- False positive rates with exact binomial intervals, and power curves.
- For scores, a shuffle audit on the user's own data.

## Measured performance

These are simulation results. The target is a false positive rate of at most 5%.

| Check | Result |
|---|---|
| False positives, randomly timed alarm | 61 / 2,000 (3.0%) |
| False positives, uninformative score | 59 / 2,000 (3.0%) |
| Alarm plan across 16 no-effect scenarios, including a separately written GARCH generator | 1.3% to 3.8% |
| Price-triggered alarm with no effect, confirmed after all checks | 0 / 1,000 |
| Power for a 20% rise in volatility, 40 days | 94.6% |
| Power for a 10% rise in volatility, 60 days | 65.6% |

The raw output is in [docs/kanit/](docs/kanit), and
[docs/kabul-tablosu.md](docs/kabul-tablosu.md) (Turkish) lists what has and has not been tested.

## MCP server

An AI assistant can run validations through a local stdio server with seven tools, including
`validate_inputs`, `run_validation`, `explain_result` and `check_sufficiency`.

```bash
.venv/bin/pip install ".[mcp]"
.venv/bin/svk mcp --config local.json
```

The assistant can only refer to datasets and locks registered in the config file
([example](examples/local.json)). It cannot pass file paths, write plans or create locks, and
it receives summaries rather than raw rows. Those summaries do go to whichever model the
client uses, so keep confidential data on the command line.

## Offline installation

This builds a folder for a machine without internet access, with the core packages and
installation steps:

```bash
python tools/cevrimdisi_paket.py --out package --platform win_amd64 --python 3.13 --zip
```

It can target Windows, Linux and macOS. Installation from the package has been tested on Linux
only. It contains the command-line tool, not the MCP server.

## Case study: a composite alarm

[`examples/matriks/`](examples/matriks) has four plans written for a composite market alarm at
Matriks. They ask whether the absolute price move grows after the alarm, whether the move
continues in the labelled direction, and whether the alarm beats two fixed price and volume
rules. The folder contains plans and a synthetic data generator, with no real alarm or price
data. Details are in [docs/matriks-uygulama.md](docs/matriks-uygulama.md) (Turkish).

## Tests

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest
```

The suite has 166 tests and takes several minutes. It covers hand-calculated examples,
independent recalculations with pandas, scipy and statsmodels, lock tampering, and agreement
between the command line, the HTML report and the MCP server.

## Limitations

- This is an alpha version (0.1.0a1), and the input format may change.
- All evidence so far is synthetic. Real data may behave differently, so each plan needs its own audit.
- Beating a simple rule shows that an alarm picks better moments than that rule. It does not
  prove the alarm holds information beyond price.
- A confirmed result is a statistical association for the period and stocks tested. It does
  not show causation or that the signal is profitable.
- The repository has no license yet, so it is public to read but grants no permission to reuse the code.
