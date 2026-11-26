"""快手企业号半适配器。

只交付 client、凭证位与回放夹具；默认 ``live=False``，
开放平台企业资质审核通过后才允许打开。
"""
from __future__ import annotations

from .base import InboundMessage
from .capabilities import CAPABILITIES
from .half import HalfAdapter


class KuaishouAdapter(HalfAdapter):
    platform = "kuaishou"
    capability = CAPABILITIES["kuaishou"]
    default_base = "https://open.kuaishou.com"
    send_text_path = "/openapi/message/send"
    send_image_path = "/openapi/message/send_image"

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
        data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
        event = str(payload.get("type") or payload.get("event") or data.get("type") or "")
        if event not in {"message", "comment", "comment_create"}:
            return []
        msg_id = str(data.get("msg_id") or data.get("comment_id") or "")
        if not msg_id or not self._remember(msg_id):
            return []
        text = str(data.get("content") or data.get("text") or "").strip()
        if not text:
            return []
        user_id = str(data.get("sender_id") or data.get("user_id") or "")
        is_comment = "comment" in event
        return [
            InboundMessage(
                platform=self.platform,
                session_id=(
                    f"kuaishou:photo:{data.get('photo_id')}" if is_comment else f"kuaishou:user:{user_id}"
                ),
                platform_msg_id=msg_id,
                text=text,
                user_id=user_id,
                user_name=str(data.get("sender_name") or data.get("user_name") or user_id),
                chat_type="group" if is_comment else "private",
                at_me=is_comment,
                raw={"event": event, "photo_id": data.get("photo_id")},
            )
        ]
