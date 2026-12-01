"""Log scores into a hash-chained ledger, once, with the time they were logged."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from score_validation.data.csvio import read_rows
from score_validation.ledger import PredictionLog
from score_validation.walkforward.records import ScoreRow, rows_from_dicts


class ScoreSource(Protocol):
    name: str

    def rows(self) -> tuple[list[ScoreRow], list[str]]:
        """All rows currently available, and descriptions of what could not be read."""
        ...


class InboxSource:
    """Reads every ``*.csv`` and ``*.json`` file in a folder. Files are never moved or edited,
    and reading the same file twice is harmless: the collector skips what it has logged."""

    name = "inbox"

    def __init__(self, inbox: Path):
        self.inbox = Path(inbox)

    def rows(self) -> tuple[list[ScoreRow], list[str]]:
        rows: list[ScoreRow] = []
        skipped: list[str] = []
        for path in sorted(self.inbox.glob("*")):
            if path.suffix.lower() == ".csv":
                records, delimiter = read_rows(path, required=("date", "ticker"))
            elif path.suffix.lower() == ".json":
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                records = data["rows"] if isinstance(data, dict) else data
                delimiter = ","
            else:
                continue
            got, bad = rows_from_dicts(records, delimiter=delimiter, source=path.name)
            rows += got
            skipped += [f"{path.name}: {b}" for b in bad]
        return rows, skipped


@dataclass
class CollectResult:
    new: int = 0
    duplicate: int = 0
    conflicts: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return (f"{self.new} new, {self.duplicate} already logged, "
                f"{len(self.conflicts)} conflicting, {len(self.skipped)} skipped")


class Collector:
    """Append rows to the ledger. The first value logged for an event is the one that counts: a
    later file that disagrees is reported as a conflict and not written."""

    def __init__(self, log_dir: Path, version: str = "scores"):
        self.log = PredictionLog(Path(log_dir), version)

    def run(self, sources: list[ScoreSource], now: datetime | None = None) -> CollectResult:
        now = now or datetime.now(UTC)
        if now.tzinfo is None:
            raise ValueError("now must be timezone-aware")
        seen = {r["event_key"]: r["value"] for r in self.log.records() if "event_key" in r}
        result = CollectResult()
        fresh: list[dict] = []
        for source in sources:
            rows, skipped = source.rows()
            result.skipped += skipped
            for row in rows:
                key = row.event_key
                if key in seen:
                    if seen[key] == row.value:
                        result.duplicate += 1
                    else:
                        result.conflicts.append(
                            f"{key}: logged {seen[key]}, {row.source or source.name} has {row.value}")
                    continue
                seen[key] = row.value
                fresh.append({
                    "logged_at": now.astimezone(UTC).isoformat(), "event_key": key,
                    "asof": row.asof.isoformat(), "observed_at": row.observed_at,
                    "ticker": row.ticker, "score": row.score, "value": row.value,
                    "source": row.source or source.name,
                })
        self.log.append_many(fresh)
        result.new = len(fresh)
        return result
