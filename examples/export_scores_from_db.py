"""Example score source for `type = "command"`: print today's scores as CSV with a header row.

Adapt the query to your schema. Rules that keep the test honest:
* print only scores that exist now (the latest per ticker and score), never a history dump;
* put the time the score was produced in `date` ("YYYY-MM-DD HH:MM", local exchange time);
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

QUERY = """
SELECT strftime('%Y-%m-%d %H:%M', s.created_at) AS date,
       s.ticker                                  AS ticker,
       s.score_name                              AS score,
       s.score_value                             AS value
FROM   latest_scores s           -- one row per (ticker, score_name): the newest value
WHERE  date(s.created_at) = date('now', 'localtime')
"""


def main() -> int:
    conn = sqlite3.connect(os.environ.get("SCORES_DB", "scores.db"))
    cur = conn.execute(QUERY)
    w = csv.writer(sys.stdout)
    w.writerow([c[0] for c in cur.description])   # long layout: date,ticker,score,value
    for row in cur:
        w.writerow(["" if v is None else v for v in row])
    return 0


if __name__ == "__main__":
    sys.exit(main())
