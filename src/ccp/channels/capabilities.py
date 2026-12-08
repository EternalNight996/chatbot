"""13 平台 capability 矩阵（唯一口径）。

平台命名与产品页/适配器对齐；``notes`` 写明资质、限制与未验证点，
不做「已接入」的夸大：``live`` 只表示代码可发真实请求，不表示本机已配凭证。
"""
from __future__ import annotations

from .base import ChannelCapability

CAPABILITIES: dict[str, ChannelCapability] = {
    "qq_onebot": ChannelCapability(
        platform="qq_onebot",
        label="QQ 个人号（OneBot v11）",
        official_api=False,
        requires_approval=False,
        can_send_text=True,
        can_send_image=True,
        can_receive=True,
        notes="经 NapCat/Lagrange 协议端接入；非腾讯官方 API，协议端掉线需重连。",
    ),
    "qq_official": ChannelCapability(
        platform="qq_official",
        label="QQ 官方机器人",
        official_api=True,
        requires_approval=False,
        can_send_text=True,
        can_send_image=False,
        can_receive=True,
        notes="开放平台 v2；群聊需 @ 机器人触发，需 AppID/Secret；现有实现只发文本。",
    ),
    "telegram": ChannelCapability(
        platform="telegram",
        label="Telegram Bot",
        official_api=True,
        requires_approval=False,
        can_send_text=True,
        can_send_image=True,
        can_receive=True,
        notes="getUpdates 长轮询，可切 webhook（X-Telegram-Bot-Api-Secret-Token 验签）。",
    ),
    "discord": ChannelCapability(
        platform="discord",
        label="Discord Bot",
        official_api=True,
        requires_approval=False,
        can_send_text=True,
        can_send_image=True,
        can_receive=True,
        notes="Gateway WebSocket + MESSAGE_CREATE；需开启 Message Content intent。",
    ),
    "feishu": ChannelCapability(
        platform="feishu",
        label="飞书自建应用",
        official_api=True,
        requires_approval=False,
        can_send_text=True,
        can_send_image=True,
        can_receive=True,
        notes="事件订阅 v2 回调（签名/AES 解密）+ 租户 token；长连接需配置 event_ws_url。",
    ),
    "wecom": ChannelCapability(
        platform="wecom",
        label="企业微信自建应用",
        official_api=True,
        requires_approval=False,
        can_send_text=True,
        can_send_image=True,
        can_receive=True,
        notes="应用消息 + 回调验签/AES；群机器人 webhook 复用同一适配器的 webhook_url 模式。",
    ),
    "wecom_aibot": ChannelCapability(
        platform="wecom_aibot",
        label="企业微信智能机器人",
        official_api=True,
        requires_approval=False,
        can_send_text=True,
        can_send_image=False,
        can_receive=True,
        notes="官方 WebSocket 长连接；BotID/Secret，无需公网回调；支持扫码授权。",
    ),
    "wecom_bot": ChannelCapability(
        platform="wecom_bot",
        label="企业微信群机器人",
        official_api=True,
        requires_approval=False,
        can_send_text=True,
        can_send_image=True,
        can_receive=False,
        notes="仅 webhook 出站，不能收消息；key 属于敏感凭证。",
    ),
    "wechat_mp": ChannelCapability(
        platform="wechat_mp",
        label="微信公众号（服务号/订阅号）",
        official_api=True,
        requires_approval=False,
        can_send_text=True,
        can_send_image=True,
        can_receive=True,
        notes="服务器回调 sha1 验签（可选 AES）+ 客服消息；48 小时会话窗口限制。",
    ),
    "wechat_personal": ChannelCapability(
        platform="wechat_personal",
        label="微信个人号",
        official_api=False,
        requires_approval=False,
        can_send_text=False,
        can_send_image=False,
        can_receive=False,
        notes="无官方 API；协议 hook 违规封号，明确不做。",
        status="not_supported",
        live=False,
    ),
    "douyin": ChannelCapability(
        platform="douyin",
        label="抖音企业号",
        official_api=True,
        requires_approval=True,
        can_send_text=True,
        can_send_image=True,
        can_receive=True,
        notes="开放平台需企业资质 + 评论/私信经营能力审核；当前只交付 client 与回放夹具（live=false）。",
        status="requires_approval",
        live=False,
    ),
    "kuaishou": ChannelCapability(
        platform="kuaishou",
        label="快手企业号",
        official_api=True,
        requires_approval=True,
        can_send_text=True,
        can_send_image=True,
        can_receive=True,
        notes="开放平台需企业资质审核；当前只交付 client 与回放夹具（live=false）。",
        status="requires_approval",
        live=False,
    ),
    "xiaohongshu": ChannelCapability(
        platform="xiaohongshu",
        label="小红书专业号",
        official_api=False,
        requires_approval=True,
        can_send_text=False,
        can_send_image=False,
        can_receive=False,
        notes="无公开开放平台，私信/发布无 API；只交付回放夹具与 not_supported 发送口径。",
        status="requires_approval",
        live=False,
    ),
    "mock": ChannelCapability(
        platform="mock",
        label="本地仿真渠道",
        official_api=False,
        requires_approval=False,
        can_send_text=True,
        can_send_image=False,
        can_receive=True,
        notes="仅测试/演示用，不出网；不计入真实平台接入。",
    ),
}

# 产品页/接口里的别名 -> 矩阵键
ALIASES = {
    "qq": "qq_onebot",
    "personal": "qq_onebot",
    "official": "qq_official",
    "wechat": "wechat_personal",
    "xhs": "xiaohongshu",
    "wecom_group": "wecom_bot",
}


def normalize_platform(platform: str) -> str:
    key = str(platform or "").strip().lower()
    return ALIASES.get(key, key)


def capability_of(platform: str) -> ChannelCapability:
    key = normalize_platform(platform)
    cap = CAPABILITIES.get(key)
    if cap is None:
        raise KeyError(f"unsupported_platform: {platform}")
    return cap


def matrix() -> list[dict]:
    return [CAPABILITIES[key].as_dict() for key in CAPABILITIES]


def matrix_json() -> dict:
    return {"version": "1.7.0", "count": len(CAPABILITIES), "items": matrix()}
