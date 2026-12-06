"""Example score source for `type = "command"`: print today's scores as CSV with a header row.

Adapt the query to your schema. Rules that keep the test honest:
* print only scores that exist now (the latest per ticker and score), never a history dump;
* put the time of THIS export in `date` ("YYYY-MM-DD HH:MM", exchange-local time), not the time
  each score was produced: the snapshot is what a user could see at that moment, and a plan's
  observation-time rule (e.g. "after the close") refers to it. Keep production times in your DB;
* leave a cell empty when a score is missing; never write 0 for "no data".

Configure it in walkforward.toml:

    [[scores.sources]]
    type = "command"
    name = "scores-db"
    command = ["python", "examples/export_scores_from_db.py"]
    format = "csv"
"""

import csv
import os
import sqlite3  # any DB-API driver works the same way (psycopg, pymssql, ...): replace it
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

QUERY = """
SELECT s.ticker      AS ticker,
       s.score_name  AS score,
       s.score_value AS value
FROM   latest_scores s           -- one row per (ticker, score_name): the newest value
"""


def main() -> int:
    now = datetime.now(ZoneInfo(os.environ.get("EXCHANGE_TZ", "Europe/Istanbul")))
    stamp = now.strftime("%Y-%m-%d %H:%M")
    conn = sqlite3.connect(os.environ.get("SCORES_DB", "scores.db"))
    cur = conn.execute(QUERY)
    w = csv.writer(sys.stdout)
    w.writerow(["date", "ticker", "score", "value"])   # long layout
    for ticker, score, value in cur:
        w.writerow([stamp, ticker, score, "" if value is None else value])
    return 0


if __name__ == "__main__":
    sys.exit(main())
