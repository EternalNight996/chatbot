"""把官方音色列表的文本/表格导入 data/voice_tones.local.json。

背景：火山官方音色列表页是前端渲染，程序抓不到整表；人工复制整页文本后，
用这个脚本正则应到的音色 id、推断世代与分类，写进运行期覆盖文件，
面板下次拉取 /tts/tones 就多出这些音色（同 id 覆盖、新 id 追加）。

用法：
    python scripts/import_voice_tones.py dump.txt
    python scripts/import_voice_tones.py dump.txt --data-dir data --dry-run
    python scripts/import_voice_tones.py dump.txt --label-format "name" --available 0.xx

支持的输入形态：
    1) 每行 "音色名称<TAB>voice_type"
    2) 每行 "voice_type<TAB>音色名称"
    3) 纯文本里只要出现 *_bigtts id 就能收，标签缺省用 id
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

VOICE_ID_RE = re.compile(r"\b([a-zA-Z0-9_]+_(?:v3_uranus|uranus|moon|mars)_bigtts)\b")
TAIL_ID_RE = re.compile(r"^(.*?)[\t|,，\s]+([a-zA-Z0-9_]+_(?:v3_uranus|uranus|moon|mars)_bigtts)\s*$")
HEAD_ID_RE = re.compile(r"^([a-zA-Z0-9_]+_(?:v3_uranus|uranus|moon|mars)_bigtts)[\t|,，\s]+(.+)$")


def tone_version(tone_id: str) -> str:
    value = tone_id.lower()
    if "_v3_" in value:
        return "3.0"
    if "uranus" in value:
        return "2.0"
    return "1.0"


CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _label_before(line: str, index: int) -> str:
    """id 出现在行中间时，往前找最近的带中文的词当标签。"""
    head = line[:index].strip()
    if not head:
        return ""
    for token in reversed(head.split()):
        token = token.strip("|,，\t ")
        if token and not VOICE_ID_RE.fullmatch(token) and CJK_RE.search(token):
            return token[:20]
    return ""


def guess_category(tone_id: str) -> str:
    value = tone_id.lower()
    if "_male_" in value or value.startswith(("zh_male", "multi_male", "en_male", "ja_male")):
        return "男声"
    if "_female_" in value or value.startswith(("zh_female", "multi_female", "en_female", "ja_female")):
        return "女声"
    return "其他"


def parse_dump(text: str) -> list[dict]:
    """从整页文本里抽出音色条目，保持出现顺序、按 id 去重。"""
    rows: dict[str, dict] = {}
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        hit = TAIL_ID_RE.match(line) or HEAD_ID_RE.match(line)
        if hit:
            left, right = hit.group(1).strip(), hit.group(2).strip()
            tone_id, label = (right, left) if VOICE_ID_RE.fullmatch(right) else (left, right)
            if not VOICE_ID_RE.fullmatch(tone_id):
                continue
            rows.setdefault(tone_id, {"id": tone_id, "label": label or tone_id})
            if label and rows[tone_id]["label"] == tone_id:
                rows[tone_id]["label"] = label
            continue
        for match in VOICE_ID_RE.finditer(line):
            tone_id = match.group(1)
            rows.setdefault(tone_id, {"id": tone_id, "label": _label_before(line, match.start()) or tone_id})
    out = []
    for tone_id, row in rows.items():
        out.append({
            "id": tone_id,
            "label": str(row.get("label") or tone_id),
            "category": guess_category(tone_id),
            "version": tone_version(tone_id),
            "recommended": False,
            "available": True,
        })
    return out


def merge(existing: list[dict], incoming: list[dict]) -> list[dict]:
    merged = {str(row.get("id")): row for row in existing if isinstance(row, dict) and row.get("id")}
    merged.update({row["id"]: row for row in incoming})
    return [merged[key] for key in sorted(merged)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="导入官方音色列表到 voice_tones.local.json")
    parser.add_argument("dump", help="官方音色列表的文本/表格转储文件")
    parser.add_argument("--data-dir", default="data", help="运行期数据目录，默认 data")
    parser.add_argument("--dry-run", action="store_true", help="只打印结果，不写文件")
    args = parser.parse_args(argv)

    text = Path(args.dump).read_text(encoding="utf-8", errors="ignore")
    incoming = parse_dump(text)
    if not incoming:
        print("没有识别到音色 id，检查转储文件是否包含 *_bigtts")
        return 2

    target = Path(args.data_dir) / "voice_tones.local.json"
    existing: list[dict] = []
    if target.exists():
        try:
            loaded = json.loads(target.read_text(encoding="utf-8"))
            existing = loaded if isinstance(loaded, list) else []
        except ValueError:
            existing = []
    rows = merge(existing, incoming)

    by_version: dict[str, int] = {}
    for row in rows:
        by_version[row.get("version", "?")] = by_version.get(row.get("version", "?"), 0) + 1
    print(f"解析到 {len(incoming)} 条，合并后 {len(rows)} 条；版本分布 {by_version}")
    if args.dry_run:
        print(json.dumps(rows[:5], ensure_ascii=False, indent=1))
        return 0
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"已写入 {target}；面板重新拉取音色即可看到。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
