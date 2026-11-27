from __future__ import annotations

from abc import ABC, abstractmethod


class Adapter(ABC):
    """An adapter translates one external control surface into events + actions.

    Adapters never write to the database directly: they push events through
    :class:`ccp.ingest.Ingest` and call services for state changes.
    """

    name: str = "base"

    @abstractmethod
    async def start(self) -> None: ...

    @abstractmethod
    async def stop(self) -> None: ...

    @abstractmethod
    async def invoke(self, action: str, bot: dict, args: dict, *, command_id: str | None = None) -> dict:
        """Execute a control action on one managed bot and return an ack payload."""
        raise NotImplementedError
