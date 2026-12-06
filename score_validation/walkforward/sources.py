"""Score sources beyond a folder of files.

Every source returns rows in the same shape as an inbox file (wide ``date, ticker, <score>...``
or long ``date, ticker, score, value``; ``date`` may carry the observation time). Use whichever
is closest to where the scores already live:

* ``InboxSource`` (collector.py): CSV/JSON files dropped in a folder.
* ``CommandSource``: run a command and read CSV or JSON from its standard output. The usual way
  to connect a database: a small script or ``psql -c "COPY (...) TO STDOUT CSV HEADER"``.
* ``HttpJsonSource``: GET a URL that returns JSON rows (a list, or ``{"rows": [...]}``). A bearer
  token is read from an environment variable, never from the config file.

A source must only return scores that exist *now*. The collector stamps each new row with the
time it was logged; a source that returns old rows on its first run makes them look like
back-filled data, and the evaluation excludes them (``max_lag_days`` / ``same_day_only``).
"""

from __future__ import annotations

import csv
import io
import json
import os
import shlex
import subprocess
import urllib.request

from score_validation.walkforward.records import ScoreRow, rows_from_dicts


def _parse(text: str, fmt: str) -> list[dict]:
    text = text.lstrip("﻿")
    if fmt == "json":
        data = json.loads(text) if text.strip() else []
        return data["rows"] if isinstance(data, dict) else data
    if fmt == "csv":
        sample = text[:2048]
        delimiter = ";" if sample.count(";") > sample.count(",") else ","
        return list(csv.DictReader(io.StringIO(text), delimiter=delimiter))
    raise ValueError(f"format must be 'csv' or 'json', got {fmt!r}")


class CommandSource:
    """Rows printed by a command (CSV with a header row, or JSON)."""

    def __init__(self, command: str | list[str], fmt: str = "csv", name: str = "command",
                 timeout: float = 300, cwd: str | None = None, env: dict[str, str] | None = None):
        self.command = shlex.split(command) if isinstance(command, str) else list(command)
        self.fmt, self.name, self.timeout, self.cwd = fmt, name, timeout, cwd
        self.env = {**os.environ, **(env or {})}

    def rows(self) -> tuple[list[ScoreRow], list[str]]:
        try:
            proc = subprocess.run(self.command, capture_output=True, text=True,
                                  timeout=self.timeout, cwd=self.cwd, env=self.env, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return [], [f"{self.name}: could not run {self.command[0]!r}: {exc}"]
        if proc.returncode != 0:
            err = (proc.stderr or "").strip().splitlines()[-1:] or [""]
            return [], [f"{self.name}: exit code {proc.returncode} {err[0]}"]
        try:
            records = _parse(proc.stdout, self.fmt)
        except (ValueError, KeyError) as exc:
            return [], [f"{self.name}: unreadable output: {exc}"]
        delimiter = ";" if self.fmt == "csv" and proc.stdout[:2048].count(";") > proc.stdout[:2048].count(",") else ","
        got, bad = rows_from_dicts(records, delimiter=delimiter, source=self.name)
        return got, [f"{self.name}: {b}" for b in bad]


class HttpJsonSource:
    """Rows returned as JSON by an HTTP GET."""

    def __init__(self, url: str, name: str = "http", token_env: str | None = None,
                 headers: dict[str, str] | None = None, timeout: float = 60, opener=None):
        self.url, self.name, self.timeout = url, name, timeout
        self.token_env, self.headers = token_env, dict(headers or {})
        self._open = opener or urllib.request.urlopen

    def rows(self) -> tuple[list[ScoreRow], list[str]]:
        headers = {"Accept": "application/json", **self.headers}
        if self.token_env:
            token = os.environ.get(self.token_env)
            if not token:
                return [], [f"{self.name}: environment variable {self.token_env} is not set"]
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(self.url, headers=headers)
        try:
            with self._open(req, timeout=self.timeout) as resp:
                text = resp.read().decode("utf-8")
            records = _parse(text, "json")
        except Exception as exc:  # noqa: BLE001 - network, HTTP and JSON errors: report, never crash
            return [], [f"{self.name}: {type(exc).__name__}: {exc}"]
        got, bad = rows_from_dicts(records, delimiter=",", source=self.name)
        return got, [f"{self.name}: {b}" for b in bad]
