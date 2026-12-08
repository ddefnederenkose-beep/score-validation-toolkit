"""Download daily prices from Yahoo Finance's chart endpoint into a prices folder.

Standard library only, so it runs with any python3 (3.9+) without installing anything (the
command-line wrapper is ``scripts/fetch_prices.py``; ``walkforward daily`` uses it too).

For every symbol it writes, overwriting the previous version atomically:

- ``data/prices/<SYM>.csv``         date,close,high,low,volume  adjusted for splits and dividends
                                     (the format ``score_validation.data.store`` reads);
- ``data/prices/raw/<SYM>.csv``     date,open,high,low,close,adjclose,volume  as Yahoo reports
                                     them: ``close`` is split-adjusted but not dividend-adjusted,
                                     ``adjclose`` is adjusted for both;
- ``data/prices/events/<SYM>.csv``  date,type,value  dividends (amount) and splits (ratio);
- ``data/prices/_quote_meta.csv``   yahoo_ticker,currency,instrument_type,exchange_tz;

and appends one line per symbol to ``data/prices/_fetch_log.csv``.

Each run downloads the full range again instead of appending, because an adjusted history is
rescaled whenever a dividend or split happens. A download that is shorter than the file already
on disk, or that ends earlier, is refused and logged rather than written.

Symbols: every ticker in data/inbox*/*.csv and data/meta/universe*.csv (column ``ticker``) plus
``--suffix``, and ``--extra``.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - Python < 3.9
    ZoneInfo = None

# Default exchange time zone when Yahoo does not report one: Europe/Istanbul (UTC+3 all year).
EXCHANGE_TZ = timezone(timedelta(hours=3))
# A bar dated today is only complete once the closing auction is over (exchange local time).
BAR_FINAL_AFTER = (18, 30)


def _exchange_tz(meta: dict):
    name = meta.get("exchangeTimezoneName")
    if name and ZoneInfo is not None:
        try:
            return ZoneInfo(name)
        except (KeyError, ValueError, OSError):   # unknown zone name: fall back to the offset
            pass
    off = meta.get("gmtoffset")
    return timezone(timedelta(seconds=int(off))) if isinstance(off, (int, float)) else EXCHANGE_TZ
HOSTS = ("query1.finance.yahoo.com", "query2.finance.yahoo.com")
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Safari/605.1.15"


class FetchError(Exception):
    pass


def http_get(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def download_chart(symbol: str, rng: str, get=http_get, tries: int = 3, sleep=time.sleep) -> dict:
    """The parsed chart JSON for ``symbol``. Retries each host with a growing pause."""
    last = ""
    for attempt in range(tries):
        for host in HOSTS:
            url = (f"https://{host}/v8/finance/chart/{symbol}"
                   f"?range={rng}&interval=1d&events=div%7Csplit&includeAdjustedClose=true")
            try:
                payload = json.loads(get(url).decode("utf-8"))
            except urllib.error.HTTPError as exc:
                last = f"HTTP {exc.code} from {host}"
                if exc.code == 404:
                    raise FetchError(f"{symbol}: not found on Yahoo") from exc
                continue
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
                last = f"{type(exc).__name__}: {exc} ({host})"
                continue
            chart = payload.get("chart") or {}
            if chart.get("error"):
                raise FetchError(f"{symbol}: Yahoo error {chart['error']}")
            result = chart.get("result") or []
            if not result:
                last = f"empty result from {host}"
                continue
            return result[0]
        if attempt + 1 < tries:
            sleep(2 * (attempt + 1))
    raise FetchError(f"{symbol}: {last}")


def _local_date(ts: int, tz=EXCHANGE_TZ):
    return datetime.fromtimestamp(ts, tz).date()


def parse_chart(result: dict, now: datetime | None = None,
                final_after: tuple[int, int] = BAR_FINAL_AFTER) -> dict:
    """Bars, events and metadata from one chart result, with incomplete and empty bars dropped.
    Dates are in the exchange's own time zone; a bar dated today counts only after
    ``final_after`` (hour, minute) exchange time."""
    meta = result.get("meta") or {}
    tz = _exchange_tz(meta)
    now = (now or datetime.now(tz)).astimezone(tz)
    stamps = result.get("timestamp") or []
    quote = ((result.get("indicators") or {}).get("quote") or [{}])[0]
    adj = ((result.get("indicators") or {}).get("adjclose") or [{}])[0].get("adjclose")
    n = len(stamps)

    def col(name):
        values = quote.get(name) or [None] * n
        if len(values) != n:
            raise FetchError(f"column {name} has {len(values)} values for {n} timestamps")
        return values

    opens, highs, lows, closes, vols = (col(c) for c in ("open", "high", "low", "close", "volume"))
    if adj is None or len(adj) != n:
        adj = closes
    final_cut = (now.hour, now.minute) >= tuple(final_after)
    bars: dict = {}
    for i, ts in enumerate(stamps):
        c = closes[i]
        if c is None or not c > 0:
            continue
        d = _local_date(ts, tz)
        if d > now.date() or (d == now.date() and not final_cut):
            continue  # today's bar is still forming
        a = adj[i] if adj[i] is not None and adj[i] > 0 else c
        bars[d] = {
            "open": opens[i], "high": highs[i], "low": lows[i], "close": c,
            "adjclose": a, "volume": vols[i] if vols[i] is not None else 0,
        }
    events = []
    ev = result.get("events") or {}
    for item in (ev.get("dividends") or {}).values():
        events.append((_local_date(item["date"], tz), "dividend", item.get("amount")))
    for item in (ev.get("splits") or {}).values():
        num, den = item.get("numerator"), item.get("denominator")
        ratio = num / den if num and den else item.get("splitRatio")
        events.append((_local_date(item["date"], tz), "split", ratio))
    events.sort(key=lambda e: (e[0], e[1]))
    return {
        "bars": [(d, bars[d]) for d in sorted(bars)],
        "events": events,
        "currency": meta.get("currency", ""),
        "instrument_type": meta.get("instrumentType", ""),
        "exchange_tz": meta.get("exchangeTimezoneName", ""),
    }


def _fmt(x) -> str:
    if x is None:
        return ""
    if isinstance(x, float):
        return repr(round(x, 6))
    return str(x)


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _rows(text_rows) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    for r in text_rows:
        w.writerow(r)
    return buf.getvalue()


def adjusted_csv(bars) -> str:
    rows = [["date", "close", "high", "low", "volume"]]
    for d, b in bars:
        factor = b["adjclose"] / b["close"]
        hi = b["high"] * factor if b["high"] else 0.0
        lo = b["low"] * factor if b["low"] else 0.0
        rows.append([d.isoformat(), _fmt(float(b["adjclose"])), _fmt(float(hi)), _fmt(float(lo)),
                     _fmt(float(b["volume"]))])
    return _rows(rows)


def raw_csv(bars) -> str:
    rows = [["date", "open", "high", "low", "close", "adjclose", "volume"]]
    for d, b in bars:
        rows.append([d.isoformat()] + [_fmt(b[k]) for k in ("open", "high", "low", "close", "adjclose", "volume")])
    return _rows(rows)


def events_csv(events) -> str:
    return _rows([["date", "type", "value"]] + [[d.isoformat(), t, _fmt(v)] for d, t, v in events])


def existing_extent(path: Path):
    """(row count, last date string) of a price file on disk, or (0, '')."""
    if not path.exists():
        return 0, ""
    with path.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return len(rows), (rows[-1]["date"] if rows else "")


def write_meta(prices: Path, updates: dict) -> None:
    path = prices / "_quote_meta.csv"
    merged = {}
    if path.exists():
        with path.open(encoding="utf-8") as f:
            for r in csv.DictReader(f):
                merged[r["yahoo_ticker"]] = r
    for sym, p in updates.items():
        merged[sym] = {"yahoo_ticker": sym, "currency": p["currency"],
                       "instrument_type": p["instrument_type"], "exchange_tz": p["exchange_tz"]}
    cols = ["yahoo_ticker", "currency", "instrument_type", "exchange_tz"]
    atomic_write(path, _rows([cols] + [[merged[s][c] for c in cols] for s in sorted(merged)]))


def inbox_tickers(inbox: Path) -> list[str]:
    """Tickers in every CSV of one folder (column ``ticker``)."""
    found = set()
    for f in sorted(inbox.glob("*.csv")):
        with f.open(encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                t = (r.get("ticker") or "").strip()
                if t:
                    found.add(t)
    return sorted(found)


def project_tickers(data: Path) -> list[str]:
    """Tickers to keep prices for: every ``data/inbox*/`` folder (one per logged universe) and
    every ``data/meta/universe*.csv`` (column ``ticker``), so a universe gets its price history
    before its first scores are logged."""
    found: set[str] = set()
    for d in sorted(data.glob("inbox*")):
        if d.is_dir():
            found.update(inbox_tickers(d))
    meta = data / "meta"
    if meta.is_dir():
        for f in sorted(meta.glob("universe*.csv")):
            found.update(inbox_tickers_file(f))
    return sorted(found)


def inbox_tickers_file(path: Path) -> set[str]:
    with path.open(encoding="utf-8") as fh:
        return {(r.get("ticker") or "").strip() for r in csv.DictReader(fh)} - {""}


def update_symbol(sym: str, prices: Path, rng: str, now=None, get=http_get, sleep=time.sleep,
                  final_after: tuple[int, int] = BAR_FINAL_AFTER,
                  expect_tz: str | None = None) -> tuple[str, dict, str]:
    """Download and write one symbol. Returns (status, parsed-or-empty, message)."""
    try:
        parsed = parse_chart(download_chart(sym, rng, get=get, sleep=sleep), now=now,
                             final_after=final_after)
    except FetchError as exc:
        return "error", {}, str(exc)
    bars = parsed["bars"]
    if not bars:
        return "error", parsed, "no complete bars"
    if expect_tz and parsed["exchange_tz"] and parsed["exchange_tz"] != expect_tz:
        return "error", parsed, f"unexpected exchange time zone {parsed['exchange_tz']}"
    adj_path = prices / f"{sym}.csv"
    old_n, old_last = existing_extent(adj_path)
    new_last = bars[-1][0].isoformat()
    if old_last and new_last < old_last:
        return "refused", parsed, f"download ends {new_last}, file already reaches {old_last}"
    if old_n and len(bars) < old_n * 0.95:
        return "refused", parsed, f"download has {len(bars)} bars, file has {old_n}"
    atomic_write(prices / "raw" / f"{sym}.csv", raw_csv(bars))
    atomic_write(prices / "events" / f"{sym}.csv", events_csv(parsed["events"]))
    atomic_write(adj_path, adjusted_csv(bars))
    return "ok", parsed, ""


def update_many(symbols: list[str], prices: Path, rng: str = "5y", *, pause: float = 0.5,
                final_after: tuple[int, int] = BAR_FINAL_AFTER, expect_tz: str | None = None,
                log=print) -> dict[str, int]:
    """Download every symbol into ``prices`` and append to ``_fetch_log.csv``.
    Returns counts {'ok', 'error', 'refused'}."""
    prices = Path(prices)
    prices.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc).astimezone()  # noqa: UP017 (runs on Python 3.9)
    log_path = prices / "_fetch_log.csv"
    new_log = not log_path.exists()
    meta_updates, counts = {}, {"ok": 0, "error": 0, "refused": 0}
    with log_path.open("a", encoding="utf-8", newline="") as lf:
        w = csv.writer(lf, lineterminator="\n")
        if new_log:
            w.writerow(["fetched_at", "symbol", "status", "bars", "first", "last", "last_close", "message"])
        for i, sym in enumerate(symbols):
            status, parsed, msg = update_symbol(sym, prices, rng, final_after=final_after,
                                                expect_tz=expect_tz)
            counts[status] += 1
            bars = parsed.get("bars") or []
            if status == "ok":
                meta_updates[sym] = parsed
            w.writerow([started.isoformat(timespec="seconds"), sym, status, len(bars),
                        bars[0][0].isoformat() if bars else "", bars[-1][0].isoformat() if bars else "",
                        _fmt(bars[-1][1]["close"]) if bars else "", msg])
            lf.flush()
            log(f"{sym:<10} {status:<8} {len(bars):>5} bars  {bars[-1][0] if bars else '-'}  {msg}")
            if i + 1 < len(symbols):
                time.sleep(pause)
    if meta_updates:
        write_meta(prices, meta_updates)
    return counts


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default=".", help="project folder that holds data/")
    ap.add_argument("--range", default="5y", help="Yahoo range: 1y, 2y, 5y, 10y, max")
    ap.add_argument("--suffix", default=".IS", help="appended to inbox tickers")
    ap.add_argument("--extra", default="XU030.IS,XU100.IS", help="comma-separated extra symbols")
    ap.add_argument("--symbols", default="", help="only these symbols (comma-separated), for testing")
    ap.add_argument("--pause", type=float, default=0.5, help="seconds between symbols")
    a = ap.parse_args(argv)

    root = Path(a.root).expanduser().resolve()
    prices = root / "data" / "prices"
    prices.mkdir(parents=True, exist_ok=True)
    if a.symbols:
        symbols = [s.strip() for s in a.symbols.split(",") if s.strip()]
    else:
        symbols = [t + a.suffix for t in project_tickers(root / "data")]
        symbols += [s.strip() for s in a.extra.split(",") if s.strip() and s.strip() not in symbols]
    if not symbols:
        print("no symbols: data/inbox has no tickers and --extra is empty", file=sys.stderr)
        return 2

    started = datetime.now(EXCHANGE_TZ)
    counts = update_many(symbols, prices, a.range, pause=a.pause)
    print(f"done {started:%Y-%m-%d %H:%M}: {counts['ok']} ok, {counts['refused']} refused, {counts['error']} failed")
    return 0 if counts["error"] == 0 and counts["refused"] == 0 else 1


