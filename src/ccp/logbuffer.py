"""进程内日志环形缓冲：给 UI 提供系统日志。"""
from __future__ import annotations

import logging
from collections import deque

_LEVELS = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}


class LogBuffer(logging.Handler):
    def __init__(self, capacity: int = 1500) -> None:
        super().__init__(level=logging.INFO)
        self._items = deque(maxlen=capacity)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._items.append({
                "ts": int(record.created * 1000),
                "level": record.levelname,
                "logger": record.name,
                "msg": record.getMessage(),
            })
        except Exception:
            pass

    def query(self, limit: int = 200, level: str = "", since: int = 0) -> list:
        floor = _LEVELS.get((level or "").upper(), 0)
        items = [x for x in self._items if x["ts"] >= since and _LEVELS.get(x["level"], 20) >= floor]
        return items[-limit:]

    def clear(self) -> None:
        self._items.clear()


LOG_BUFFER = LogBuffer()


def install(level: str = "INFO") -> None:
    root = logging.getLogger()
    root.setLevel(getattr(logging, (level or "INFO").upper(), logging.INFO))
    if LOG_BUFFER not in root.handlers:
        root.addHandler(LOG_BUFFER)
