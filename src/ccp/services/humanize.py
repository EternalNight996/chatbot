"""拟人化输出：禁用机器味句式、字数口径、拆条。

测试口径（tests/test_r1_humanize.py）：
- 禁用句式 >= 20 条，清洗后 0 命中；
- 普通回复 <= 40 字；步骤类 <= 80 字；
- 不改变事实内容，只删机器腔/截断。
"""
from __future__ import annotations

import re

# 每条都是判定用例来源；顺序即优先级。
ROBOTIC_PATTERNS: tuple[tuple[str, str], ...] = (
    ("as_ai", r"作为\s*(?:一个)?\s*(?:AI|人工智能|语言模型|智能助手)"),
    ("i_am_ai", r"我(?:是|作为)(?:一个)?\s*(?:AI|人工智能|语言模型|智能助手|AI\s*助手)"),
    ("as_assistant", r"作为(?:一个)?(?:AI\s*)?助手"),
    ("following", r"以下(?:是|为)"),
    ("firstly", r"首先[，,、]"),
    ("secondly", r"其次[，,、]"),
    ("lastly", r"最后[，,、]"),
    ("hope_helpful", r"希望(?:对你|对您|能)(?:有(?:所)?帮助|帮到你|帮到您)"),
    ("how_can_i_help", r"(?:有)?什么(?:可以|能)(?:帮|为)(?:您|你)"),
    ("anything_else", r"(?:请问)?(?:还)?(?:有)?(?:什么|其他)(?:可以|需要)(?:帮|为)(?:您|你)"),
    ("glad_service", r"很高兴(?:为您|为你|能)(?:服务|帮到)"),
    ("thanks_understanding", r"感谢(?:您的|你的)?(?:理解|支持|耐心)"),
    ("in_summary", r"综上所述|总的来说|总之[，,]"),
    ("worth_noting", r"值得(?:注意|一提)的是"),
    ("note_that", r"需要(?:注意|说明)的是[，,]"),
    ("if_any_question", r"(?:如果|若)(?:您|你)(?:有)?(?:任何)?(?:疑问|问题)"),
    ("ask_me", r"(?:请|可以)随时(?:联系|提问|问我)"),
    ("need_me", r"请问(?:需要|要不要)我"),
    ("i_will_for_you", r"我(?:将|会|来)(?:为您|为你)"),
    ("answer_for_you", r"(?:为您|为你)(?:解答|处理|服务)"),
    ("per_request", r"根据(?:您的|你的)要求"),
    ("done_for_you", r"已(?:为您|为你)(?:完成|处理|设置)"),
    ("cant_help", r"抱歉[，,]\s*我(?:无法|不能)"),
    ("language_model", r"语言模型"),
    ("dear_user", r"亲爱的(?:用户|朋友)"),
    ("welcome_ask", r"欢迎(?:提问|咨询)"),
    ("markdown_header", r"^\s*#{1,6}\s+"),
    ("bold_label", r"\*\*[^*]{1,20}\*\*[：:]?"),
)

_COMPILED = tuple((name, re.compile(pattern, re.I)) for name, pattern in ROBOTIC_PATTERNS)
_OPENING_RE = re.compile(r"^(?:小早|小绿|小梦|小粉|阿岚|小夜|助手|机器人)\s*[:：]\s*")
# 小说式旁白/动作：只写说出口的话，不演“眼波流转”。
_STAGE_ACTION_RE = re.compile(
    r"[（(][^（）()]{0,30}(?:停顿|沉默|叹气|眼波|眼神|神情|嘴角|眉头|挑眉|眨眼|垂眸|"
    r"歪头|抬手|靠近|后退|轻笑|笑|愣|怔|咬唇|低声|轻声|语气|声音)[^（）()]{0,30}[）)]"
)
_STAGE_STAR_RE = re.compile(r"\*[^*\n]{1,30}\*")

def _strip_stage_actions(text: str) -> str:
    value = _STAGE_ACTION_RE.sub("", str(text or ""))
    value = _STAGE_STAR_RE.sub("", value)
    return value

_SENTENCE_RE = re.compile(r"[^。！？!?；;\n]+[。！？!?；;]?")
_STEP_RE = re.compile(r"(?:步骤|第一步|第二步|第1步|1[.、]|2[.、]|首先|然后|接着)")
_FALLBACK = "这个我得看下，稍等。"


def detect_robotic(text: str) -> list[str]:
    """返回命中的禁用句式 id（空列表=干净）。"""
    value = str(text or "")
    hits: list[str] = []
    for name, pattern in _COMPILED:
        if pattern.search(value):
            hits.append(name)
    return hits


def is_step_answer(text: str) -> bool:
    return bool(_STEP_RE.search(str(text or "")))


def _strip_sentence(sentence: str) -> str:
    value = sentence.strip()
    value = _OPENING_RE.sub("", value)
    value = re.sub(r"^\s*[-*•]\s*", "", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def _clean(text: str) -> str:
    value = _strip_stage_actions(str(text or "").strip())
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = re.sub(r"```.*?```", "", value, flags=re.S)
    value = re.sub(r"[ \t]+", " ", value)
    sentences = [s for s in _SENTENCE_RE.findall(value) if s.strip()]
    if not sentences:
        sentences = [value]
    kept: list[str] = []
    for sentence in sentences:
        cleaned = _strip_sentence(sentence)
        if not cleaned:
            continue
        if detect_robotic(cleaned):
            continue
        kept.append(cleaned)
    out = "".join(kept).strip()
    # 二次兜底：短句里仍夹带禁用词的，整段删掉。
    for _ in range(3):
        if not detect_robotic(out):
            break
        out = "".join(
            s for s in _SENTENCE_RE.findall(out) if s.strip() and not detect_robotic(s)
        ).strip()
    return out


def _clean_pretty(text: str) -> str:
    """保留换行和列表，只清机器腔/代码块，供长回复排版。"""
    value = _strip_stage_actions(str(text or "").strip().replace("\r\n", "\n").replace("\r", "\n"))
    value = re.sub(r"```.*?```", "", value, flags=re.S)
    value = re.sub(r"[ \t]+", " ", value)
    lines = []
    for line in value.split("\n"):
        raw = line.rstrip()
        if not raw.strip():
            if lines and lines[-1] != "":
                lines.append("")
            continue
        cleaned = _OPENING_RE.sub("", raw.strip())
        if detect_robotic(cleaned):
            continue
        lines.append(cleaned)
    while lines and lines[0] == "":
        lines.pop(0)
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines).strip()


def _truncate(text: str, max_chars: int) -> str:
    value = text.strip()
    if len(value) <= max_chars:
        return value
    cut = value[: max_chars - 1]
    for sep in ("。", "！", "？", "；", "，", ",", " "):
        idx = cut.rfind(sep)
        if idx >= max_chars // 2:
            return cut[: idx + 1].rstrip() + ("…" if sep not in "。！？" else "")
    return cut.rstrip() + "…"


def finalize_reply(text: str, *, max_chars: int | None = None, pretty: bool = False) -> str:
    """清洗 + 字数口径：普通 40 字，步骤 80 字（可用 max_chars 覆盖）。"""
    cleaned = _clean_pretty(text) if pretty else _clean(text)
    if not cleaned:
        return _FALLBACK
    limit = max_chars if max_chars is not None else (80 if is_step_answer(cleaned) else 40)
    cleaned = _truncate(cleaned, int(limit))
    # 截断可能把禁用句式切出来（概率极低），最后再清一次。
    if detect_robotic(cleaned):
        cleaned = _clean(cleaned)
    return cleaned or _FALLBACK


def sanitize_opener(text: str, *, max_len: int = 80) -> str:
    """清洗主动开场句：去引号/前缀/换行，挡客服腔和群发问候。"""
    value = str(text or "").strip().strip('"').strip("'").strip("“”")
    value = _OPENING_RE.sub("", value).strip()
    value = value.strip("“”").strip('"').strip("'").strip()
    value = re.sub(r"\s*\n+\s*", " ", value)
    if not value or len(value) > max_len:
        return ""
    if detect_robotic(value):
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
