"""Append-only, hash-chained log (e.g. of predictions or scores) and a code lock.

* Each line is JSON; ``hash`` = sha256(prev_hash + canonical JSON of the record without ``hash``).
  Editing or deleting any earlier line breaks every later hash (``verify``).
* The log is opened in append mode only. The first record for a ``model_version`` writes
  ``LOCK_<version>.json`` with the code hash and git commit; later records must match that
  code hash or logging is refused. Data refreshes do not change the code hash.
* To score a log fairly, count only the EARLIEST record per event and only if it was logged
  before the outcome became known; that join depends on the event data and is left to the caller.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pandas as pd

GENESIS = "0" * 64


class LockViolation(RuntimeError):
    pass


def _canon(rec: dict) -> str:
    return json.dumps(rec, sort_keys=True, separators=(",", ":"), default=str)


def _hash(prev: str, rec: dict) -> str:
    return hashlib.sha256((prev + _canon(rec)).encode()).hexdigest()


def git_state(repo: Path) -> dict:
    def run(*a):
        return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True).stdout.strip()

    return {"git_commit": run("rev-parse", "HEAD"), "git_dirty": bool(run("status", "--porcelain"))}


class PredictionLog:
    def __init__(self, log_dir: Path, version: str):
        self.dir = Path(log_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.version = version
        self.path = self.dir / f"predictions_{version}.jsonl"
        self.lock_path = self.dir / f"LOCK_{version}.json"

    def records(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text().splitlines() if line.strip()]

    def _last_hash(self) -> str:
        recs = self.records()
        return recs[-1]["hash"] if recs else GENESIS

    def check_lock(self, code_hash: str, repo_state: dict, logged_at: pd.Timestamp) -> None:
        if self.lock_path.exists():
            lock = json.loads(self.lock_path.read_text())
            if lock["code_hash"] != code_hash:
                raise LockViolation(
                    f"model code/hyperparameters changed since the lock of {self.version} "
                    f"({lock['locked_at']}). Create a new model_version instead of editing."
                )
            return
        if repo_state["git_dirty"]:
            raise LockViolation("refusing to start a lock with uncommitted changes; commit first")
        self.lock_path.write_text(
            json.dumps(
                {"model_version": self.version, "locked_at": logged_at.isoformat(),
                 "code_hash": code_hash, **repo_state}, indent=2) + "\n"
        )

    def append(self, rec: dict) -> dict:
        prev = self._last_hash()
        rec = {**rec, "prev_hash": prev}
        rec["hash"] = _hash(prev, rec)
        with open(self.path, "a") as fh:  # append-only by construction
            fh.write(_canon(rec) + "\n")
        return rec

    def append_many(self, recs: list[dict]) -> list[dict]:
        """Append several records in order, reading the chain head once (``append`` re-reads the
        whole file each time, which is quadratic for thousands of records)."""
        prev = self._last_hash()
        written = []
        with open(self.path, "a") as fh:
            for rec in recs:
                rec = {**rec, "prev_hash": prev}
                rec["hash"] = _hash(prev, rec)
                fh.write(_canon(rec) + "\n")
                prev = rec["hash"]
                written.append(rec)
        return written

    def verify(self) -> tuple[bool, str]:
        prev = GENESIS
        for i, rec in enumerate(self.records()):
            body = {k: v for k, v in rec.items() if k != "hash"}
            if rec["prev_hash"] != prev or _hash(prev, body) != rec["hash"]:
                return False, f"chain broken at line {i + 1}"
            prev = rec["hash"]
        return True, f"{len(self.records())} records, chain intact"
