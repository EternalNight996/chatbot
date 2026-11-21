"""把 OneBot 协议端的真实账号信息同步成总控台的「员工」。

场景：SnowLuma / NapCat / LLBot 登录后，ccp 自动发现账号与群列表，
自动建员工（名字 = 真实昵称）、写入 self_id 和群配置，无需手动 connect_qq。
"""
from __future__ import annotations

import json
import logging

import httpx

from ..db import Database
from ..services.bots import BotService

logger = logging.getLogger(__name__)


async def _call(client: httpx.AsyncClient, base: str, action: str, token: str) -> dict | None:
    headers = {"content-type": "application/json"}
    if token:
        headers["authorization"] = f"Bearer {token}"
    try:
        resp = await client.post(f"{base}/{action}", json={}, headers=headers)
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:
        logger.debug("onebot sync: %s failed: %r", action, exc)
        return None
    if isinstance(data, dict) and data.get("status") == "failed":
        return None
    return data.get("data") if isinstance(data, dict) else None


async def sync_account(
    *,
    db: Database,
    bots: BotService,
    base_url: str,
    token: str = "",
    ingest=None,
) -> dict | None:
    """同步一次账号信息，返回对应的员工记录。"""
    base = base_url.rstrip("/")
    async with httpx.AsyncClient(timeout=10.0) as client:
        login = await _call(client, base, "get_login_info", token)
        if not login:
            return None
        groups = await _call(client, base, "get_group_list", token) or []

    self_id = str(login.get("user_id") or "")
    nickname = str(login.get("nickname") or self_id or "QQ")
    group_ids = [int(g["group_id"]) for g in groups if g.get("group_id")]
    group_names = {str(g["group_id"]): str(g.get("group_name") or "") for g in groups}

    rows = await db.query("SELECT id, name, config FROM bots WHERE transport = 'onebot'")
    target = None
    for row in rows:
        try:
            cfg = json.loads(row.get("config") or "{}")
        except json.JSONDecodeError:
            cfg = {}
        if str(cfg.get("self_id") or "") == self_id:
            target = row
            break

    if target is None and rows and not self_id:
        target = rows[0]

    if target is None:
        bot = await bots.create(
            platform="qq",
            name=nickname,
            title="QQ 助手",
            persona="你是 QQ 群里的助手，先给结论再给步骤。",
            transport="onebot",
            endpoint="onebot",
            config={
                "self_id": self_id,
                "nickname": nickname,
                # groups 是人工维护的回复白名单；自动同步只记录发现到的群，不写入白名单。
                "groups": [],
                "discovered_groups": group_ids,
                "group_names": group_names,
                "users": [],
                "auto": True,
            },
        )
        logger.info("onebot sync: created bot %s (%s)", bot["id"], nickname)
        return bot

    cfg = {}
    try:
        cfg = json.loads(target.get("config") or "{}")
    except json.JSONDecodeError:
        pass
    auto = bool(cfg.get("auto"))
    default_names = {"QQ小水", "小水", "QQ助手", "QQ"}
    if target.get("name") in default_names:
        auto = True
    cfg.update(
        {
            "self_id": self_id,
            "nickname": nickname,
            # 只更新展示用的群名与发现列表；绝不覆盖人工白名单 config.groups。
            "discovered_groups": group_ids,
            "group_names": group_names,
        }
    )
    cfg.setdefault("groups", [])
    cfg["auto"] = auto
    patch: dict = {"config": cfg}
    # 自动建的员工：昵称以真实 QQ 昵称为准
    if auto and target.get("name") != nickname:
        patch["name"] = nickname
    updated = await bots.update(target["id"], patch)
    logger.info(
        "onebot sync: %s -> %s, groups=%s", self_id, nickname, len(group_ids)
    )
    return updated