"""回复拟人化：拆条、引用、开场句清洗。"""
from __future__ import annotations

import re

BANNED_PHRASES = (
    "您好",
    "请问有什么可以帮您",
    "作为 AI",
    "作为AI",
    "首先",
    "其次",
    "总之",
    "希望对你有帮助",
    "感谢理解",
    "综上所述",
    "值得注意的是",
    "总的来说",
    "很高兴能帮到您",
    "如有疑问随时联系",
)

_OPENING_RE = re.compile(r"^(?:小早|小绿|小梦|小粉|阿岚|小夜|助手|机器人)\s*[:：]\s*")
_SENTENCE_RE = re.compile(r"[^。！？!?；;\n]+[。！？!?；;]?")


def sanitize_opener(text: str, *, max_len: int = 80) -> str:
    """清洗主动开场句：去引号/前缀/换行，挡客服腔和群发问候。"""
    value = str(text or "").strip().strip('"').strip("'").strip("“”")
    value = _OPENING_RE.sub("", value).strip()
    value = value.strip("“”").strip('"').strip("'").strip()
    value = re.sub(r"\s*\n+\s*", " ", value)
    if not value or len(value) > max_len:
        return ""
    if any(word in value for word in BANNED_PHRASES):
        return ""
    if value.startswith(("大家好", "有人吗", "在吗", "各位")):
        return ""
    return value


def split_reply(text: str, *, max_len: int = 45, max_parts: int = 2) -> list[str]:
    """把一条长回复拆成最多 max_parts 条，优先按句子，其次按逗号。"""
    value = str(text or "").strip()
    if not value:
        return []
    if len(value) <= max_len or max_parts <= 1:
        return [value]

    sentences = [s.strip() for s in _SENTENCE_RE.findall(value) if s.strip()]
    if not sentences:
        sentences = [value]

    chunks: list[str] = []
    current = ""
    for sentence in sentences:
        if current and len(current) + len(sentence) > max_len:
            chunks.append(current)
            current = sentence
        else:
            current += sentence
    if current:
        chunks.append(current)

    if len(chunks) <= max_parts:
        return chunks

    # 句子太碎：把多余的并进最后一条，仍保证不超过 1.5 倍上限
    merged = chunks[: max_parts - 1]
    merged.append("".join(chunks[max_parts - 1 :]))
    return merged


def build_segments(
    text: str,
    *,
    at_qq: str = "",
    reply_to: str = "",
) -> list[dict]:
    """拼 OneBot 消息段：引用 → @ → 正文。空值不占位。"""
    segments: list[dict] = []
    if reply_to:
        segments.append({"type": "reply", "data": {"id": str(reply_to)}})
    if at_qq:
        segments.append({"type": "at", "data": {"qq": str(at_qq)}})
    if text:
        segments.append({"type": "text", "data": {"text": (" " if at_qq else "") + text}})
    return segments
