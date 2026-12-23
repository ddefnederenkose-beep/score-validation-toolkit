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


class PlainRow(BaseModel):
    question: str
    status: str
    text: str

class GateCheck(BaseModel):
    code: str
    label: str
    status: str
    detail: str

class Explanation(BaseModel):
    run_id: str | None = None
    status: str
    error_code: str | None = None
    decision: str | None = None
    headline: str | None = None
    rows: list[PlainRow] = []
    gate_checks: list[GateCheck] = []
    not_claimed: list[str] = []
    next_step: str | None = None

class SufficiencyAnswer(BaseModel):
    effect: float
    power_at_data_days: float | None = None
    days_needed: int | None = None

class Sufficiency(BaseModel):
    status: str
    error_code: str | None = None
    unit: str | None = None
    n_symbols: int | None = None
    data_days: int | None = None
    located: int | None = None
    days_tried: list[int] = []
    target_power: float | None = None
    reps: int | None = None
    answers: list[SufficiencyAnswer] = []
    note: str | None = None
