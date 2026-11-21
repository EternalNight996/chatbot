"""抓取本机 QQ 窗口（登录二维码就在窗口里），给"扫码接入"用。"""
from __future__ import annotations

import ctypes
import io
from ctypes import wintypes

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32


class _RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG), ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


def _process_path(pid: int) -> str:
    kernel32 = ctypes.windll.kernel32
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(1024)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value or ""
        return ""
    finally:
        kernel32.CloseHandle(handle)


def _candidate_windows() -> list[tuple[int, str, tuple[int, int, int, int], bool]]:
    found: list[tuple[int, str, tuple[int, int, int, int], bool]] = []
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _cb(hwnd, _lparam):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        path = _process_path(int(pid.value))
        if not path.lower().endswith("\\qq.exe"):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value or ""
        rect = _RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        w, h = rect.right - rect.left, rect.bottom - rect.top
        if w < 200 or h < 200:
            return True
        found.append((int(hwnd), title, (rect.left, rect.top, rect.right, rect.bottom), bool(user32.IsWindowVisible(hwnd))))
        return True

    user32.EnumWindows(enum_proc(_cb), 0)
    found.sort(key=lambda x: (x[2][2] - x[2][0]) * (x[2][3] - x[2][1]), reverse=True)
    return found


def _print_window(hwnd: int, width: int, height: int):
    from PIL import Image

    hdc = user32.GetWindowDC(hwnd)
    mem_dc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, width, height)
    gdi32.SelectObject(mem_dc, bmp)
    ok = user32.PrintWindow(hwnd, mem_dc, 2)  # PW_RENDERFULLCONTENT
    if not ok:
        user32.PrintWindow(hwnd, mem_dc, 0)
    bmi = _BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = width
    bmi.bmiHeader.biHeight = -height
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = 0
    buf = ctypes.create_string_buffer(width * height * 4)
    gdi32.GetDIBits(mem_dc, bmp, 0, height, buf, ctypes.byref(bmi), 0)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem_dc)
    user32.ReleaseDC(hwnd, hdc)
    return Image.frombuffer("RGB", (width, height), buf, "raw", "BGRX", 0, 1)


def capture_qq_window() -> tuple[bytes, tuple[int, int]] | None:
    """返回 (png bytes, (w, h))；没有 QQ 窗口时返回 None。"""
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass
    windows = _candidate_windows()
    if not windows:
        return None
    hwnd, _title, (left, top, right, bottom), visible = windows[0]
    width, height = right - left, bottom - top
    img = None
    try:
        from PIL import Image, ImageGrab
        import time as _time

        if not visible:
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
            _time.sleep(0.45)
        rect = _RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        left, top, right, bottom = rect.left, rect.top, rect.right, rect.bottom
        img = ImageGrab.grab(bbox=(left, top, right, bottom))
        gray = img.convert("L")
        if gray.getextrema()[1] < 8:  # 全黑说明截取失败
            img = None
    except Exception:
        img = None
    if img is None:
        try:
            img = _print_window(hwnd, width, height)
        except Exception:
            return None
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue(), img.size

QQ_PATHS = [
    r"C:\Program Files\Tencent\QQNT\QQ.exe",
    r"C:\Program Files (x86)\Tencent\QQNT\QQ.exe",
]


def _launch_qq() -> None:
    import os
    import subprocess

    for path in QQ_PATHS:
        if os.path.exists(path):
            subprocess.Popen([path], cwd=os.path.dirname(path))
            return


def focus_qq_window(wait_seconds: float = 12.0) -> bool:
    """把 QQ 窗口调到前台；没运行就拉起，最多等 wait_seconds。"""
    import time as _time

    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass
    windows = _candidate_windows()
    if not windows:
        _launch_qq()
        deadline = _time.time() + wait_seconds
        while _time.time() < deadline:
            _time.sleep(0.6)
            windows = _candidate_windows()
            if windows:
                break
    if not windows:
        return False
    shown = False
    for hwnd, _title, _rect, _visible in windows[:4]:
        try:
            user32.ShowWindow(hwnd, 5)   # SW_SHOW
            user32.ShowWindow(hwnd, 9)   # SW_RESTORE
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            _time.sleep(0.25)
            if user32.IsWindowVisible(hwnd):
                shown = True
        except Exception:
            continue
    return shown


def capture_qq_window() -> tuple[bytes, tuple[int, int]] | None:
    """返回 (png bytes, (w, h))；没有 QQ 窗口时返回 None。"""
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass
    windows = _candidate_windows()
    if not windows:
        return None
    hwnd, _title, (left, top, right, bottom), visible = windows[0]
    width, height = right - left, bottom - top
    img = None
    try:
        from PIL import Image, ImageGrab
        import time as _time

        if not visible:
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
            _time.sleep(0.45)
        rect = _RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        left, top, right, bottom = rect.left, rect.top, rect.right, rect.bottom
        img = ImageGrab.grab(bbox=(left, top, right, bottom))
        gray = img.convert("L")
        if gray.getextrema()[1] < 8:  # 全黑说明截取失败
            img = None
    except Exception:
        img = None
    if img is None:
        try:
            img = _print_window(hwnd, width, height)
        except Exception:
            return None
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue(), img.size

QQ_PATHS = [
    r"C:\Program Files\Tencent\QQNT\QQ.exe",
    r"C:\Program Files (x86)\Tencent\QQNT\QQ.exe",
]


def _launch_qq() -> None:
    import os
    import subprocess

    for path in QQ_PATHS:
        if os.path.exists(path):
            subprocess.Popen([path], cwd=os.path.dirname(path))
            return


def focus_qq_window(wait_seconds: float = 12.0) -> bool:
    """把 QQ 窗口调到前台；没运行就拉起，最多等 wait_seconds。"""
    import time as _time

    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass
    windows = _candidate_windows()
    if not windows:
        _launch_qq()
        deadline = _time.time() + wait_seconds
        while _time.time() < deadline:
            _time.sleep(0.6)
            windows = _candidate_windows()
            if windows:
                break
    if not windows:
        return False
    hwnd = windows[0][0]
    try:
        user32.ShowWindow(hwnd, 9)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        return bool(user32.GetForegroundWindow() == hwnd)
    except Exception:
        return False