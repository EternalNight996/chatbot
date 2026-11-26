"""小红书专业号半适配器。

小红书没有公开开放平台（私信/发布无官方 API），因此：
- ``official_api=False``、``status=requires_approval``；
- 只保留 client 骨架、凭证位与回放夹具；
- ``send_*`` 永远不产生网络请求，返回 ``not_supported`` / ``requires_approval``。
"""
from __future__ import annotations

from .base import InboundMessage, SendResult
from .capabilities import CAPABILITIES
from .half import HalfAdapter


class XiaohongshuAdapter(HalfAdapter):
    platform = "xiaohongshu"
    capability = CAPABILITIES["xiaohongshu"]
    default_base = "https://open.xiaohongshu.com"
    send_text_path = ""
    send_image_path = ""

    async def send_text(self, session_id: str, text: str, **kwargs) -> SendResult:
        if not str(text or "").strip():
            return SendResult(ok=False, error_code="empty_content")
        return SendResult(ok=False, error_code="not_supported", detail={"reason": "xiaohongshu_no_public_api"})

    async def send_image(self, session_id: str, image: str, **kwargs) -> SendResult:
        if not str(image or "").strip():
            return SendResult(ok=False, error_code="empty_content")
        return SendResult(ok=False, error_code="not_supported", detail={"reason": "xiaohongshu_no_public_api"})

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
        if event not in {"note_comment", "comment_create", "message"}:
            return []
        msg_id = str(data.get("comment_id") or data.get("msg_id") or "")
        if not msg_id or not self._remember(msg_id):
            return []
        text = str(data.get("content") or "").strip()
        if not text:
            return []
        user_id = str(data.get("user_id") or "")
        is_comment = "comment" in event
        return [
            InboundMessage(
                platform=self.platform,
                session_id=(
                    f"xiaohongshu:note:{data.get('note_id')}" if is_comment else f"xiaohongshu:user:{user_id}"
                ),
                platform_msg_id=msg_id,
                text=text,
                user_id=user_id,
                user_name=str(data.get("nickname") or user_id),
                chat_type="group" if is_comment else "private",
                at_me=is_comment,
                raw={"event": event, "note_id": data.get("note_id")},
            )
        ]
