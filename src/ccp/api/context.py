from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..bus import EventBus
from ..config import Settings
from ..db import Database
from ..ids import now_ms
from ..ingest import Ingest
from ..services.antirevoke import AntirevokeService
from ..services.bots import BotService
from ..services.commands import CommandService
from ..services.fleet import FleetService
from ..services.observe import ObserveService
from ..services.onboarding import OnboardingService
from ..writer import Writer


@dataclass
class AppContext:
    settings: Settings
    db: Database
    writer: Writer
    bus: EventBus
    ingest: Ingest
    fleet: FleetService
    observe: ObserveService
    bots: BotService
    onboarding: OnboardingService
    commands: CommandService
    antirevoke: AntirevokeService
    onebot: Any = None
    wechat_queue: Any = None
    gateway: Any = None
    watchdog: Any = None
    official: Any = None
    official_onboard: Any = None
    snowcat: Any = None
    instances: Any = None
    driver: Any = None
    ai: Any = None
    persona_memory: Any = None
    shift_manager: Any = None
    notifier: Any = None
    groups: Any = None
    group_auth: Any = None
    bot_config: Any = None
    persona_profile: Any = None
    compliance: Any = None
    eternal_memory: Any = None
    qzone_auth: Any = None
    qzone_provider: Any = None
    native_faces: Any = None
    recommendation: Any = None
    recruit: Any = None
    channels: Any = None
    started_at: int = 0

    def __post_init__(self) -> None:
        if not self.started_at:
            self.started_at = now_ms()