"""Global dashboard reads; shared-token guard matches the other management reads."""
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from .graphs import no_store
from .registry import authenticated
from dream.overview import OverviewReads


class Summary(BaseModel):
    tasks_total: int
    running_tasks: int
    queued_tasks: int
    completed_tasks: int
    findings_total: int
    critical_findings: int
    high_findings: int
    exposures_total: int
    tool_calls: int
    traffic_total: int


class Task(BaseModel):
    id: str
    goal: str
    description: str | None
    status: str
    execution_state: str
    round_no: int
    findings: int
    created_at: datetime
    updated_at: datetime
    goals_total: int
    goals_met: int
    in_flight: int
    recent_activity: datetime


class Finding(BaseModel):
    id: str
    task_id: str
    title: str
    severity: str
    created_at: datetime
    detail: str
    task_goal: str


class Activity(BaseModel):
    id: str
    task_id: str
    actor: str
    kind: str
    summary: str
    created_at: datetime


class Day(BaseModel):
    day: date
    tasks: int
    findings: int


class ExposureType(BaseModel):
    type: str
    count: int


class TaskState(BaseModel):
    state: str
    count: int


class TokenCounts(BaseModel):
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int


class TokenDay(TokenCounts):
    day: date


class TokenModel(BaseModel):
    model: str
    totals: TokenCounts
    daily: list[TokenDay]


class TokenUsage(BaseModel):
    available: bool
    model_calls: int
    measured_calls: int
    unmetered_calls: int
    all_time: TokenCounts
    totals: TokenCounts
    daily: list[TokenDay]
    models: list[TokenModel]


class SystemStatus(BaseModel):
    profile_count: int
    profiles_configured: bool
    traffic_capture_configured: bool
    default_model: str
    approvals_available: bool
    pending_approvals: int | None


class TrafficStatus(BaseModel):
    label: str
    count: int


class Overview(BaseModel):
    generated_at: datetime
    timezone: str
    period_days: int
    summary: Summary
    severity: dict[str, int]
    task_states: list[TaskState]
    exposure_types: list[ExposureType]
    trend: list[Day]
    recent_tasks: list[Task]
    recent_findings: list[Finding]
    activity: list[Activity]
    activity_counts: dict[str, int]
    traffic_status: list[TrafficStatus]
    token_usage: TokenUsage
    system: SystemStatus


router = APIRouter(prefix='/api', dependencies=[Depends(authenticated), Depends(no_store)])


@router.get('/overview', response_model=Overview)
async def overview(request: Request, days: int = Query(default=30, ge=7, le=365, json_schema_extra={'enum': [7, 30, 90, 180, 365]})):
    if days not in (7, 30, 90, 180, 365):
        raise HTTPException(422, 'invalid dashboard period')
    return await OverviewReads(request.app.state.pool).snapshot(days)
