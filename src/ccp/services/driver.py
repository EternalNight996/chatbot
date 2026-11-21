"""内置驱动（SnowLuma）安装 / 卸载 / 启停。

设计目标：用户不需要选路径、不需要懂技术。
- 安装包内自带驱动载荷（resources/driver/snowluma）
- 「一键安装」把载荷复制到 %APPDATA%\\Chatbot\\driver\\snowluma
- 「卸载」删掉这份副本（不动安装包）
"""
from __future__ import annotations

import json
import logging
import shutil
import zipfile
from pathlib import Path

logger = logging.getLogger(__name__)


def _repo_root() -> Path:
    from ..config import repo_root

    return repo_root()


class DriverManager:
    def __init__(self, settings, supervisor=None) -> None:
        self._settings = settings
        self._supervisor = supervisor
        self._root = self._resolve_root(settings)

    # ------------------------------------------------------------- locations
    @staticmethod
    def _resolve_root(settings) -> Path:
        if settings.gateway_cwd:
            return Path(settings.gateway_cwd)
        return Path(settings.data_dir) / "driver" / "snowluma"

    @property
    def root(self) -> Path:
        return self._root

    def bundled_source(self) -> Path:
        candidates = []
        env = getattr(self._settings, "driver_source", "") or ""
        if env:
            candidates.append(Path(env))
        candidates.append(_repo_root() / "resources" / "driver" / "snowluma")
        try:
            import sys as _sys

            exe_dir = Path(_sys.executable).parent
            candidates.append(exe_dir.parent / "driver" / "snowluma")
            candidates.append(exe_dir / "driver" / "snowluma")
        except Exception:
            pass
        candidates.append(_repo_root() / "desktop" / "src-tauri" / "resources" / "driver" / "snowluma")
        candidates.append(_repo_root() / ".tools" / "snowluma")
        for c in candidates:
            if (c / "index.mjs").exists():
                return c
        return candidates[0]

    def _version(self) -> str:
        for name in ("package.json", "version.json"):
            f = self._root / name
            if f.exists():
                try:
                    data = json.loads(f.read_text(encoding="utf-8"))
                    return str(data.get("version") or data.get("tag") or "")
                except (OSError, ValueError):
                    continue
        return ""

    def _size_mb(self) -> float:
        total = 0
        try:
            for p in self._root.rglob("*"):
                if p.is_file():
                    total += p.stat().st_size
        except OSError:
            pass
        return round(total / 1024 / 1024, 1)

    # ------------------------------------------------------------------ api
    def status(self) -> dict:
        installed = (self._root / "index.mjs").exists()
        bundle = self.bundled_source()
        gw = self._supervisor.status() if self._supervisor is not None else None
        return {
            "installed": installed,
            "path": str(self._root),
            "version": self._version(),
            "size_mb": self._size_mb() if installed else 0,
            "node": (self._root / "node.exe").exists(),
            "gateway": gw,
            "auto_start": bool(getattr(self._settings, "driver_auto_start", False)),
            "bundled": (bundle / "index.mjs").exists(),
            "bundle_source": str(bundle),
            "http_port": self._settings.gateway_http_port,
            "ws_port": self._settings.gateway_ws_port,
        }

    def _attach_supervisor(self, root: Path) -> None:
        if self._supervisor is not None:
            try:
                self._supervisor._cwd = str(root)
            except Exception:
                pass

    def install(self, source: str = "") -> dict:
        src = Path(source) if source else self.bundled_source()
        if not (src / "index.mjs").exists():
            raise ValueError("bundle_missing")
        if src.resolve() == self._root.resolve():
            return self.status()
        if self._root.exists():
            shutil.rmtree(self._root, ignore_errors=True)
        self._root.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, self._root)
        # 默认开启自动注入 + 固定 WebUI 端口，便于 ccp 看护
        for stale in (self._root / "config").glob("onebot_*.json"):
            try:
                stale.unlink()
            except OSError:
                pass
        runtime = self._root / "config" / "runtime.json"
        try:
            data = json.loads(runtime.read_text(encoding="utf-8")) if runtime.exists() else {}
        except (OSError, ValueError):
            data = {}
        data["hookAutoLoad"] = False
        data["webuiPort"] = 5099
        runtime.parent.mkdir(parents=True, exist_ok=True)
        runtime.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        self._settings.save_driver_overrides({"install_path": str(self._root)})
        self._attach_supervisor(self._root)
        logger.info("driver: installed to %s", self._root)
        return self.status()

    def uninstall(self) -> dict:
        if self._supervisor is not None:
            try:
                import asyncio

                asyncio.get_event_loop().create_task(self._supervisor.stop())
            except Exception:
                pass
        if self._root.exists():
            shutil.rmtree(self._root, ignore_errors=True)
        return self.status()