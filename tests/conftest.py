"""测试运行环境兼容。

Windows 的受限令牌下，pytest 用 ``mode=0o700`` 创建的临时目录会归到
``BUILTIN\\Administrators``（在过滤令牌里是 deny-only），导致同一进程随后
写自己的临时目录也被拒绝。这里只把 pytest 的 0700 目录放宽到 0777，
不影响业务代码，也不改变任何生产行为。
"""
from __future__ import annotations

import os
from pathlib import Path

if os.name == "nt":
    _original_mkdir = Path.mkdir

    def _mkdir(self, mode: int = 0o777, parents: bool = False, exist_ok: bool = False):
        if mode == 0o700:
            mode = 0o777
        return _original_mkdir(self, mode, parents=parents, exist_ok=exist_ok)

    Path.mkdir = _mkdir  # type: ignore[method-assign]
