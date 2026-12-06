"""音色目录：内置 2.0 / 3.0 目录 + 运行期覆盖文件。

来源：火山官方音色列表（2.0 全量 93 条）+ Seed TTS 3.0 枚举（首批 11 条）。
运维想补全官方全量时，把导出的 JSON 数组放到 data/voice_tones.local.json，
同 id 覆盖、新 id 追加，不需要改代码。
"""
from __future__ import annotations

import json
from pathlib import Path

_BUILTIN_DIR = Path(__file__).resolve().parent / "data"
_BUILTIN_FILES = ("voice_tones.json", "voice_tones_3_0.json")
def tone_version(tone_id: str) -> str:
    """音色 id 里的世代标记：_v3_ → 3.0，uranus → 2.0，其余按 1.0。"""
    value = str(tone_id or "").lower()
    if "_v3_" in value:
        return "3.0"
    if "uranus" in value:
        return "2.0"
    return "1.0"


def _normalize(row: dict) -> dict:
    tone_id = str(row.get("id") or "").strip()
    return {
        "id": tone_id,
        "label": str(row.get("label") or tone_id),
        "category": str(row.get("category") or "其他"),
        "version": str(row.get("version") or tone_version(tone_id)),
        "recommended": bool(row.get("recommended")),
        # 可用性跟着数据走：官方下线或账号没权限的音色在覆盖文件里写 available=false。
        "available": bool(row.get("available", True)),
        "scenario": str(row.get("scenario") or ""),
        "lang": str(row.get("lang") or ""),
    }


def _read(path: Path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [_normalize(row) for row in data if isinstance(row, dict) and str(row.get("id") or "").strip()]


def load_tones(data_dir: str | Path | None = None) -> list[dict]:
    """内置目录 → 运行期覆盖（同 id 覆盖、新 id 追加），按版本倒序、推荐优先。"""
    merged: dict[str, dict] = {}
    for name in _BUILTIN_FILES:
        for row in _read(_BUILTIN_DIR / name):
            merged.setdefault(row["id"], row)
    if data_dir:
        for row in _read(Path(data_dir) / "voice_tones.local.json"):
            merged[row["id"]] = row
    rows = list(merged.values())
    rows.sort(key=lambda r: (r["version"], r["recommended"], r["label"]), reverse=True)
    return rows
