import csv
import json
from datetime import datetime
from pathlib import Path

import score_validation.data.yahoo_chart as fp

TZ = fp.EXCHANGE_TZ


def ts(y, m, d):
    return int(datetime(y, m, d, 9, 30, tzinfo=TZ).timestamp())


def chart(days, closes, adj=None, divs=(), splits=()):
    r = {
        "meta": {"currency": "TRY", "instrumentType": "EQUITY", "exchangeTimezoneName": "Europe/Istanbul"},
        "timestamp": [ts(*d) for d in days],
        "indicators": {
            "quote": [{"open": closes, "high": [c and c + 1 for c in closes],
                       "low": [c and c - 1 for c in closes], "close": closes,
                       "volume": [100] * len(closes)}],
            "adjclose": [{"adjclose": adj or closes}],
        },
        "events": {
            "dividends": {str(i): {"amount": a, "date": ts(*d)} for i, (d, a) in enumerate(divs)},
            "splits": {str(i): {"numerator": n, "denominator": k, "date": ts(*d)}
                       for i, (d, n, k) in enumerate(splits)},
        },
    }
    return {"chart": {"result": [r], "error": None}}


def getter(payload):
    return lambda url: json.dumps(payload).encode()


def nosleep(s):
    pass


def boom(url):
    raise fp.urllib.error.URLError("no route")


def test_fetch_prices(tmp_path):
    days = [(2026, 11, 27), (2026, 11, 30), (2026, 12, 1), (2026, 12, 2)]
    p = chart(days, [10.0, None, 11.0, 12.0], adj=[9.0, None, 10.5, 12.0],
              divs=[((2026, 12, 1), 0.5)], splits=[((2026, 11, 30), 7, 1)])
    res = p["chart"]["result"][0]

    # 1) at 17:00 on Dec 2 today's bar is dropped; the null close is dropped
    parsed = fp.parse_chart(res, now=datetime(2026, 12, 2, 17, 0, tzinfo=TZ))
    assert [d.isoformat() for d, _ in parsed["bars"]] == ["2026-11-27", "2026-12-01"], parsed["bars"]
    assert [(e[1], e[2]) for e in parsed["events"]] == [("split", 7.0), ("dividend", 0.5)], parsed["events"]
    # 2) at 18:45 today's bar is kept
    assert len(fp.parse_chart(res, now=datetime(2026, 12, 2, 18, 45, tzinfo=TZ))["bars"]) == 3

    # 3) end-to-end write
    root = tmp_path
    prices, inbox = root / "data" / "prices", root / "data" / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    (inbox / "x.csv").write_text("date,ticker,technical\n2026-12-01 16:09,THYAO,1\n2026-12-01 16:09,AKBNK,2\n")
    assert fp.inbox_tickers(inbox) == ["AKBNK", "THYAO"]
    late = datetime(2026, 12, 2, 18, 45, tzinfo=TZ)
    st, _, msg = fp.update_symbol("THYAO.IS", prices, "5y", now=late, get=getter(p), sleep=nosleep)
    assert st == "ok", msg
    rows = list(csv.DictReader(open(prices / "THYAO.IS.csv")))
    assert rows[0] == {"date": "2026-11-27", "close": "9.0", "high": "9.9", "low": "8.1", "volume": "100.0"}, rows[0]
    raw = list(csv.DictReader(open(prices / "raw" / "THYAO.IS.csv")))
    assert raw[0]["close"] == "10.0" and raw[0]["adjclose"] == "9.0"
    ev = list(csv.DictReader(open(prices / "events" / "THYAO.IS.csv")))
    assert ev[0]["type"] == "split" and ev[0]["value"] == "7.0"

    # 4) a shorter download is refused and the file is left unchanged
    short = chart(days[:2], [10.0, 10.5])
    st, _, msg = fp.update_symbol("THYAO.IS", prices, "5y", now=late, get=getter(short), sleep=nosleep)
    assert st == "refused", (st, msg)
    # "refused ok:", msg)
    assert len(list(csv.DictReader(open(prices / "THYAO.IS.csv")))) == 3

    # 5) a Yahoo error and an unreachable host are reported, not raised
    err = {"chart": {"result": None, "error": {"code": "Not Found"}}}
    st, _, msg = fp.update_symbol("ZZZ.IS", prices, "5y", get=getter(err), sleep=nosleep)
    assert st == "error"
    # "error ok:", msg)



    st, _, msg = fp.update_symbol("ZZZ.IS", prices, "5y", get=boom, sleep=nosleep)
    assert st == "error"
    # "unreachable ok:", msg)


def test_project_tickers_reads_every_inbox_and_universe_file(tmp_path):
    (tmp_path / "inbox").mkdir()
    (tmp_path / "inbox_wide").mkdir()
    (tmp_path / "meta").mkdir()
    (tmp_path / "inbox" / "a.csv").write_text("date,ticker,s\n2026-12-08,AAA,1\n")
    (tmp_path / "inbox_wide" / "b.csv").write_text("date,ticker,s\n2026-12-08,BBB,1\n")
    (tmp_path / "meta" / "universe_x.csv").write_text("ticker\nCCC\nAAA\n")
    (tmp_path / "meta" / "sectors.csv").write_text("ticker,sector\nZZZ,x\n")
    assert fp.project_tickers(tmp_path) == ["AAA", "BBB", "CCC"]
