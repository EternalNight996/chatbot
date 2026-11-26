from __future__ import annotations

from pydantic import BaseModel, Field


class CreateBotIn(BaseModel):
    platform: str
    name: str
    title: str = ""
    persona: str = ""
    tags: list[str] = Field(default_factory=list)
    antirevoke_enabled: bool = True
    work_state: str = "working"
    transport: str = "mock"
    endpoint: str | None = None
    config: dict = Field(default_factory=dict)
    mode: str = "official"
    shift_id: str = ""
    shift_start: str = ""
    shift_end: str = ""
    shift_label: str = ""


class PatchBotIn(BaseModel):
    name: str | None = None
    title: str | None = None
    tags: list[str] | None = None
    antirevoke_enabled: bool | None = None
    config: dict | None = None
    mode: str | None = None
    shift_id: str | None = None
    shift_start: str | None = None
    shift_end: str | None = None
    shift_label: str | None = None


class WorkIn(BaseModel):
    enabled: bool


class PersonaIn(BaseModel):
    text: str
    base_revision: int | None = None


class CommandIn(BaseModel):
    text: str | None = None
    action: str | None = None
    bot_ids: list[str] | None = None
    args: dict | None = None
    idempotency_key: str | None = None


class QrIn(BaseModel):
    platform: str


class TokenIn(BaseModel):
    platform: str
    token: str

class DevToolIn(BaseModel):
    name: str
    arguments: dict = Field(default_factory=dict)