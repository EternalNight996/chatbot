"""抖音企业号半适配器。

只交付：client（请求构造）、凭证位、真实响应结构的回放夹具。
默认 ``live=False``；开放平台企业资质 + 评论/私信经营能力审核通过前不发请求。
"""
from __future__ import annotations

from typing import Any

from .base import ChannelError, InboundMessage
from .capabilities import CAPABILITIES
from .half import HalfAdapter


class DouyinAdapter(HalfAdapter):
    platform = "douyin"
    capability = CAPABILITIES["douyin"]
    default_base = "https://open.douyin.com"
    send_text_path = "/api/douyin/v1/im/send_msg/"
    send_image_path = "/api/douyin/v1/im/send_image/"

    async def on_message(
        self,
        payload: dict,
        *,
        headers: dict[str, str] | None = None,
        query: dict[str, str] | None = None,
        raw_body: str | bytes | None = None,
    ) -> list[InboundMessage]:
        if not isinstance(payload, dict):
            return []
        event = str(payload.get("event") or payload.get("type") or "")
        data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
        if event not in {"im_receive_msg", "im_message", "comment", "comment_create"}:
            return []
        msg_id = str(data.get("msg_id") or data.get("comment_id") or "")
        if not msg_id or not self._remember(msg_id):
            return []
        text = str(data.get("content") or data.get("text") or "").strip()
        if not text:
            return []
        from_user = str(data.get("from_user_id") or data.get("user_id") or "")
        is_comment = event.startswith("comment")
        return [
            InboundMessage(
                platform=self.platform,
                session_id=(
                    f"douyin:comment:{data.get('item_id')}" if is_comment else f"douyin:user:{from_user}"
                ),
                platform_msg_id=msg_id,
                text=text,
                user_id=from_user,
                user_name=str(data.get("user_nickname") or from_user),
                chat_type="group" if is_comment else "private",
                at_me=is_comment,
                image_urls=[str(data["image_url"])] if data.get("image_url") else [],
                raw={"event": event, "item_id": data.get("item_id")},
            )
        ]
