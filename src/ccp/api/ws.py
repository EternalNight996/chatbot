from __future__ import annotations

import asyncio
import logging

from fastapi import WebSocket, WebSocketDisconnect

from ..ids import now_ms

logger = logging.getLogger(__name__)


async def events_ws(websocket: WebSocket) -> None:
    ctx = websocket.app.state.ctx
    try:
        since_id = int(websocket.query_params.get("since_id") or 0)
    except ValueError:
        since_id = 0

    await websocket.accept()
    queue = ctx.bus.subscribe()
    try:
        backlog, cursor = await ctx.observe.events(since_id=since_id, limit=ctx.settings.event_page_size)
        for event in backlog:
            await websocket.send_json({"type": "event", "event": event})
        await websocket.send_json(
            {
                "type": "ready",
                "cursor": cursor,
                "server_time": now_ms(),
                "replayed": len(backlog),
            }
        )
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=20)
            except asyncio.TimeoutError:
                await websocket.send_json({"type": "ping", "ts": now_ms()})
                continue
            await websocket.send_json({"type": "event", "event": event})
    except (WebSocketDisconnect, RuntimeError):
        pass
    except Exception:  # pragma: no cover - defensive
        logger.exception("websocket stream failed")
    finally:
        ctx.bus.unsubscribe(queue)
