from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class BotStats(BaseModel):
    events_1m: int = 0
    errors_5m: int = 0
    last_event_at: int | None = None


class CapabilityOut(BaseModel):
    capability: str
    supported: bool
    source: str = "probe"


class BotOut(BaseModel):
    id: str
    name: str
    platform: str
    platform_name: str = ""
    adapter: str = "mock"
    transport: str = "mock"
    status: str = "unknown"
    bound: bool = False
    account: str = ""
    title: str = ""
    work_state: str = "working"
    antirevoke_enabled: bool = True
    avatar_color: str = "#666666"
    tags: list[str] = []
    config: dict = {}
    description: str = ""
    duty: str = ""
    duty_since: int | None = None
    mode: str = "official"
    shift_id: str = ""
    shift_start: str = ""
    shift_end: str = ""
    shift_label: str = ""
    shift_active: bool = False
    created_at: int | None = None
    last_seen_at: int | None = None
    persona: str = ""
    persona_revision: int = 0
    persona_role_id: str = ""
    persona_name: str = ""
    capabilities: list[CapabilityOut] = []
    stats: BotStats = BotStats()


class BotListOut(BaseModel):
    items: list[BotOut]
    total: int


class EventOut(BaseModel):
    id: int
    ts: int
    bot_id: str | None = None
    platform: str | None = None
    kind: str
    session_id: str | None = None
    trace_id: str | None = None
    level: str = "info"
    payload: dict[str, Any] = {}


class EventListOut(BaseModel):
    items: list[EventOut]
    next_cursor: int


class HealthOut(BaseModel):
    bot_id: str
    status: str
    ok: bool | None = None
    latency_ms: int | None = None
    checked_at: int | None = None


class HealthListOut(BaseModel):
    items: list[HealthOut]


class MetricPoint(BaseModel):
    ts: int
    events: int
    errors: int
    llm_calls: int
    avg_latency_ms: float | None = None
    tokens_in: int = 0
    tokens_out: int = 0


class OverviewOut(BaseModel):
    bots_total: int
    bots_online: int
    events_1m: int
    errors_5m: int
    llm_calls_5m: int
    avg_latency_ms_5m: float | None = None
    p95_latency_ms_5m: float | None = None
    tokens_5m: int = 0
    server_time: int


class MetricsOut(BaseModel):
    window_min: int
    bucket_ms: int
    points: list[MetricPoint]
    overview: OverviewOut
