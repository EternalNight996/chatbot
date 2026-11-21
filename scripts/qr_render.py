"""把 Lagrange 控制台里的二维码渲染成 PNG（可直接用手机扫）。

Lagrange 的渲染规则（Lagrange.OneBot/Utility/QrCodeHelper.cs，compatibilityMode）：
    字符 = 每行 2 个模块
    "." -> 上黑下白
    "^" -> 上白下黑
    " " -> 上下全黑
    "@" -> 上下全白
每行左右还有 1 模块的静区，块高 = (size + 2) / 2。

用法：
    python scripts/qr_render.py data/lagrange.log data/qr.png
    python scripts/qr_render.py --docker lgr data/qr.png
"""
from __future__ import annotations

import re
import subprocess
import sys

import numpy as np
from PIL import Image

PATTERN = re.compile(r"^[@^.\s]{12,}$")


def read_log(path: str | None, container: str | None) -> str:
    if container:
        out = subprocess.run(["docker", "logs", container], capture_output=True)
        return (out.stdout + out.stderr).decode("utf-8", "replace")
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def blocks(text: str) -> list[list[str]]:
    found, current = [], []
    for line in text.splitlines():
        line = line.rstrip()
        if PATTERN.match(line) and len(line) >= 12:
            current.append(line)
        elif current:
            found.append(current)
            current = []
    if current:
        found.append(current)
    return found


def render(block: list[str]) -> np.ndarray:
    width = max(len(l) for l in block)
    rows = []
    for line in block:
        padded = line.ljust(width)
        top = np.array([0 if c in ". " else 255 for c in padded], dtype=np.uint8)
        bottom = np.array([0 if c in "^ " else 255 for c in padded], dtype=np.uint8)
        rows.append(np.stack([top, bottom]))
    img = np.concatenate(rows, axis=0)
    return np.kron(img, np.ones((10, 10), dtype=np.uint8))


def decode(png: np.ndarray) -> str:
    try:
        import cv2
    except Exception:
        return ""
    padded = np.full((png.shape[0] + 80, png.shape[1] + 80), 255, dtype=np.uint8)
    padded[40:-40, 40:-40] = png
    data, _, _ = cv2.QRCodeDetector().detectAndDecode(padded)
    return data or ""


def main() -> None:
    args = sys.argv[1:]
    container = None
    if args and args[0] == "--docker":
        container, args = args[1], args[2:]
    if not args:
        raise SystemExit(__doc__)
    out = args[-1]
    source = args[0] if len(args) > 1 else None
    text = read_log(source, container)
    found = blocks(text)
    if not found:
        raise SystemExit("日志里没有二维码块")

    candidates = []
    for i, block in enumerate(found):
        png = render(block)
        value = decode(png)
        candidates.append((i, block, png, value))
        print(f"块 {i}: {png.shape[1]}x{png.shape[0]} -> {value[:70] if value else '无法解码'}")

    good = [c for c in candidates if c[3]]
    chosen = good[-1] if good else candidates[-1]
    _, _, png, value = chosen
    Image.fromarray(png, mode="L").save(out)
    print(f"保存 {out}（来自块 {chosen[0]}），内容：{value or '未解码'}")


if __name__ == "__main__":
    main()
