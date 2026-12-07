"""微信协议注册表。

协议不是唯一的：不同协议支持的微信版本、接入方式和风险不同。
UI 选择协议时必须展示 supported_wechat，避免把 4.2 的客户端配到只支持 3.9 的协议上。
"""
from __future__ import annotations

WECHAT_PROTOCOLS = [
    {
        "id": "wechatauto",
        "name": "wechatauto",
        "label": "wechatauto（本地零 Hook）",
        "version": "1.3.0.3",
        "supported_wechat": "4.1.12+（实测 4.1.15.53 / 4.2.0.11 / 4.2.0.53 / 4.2.1.11）",
        "min_wechat": "4.1.12",
        "tested_wechat": ["4.1.15.53", "4.2.0.11", "4.2.0.53", "4.2.1.11"],
        "method": "本地数据库只读 + UIA 发送",
        "risk": "低–中",
        "status": "ready",
        "bridge_port": 19501,
    },
    {
        "id": "wechatferry",
        "name": "WeChatFerry",
        "label": "WeChatFerry（Hook）",
        "version": "—",
        "supported_wechat": "3.9.x 特定版本（不支持 4.x）",
        "min_wechat": "3.9.0",
        "tested_wechat": [],
        "method": "注入 / Hook",
        "risk": "高",
        "status": "planned",
        "bridge_port": None,
    },
    {
        "id": "wechat_llm_bridge",
        "name": "wechat-llm-bridge",
        "label": "wechat-llm-bridge（UIA）",
        "version": "—",
        "supported_wechat": "4.1.8.x",
        "min_wechat": "4.1.8",
        "tested_wechat": ["4.1.8.x"],
        "method": "UIA 独立聊天窗",
        "risk": "低",
        "status": "planned",
        "bridge_port": None,
    },
]


def list_protocols() -> list[dict]:
    return [dict(item) for item in WECHAT_PROTOCOLS]


def get_protocol(protocol_id: str) -> dict | None:
    key = str(protocol_id or "wechatauto").strip()
    return next((dict(item) for item in WECHAT_PROTOCOLS if item["id"] == key), None)
