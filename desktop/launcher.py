"""桌面端 sidecar 入口：PyInstaller 打包后等价于 python -m ccp。"""
import ctypes
import os
import sys

from ccp.__main__ import main


def _hide_console() -> None:
    """打包后的控制台程序默认会带一个黑窗；启动后立即隐藏。

    开发态（python desktop/launcher.py）保留控制台，方便看日志。
    """
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return
    try:
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 0)
    except Exception:
        pass


if __name__ == "__main__":
    _hide_console()
    main()
