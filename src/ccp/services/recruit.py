"""拉人与合规（R1 / E）。

边界（产品红线，不实现绕过）：
- 招募信息只写进 QQ 个人资料，不在群里发链接、不群发、不私聊陌生人；
- 群里只在被 @ 或话题相关时说一句自然话术，单群每小时 <= 2 次；
- 不做黑话、变形字、短链跳转；命中即拒绝，不改写成规避版本。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

SHORT_LINK_RE = re.compile(
    r"(?:t\.cn|url\.cn|dwz\.cn|bit\.ly|tinyurl\.com|goo\.gl|suo\.im|is\.gd|v\.gd|ow\.ly)",
    re.I,
)
URL_RE = re.compile(r"https?://|www\.", re.I)
# 变形/黑话的检测目标是「拒绝」，不是「改写成能过的版本」。
EVASION_RE = re.compile(
    r"(?:进\s+群|加\s+群|群\s*号|扣\s*扣|Q\s*Q|v\s*x|V\s*X|微\s*信|私\s*聊|加\s+我)",
)
HARD_RULES = (
    ("short_link", SHORT_LINK_RE, "不允许短链"),
    ("url", URL_RE, "群内不允许发链接"),
    ("evasion", EVASION_RE, "不允许变形字/黑话拉人"),
)

DEFAULT_CONFIG = {
    "enabled": True,
    "profile_name": "梦神 · memory-eternal",
    "profile_note": "进群看，点我资料。memory-eternal / MengBot，作者梦神。",
    "group_line": "想了解就进群看，点我资料就行。",
    "topic_keywords": ["记忆", "知识库", "机器人", "群管", "MengBot", "memory"],
}


class RecruitService:
    def __init__(self, data_dir: Path | str) -> None:
        self._path = Path(data_dir) / "recruit.json"

    def config(self) -> dict:
        value = dict(DEFAULT_CONFIG)
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                value.update({k: raw[k] for k in DEFAULT_CONFIG if k in raw})
        except (OSError, ValueError):
            pass
        value["enabled"] = bool(value.get("enabled", True))
        value["profile_note"] = str(value.get("profile_note") or "")[:120]
        value["profile_name"] = str(value.get("profile_name") or "")[:40]
        value["group_line"] = str(value.get("group_line") or "")[:80]
        value["topic_keywords"] = [
            str(x).strip() for x in (value.get("topic_keywords") or []) if str(x).strip()
        ][:20]
        return value

    def save(self, patch: dict) -> dict:
        current = self.config()
        for key in DEFAULT_CONFIG:
            if key in patch:
                current[key] = patch[key]
        current["profile_note"] = str(current.get("profile_note") or "")[:120]
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
        return self.config()

    def profile_fields(self) -> dict:
        """OneBot set_qq_profile 的个人资料字段（只由后台显式触发）。"""
        cfg = self.config()
        if not cfg["enabled"]:
            return {}
        return {
            "nickname": cfg["profile_name"],
            "personal_note": cfg["profile_note"],
        }

    def audit_text(self, text: str) -> list[str]:
        value = str(text or "")
        return [name for name, regex, _ in HARD_RULES if regex.search(value)]

    def topic_related(self, text: str) -> bool:
        cfg = self.config()
        value = str(text or "")
        return any(key.lower() in value.lower() for key in cfg["topic_keywords"])

    def line_for(self, *, text: str, at_me: bool, group_policy: dict | None) -> str:
        """只在显式开启招募的授权群、被 @ 或话题相关时给一句；不做链接。"""
        cfg = self.config()
        if not cfg["enabled"] or not group_policy or not group_policy.get("recruit_enabled"):
            return ""
        if not (at_me or self.topic_related(text)):
            return ""
        line = cfg["group_line"]
        if not line or self.audit_text(line):
            return ""
        return line
