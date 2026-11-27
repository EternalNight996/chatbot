"""v1.5.0 渠道中台（P0）。

独立于 ``ccp.api`` 与 8787/8788 控制面：单独进程、单独 ``channel.db``、
三把 Bearer token。入口：

    python -m ccp.channel.migrate --db data/channel.db
    python -m ccp.channel.mcp_server --port 8790
"""

from __future__ import annotations

CHANNEL_MCP_VERSION = "1.5.0-p0"
CHANNEL_SCHEMA_VERSION = 1
SERVER_NAME = "ccp-channel-mcp"

__all__ = [
    "CHANNEL_MCP_VERSION",
    "CHANNEL_SCHEMA_VERSION",
    "SERVER_NAME",
]
