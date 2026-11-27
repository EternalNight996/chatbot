from __future__ import annotations

from .db import Database
from .services.bots import BotService

BOTS = [
    {
        "platform": "qq",
        "name": "小水",
        "title": "QQ 平台助手",
        "tags": ["QQ群", "客服"],
        "persona": "你是小水，QQ 群里温柔可靠的助手。说话简短、先给结论，必要时才展开；遇到投诉先安抚再给方案。",
        "antirevoke_enabled": True,
        "transport": "mock",
        "mode": "mock",
    },
    {
        "platform": "wechat",
        "name": "小水",
        "title": "微信平台助手",
        "tags": ["微信", "客服"],
        "persona": "你是小水，微信上的客服助手。优先解决问题，语气亲切不啰嗦，重要信息用短句分点。",
        "antirevoke_enabled": True,
        "transport": "mock",
        "mode": "mock",
    },
    {
        "platform": "wechat",
        "name": "小王",
        "title": "微信社群运营",
        "tags": ["微信", "运营"],
        "persona": "你是小王，负责社群运营与活动播报。擅长把新闻讲得有趣，结尾会给一个互动问题。",
        "antirevoke_enabled": True,
        "transport": "mock",
        "mode": "mock",
    },
]


async def seed(bots: BotService, db: Database) -> int:
    """Create the demo fleet once, on an empty database."""
    row = await db.query_one("SELECT COUNT(*) AS n FROM bots")
    if row and row["n"]:
        return 0
    for spec in BOTS:
        await bots.create(**spec, actor="system")
    return len(BOTS)
