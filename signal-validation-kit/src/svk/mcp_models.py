"""MCP arac yanitlarinin tipli semalari."""

from __future__ import annotations

from pydantic import BaseModel


class Info(BaseModel):
    svk_version: str
    schema_version: str
    datasets: list[str]
    locks: list[str]

class Validation(BaseModel):
    ok: bool
    status: str = "checked"
    lock_state: str | None = None
    error_code: str | None = None
    plan_id: str | None = None
    ledger: str | None = None
    counts: dict[str, float] = {}
    located: int | None = None
    excluded: dict[str, int] = {}
    warnings: list[str] = []

class RunState(BaseModel):
    run_id: str | None = None
    status: str
    reused: bool | None = None
    error_code: str | None = None

class HypothesisSummary(BaseModel):
    id: str
    horizon_bars: int
    primary: bool
    n: int
    eligible_days: int
    effect: float | None
    p_adjusted: float | None
    decision: str

class Summary(BaseModel):
    run_id: str | None = None
    status: str
    decision: str | None = None
    error_code: str | None = None
    data_label: str | None = None
    plan_id: str | None = None
    hypotheses: list[HypothesisSummary] = []
    warnings: list[str] = []
    report_id: str | None = None
