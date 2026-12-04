"""告警出口。

事件源只负责调用 :meth:`Notifier.alert` / :meth:`Notifier.recover`，本模块统一
处理「落盘 → 桌面通知 → 仅 P0 的 QQ 私聊」：

* 始终追加 ``<data_dir>/logs/alerts.jsonl``，一行一个 JSON；
* 桌面通知在 Windows 上用系统 Toast，失败不影响落盘；
* QQ 私聊默认关闭，只有 ``CCP_ALERT_QQ=true`` 且告警级别命中白名单才发送；
* 同一 key 在抑制窗口内只发一次，恢复时补一条 ``recovered``；窗口默认取全局
  ``suppress_seconds``，事件可用 ``repeat_seconds`` 单独放宽（如登录态默认 1 小时）。

阈值与级别外置在 ``config/alert_rules.json``，缺失时使用内置默认值。
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import sys
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

logger = logging.getLogger(__name__)

QQ_SENDER = Callable[[str], Awaitable[bool]]
DESKTOP_SENDER = Callable[[str, str], Any]

DEFAULT_RULES: dict[str, Any] = {
    "version": 1,
    "suppress_seconds": 600,
    "alerts_file": "logs/alerts.jsonl",
    "desktop": {"enabled": True, "app_id": "Chatbot"},
    "qq": {"enabled": False, "uin": "", "severities": ["P0"]},
    "events": {
        "health_loop_failed": {"severity": "P1", "title": "健康采样循环失败"},
        "watchdog_restart": {"severity": "P0", "title": "内置驱动被看门狗重启"},
        "inbound_timeout": {"severity": "P0", "title": "OneBot 入站处理超时"},
        # 真实掉线时 10 分钟内不重复刷屏，1 小时提醒一次即可。
        "login_invalid": {
            "severity": "P0",
            "title": "QQ 登录态失效",
            "repeat_seconds": 3600,
        },
        "send_failure_rate": {"severity": "P0", "title": "消息发送失败率超阈值"},
        "silent_bot": {"severity": "P1", "title": "机器人静默：有 @ 无回复"},
    },
    "thresholds": {
        "inbound_timeout_seconds": 10.0,
        "login_failures_before_alert": 3,
        "send_failure_rate": {"window_seconds": 300, "min_samples": 5, "ratio": 0.2},
        "silent_bot": {
            "enabled": True,
            "window_seconds": 1800,
            "min_inbound_at": 1,
            "check_interval_seconds": 60,
        },
    },
}


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off", ""}


def _deep_merge(base: dict, patch: dict) -> dict:
    out = dict(base)
    for key, value in (patch or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def default_rules_path() -> Path:
    raw = os.environ.get("CCP_ALERT_RULES", "").strip()
    if raw:
        return Path(raw)
    try:
        from ..config import repo_root

        return repo_root() / "config" / "alert_rules.json"
    except Exception:  # pragma: no cover - 极端打包场景
        return Path(__file__).resolve().parents[3] / "config" / "alert_rules.json"


def load_rules(path: Path | None = None) -> dict[str, Any]:
    rules_path = path or default_rules_path()
    try:
        loaded = json.loads(rules_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return dict(DEFAULT_RULES)
    return _deep_merge(DEFAULT_RULES, loaded if isinstance(loaded, dict) else {})


class Notifier:
    def __init__(
        self,
        *,
        data_dir: Path,
        rules: dict | None = None,
        rules_path: Path | None = None,
        qq_sender: QQ_SENDER | None = None,
        desktop_sender: DESKTOP_SENDER | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.data_dir = Path(data_dir)
        self._rules = _deep_merge(DEFAULT_RULES, rules) if rules is not None else load_rules(rules_path)
        alerts_file = str(self._rules.get("alerts_file") or "logs/alerts.jsonl")
        self.alerts_path = Path(alerts_file)
        if not self.alerts_path.is_absolute():
            self.alerts_path = self.data_dir / self.alerts_path
        self._suppress_seconds = max(0.0, float(self._rules.get("suppress_seconds") or 600))
        self._qq_sender = qq_sender
        self._desktop_sender = desktop_sender
        self._clock = clock or time.monotonic
        self._last_sent: dict[str, float] = {}
        self._active: dict[str, dict] = {}
        self._samples: deque[tuple[float, bool]] = deque()
        self._login_failures = 0
        self._in_alert = False
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------ delivery
    @property
    def qq_uin(self) -> str:
        qq = self._rules.get("qq") or {}
        return str(
            os.environ.get("CCP_ALERT_QQ_UIN")
            or qq.get("uin")
            or ""
        ).strip()

    def set_qq_sender(self, sender: QQ_SENDER | None) -> None:
        self._qq_sender = sender

    def _event_cfg(self, event: str) -> dict:
        return dict((self._rules.get("events") or {}).get(event) or {})

    def threshold(self, name: str, default: Any = None) -> Any:
        """读取 ``config/alert_rules.json`` 里的阈值（供各告警源复用）。"""
        return (self._rules.get("thresholds") or {}).get(name, default)

    def _repeat_seconds(self, cfg: dict | None) -> float:
        """事件级 ``repeat_seconds`` 优先，缺省回落到全局 ``suppress_seconds``。"""
        raw = (cfg or {}).get("repeat_seconds")
        try:
            value = float(raw) if raw is not None else self._suppress_seconds
        except (TypeError, ValueError):
            value = self._suppress_seconds
        return max(0.0, value)

    def _qq_enabled(self) -> bool:
        qq = self._rules.get("qq") or {}
        return _env_bool("CCP_ALERT_QQ", bool(qq.get("enabled", False)))

    def _desktop_enabled(self) -> bool:
        desktop = self._rules.get("desktop") or {}
        return _env_bool("CCP_ALERT_DESKTOP", bool(desktop.get("enabled", True)))

    async def alert(
        self,
        event: str,
        message: str,
        *,
        severity: str | None = None,
        detail: dict | None = None,
        key: str | None = None,
        now: float | None = None,
    ) -> bool:
        """发一条告警；被抑制时返回 ``False``。本方法不会向调用方抛异常。

        ``key`` 可覆盖事件默认 key，用于「同一事件按 bot 分别抑制/恢复」。
        """
        try:
            cfg = self._event_cfg(event)
            sev = str(severity or cfg.get("severity") or "P1")
            key = str(key or cfg.get("key") or event)
            stamp = self._clock() if now is None else float(now)
            title = str(cfg.get("title") or event)
            window = self._repeat_seconds(cfg)
            async with self._lock:
                last = self._last_sent.get(key)
                if last is not None and stamp - last < window:
                    logger.debug("alert suppressed: %s (%ss)", key, stamp - last)
                    return False
                self._last_sent[key] = stamp
                self._active[key] = {"severity": sev, "title": title}
                record = self._record(
                    kind="alert",
                    key=key,
                    event=event,
                    severity=sev,
                    title=title,
                    message=message,
                    detail=detail,
                )
                await self._write(record)
            await self._deliver(record)
            return True
        except Exception:  # 告警链路自身故障不能影响业务
            logger.exception("notifier alert failed: %s", event)
            return False

    async def recover(
        self,
        event: str,
        message: str | None = None,
        *,
        key: str | None = None,
        now: float | None = None,
    ) -> bool:
        """恢复一条仍然 active 的告警；没有 active 时静默返回 ``False``。"""
        try:
            cfg = self._event_cfg(event)
            key = str(key or cfg.get("key") or event)
            async with self._lock:
                active = self._active.pop(key, None)
                if active is None:
                    return False
                record = self._record(
                    kind="recovered",
                    key=key,
                    event=event,
                    severity=active.get("severity", "P1"),
                    title=active.get("title", event),
                    message=message or "已恢复",
                    detail=None,
                )
                await self._write(record)
            await self._deliver(record)
            return True
        except Exception:  # pragma: no cover - defensive
            logger.exception("notifier recover failed: %s", event)
            return False

    # ------------------------------------------------------------- sources
    async def observe_inbound(self, elapsed_seconds: float) -> None:
        """入站事件处理耗时超过阈值时告警；恢复正常时补 recovered。"""
        limit = float((self._rules.get("thresholds") or {}).get("inbound_timeout_seconds") or 10.0)
        if elapsed_seconds > limit:
            await self.alert(
                "inbound_timeout",
                "OneBot 入站处理 %.1fs，超过 %.1fs 阈值" % (elapsed_seconds, limit),
                detail={"elapsed_seconds": round(elapsed_seconds, 3), "threshold": limit},
            )
        else:
            await self.recover("inbound_timeout", "入站处理耗时已恢复正常")

    async def observe_login(self, ok: bool, detail: dict | None = None) -> None:
        """连续登录同步失败达到阈值才告警，成功一次即恢复。"""
        if ok:
            self._login_failures = 0
            await self.recover("login_invalid", "QQ 登录态已恢复")
            return
        self._login_failures += 1
        limit = int((self._rules.get("thresholds") or {}).get("login_failures_before_alert") or 3)
        if self._login_failures >= limit:
            await self.alert(
                "login_invalid",
                "OneBot 登录态同步连续失败 %d 次" % self._login_failures,
                detail={"consecutive_failures": self._login_failures, **(detail or {})},
            )

    async def reset_login(
        self,
        message: str = "QQ 未绑定，忽略登录态告警",
        *,
        now: float | None = None,
    ) -> bool:
        """清零登录连续失败计数；仅当 ``login_invalid`` 仍 active 时补一条 recovered。

        用于「账号从未绑定/已被解绑」的场景：这类失败不是掉线，不该产生新告警，
        但要把历史遗留的 active 告警收口，避免一直悬着。
        """
        self._login_failures = 0
        key = str(self._event_cfg("login_invalid").get("key") or "login_invalid")
        if key not in self._active:
            return False
        return await self.recover("login_invalid", message, key=key, now=now)

    async def record_send(self, ok: bool, *, now: float | None = None) -> None:
        """记录一次实际发送结果，滑动窗口失败率超阈值时告警。"""
        if self._in_alert:
            return
        try:
            cfg = dict((self._rules.get("thresholds") or {}).get("send_failure_rate") or {})
            window = float(cfg.get("window_seconds") or 300)
            min_samples = max(1, int(cfg.get("min_samples") or 5))
            ratio_limit = float(cfg.get("ratio") or 0.2)
            stamp = self._clock() if now is None else float(now)
            self._samples.append((stamp, bool(ok)))
            while self._samples and stamp - self._samples[0][0] > window:
                self._samples.popleft()
            total = len(self._samples)
            if total < min_samples:
                return
            failures = sum(1 for _, good in self._samples if not good)
            ratio = failures / total
            if ratio > ratio_limit:
                await self.alert(
                    "send_failure_rate",
                    "近 %ds 发送失败 %d/%d（%.0f%%），超过 %.0f%% 阈值"
                    % (window, failures, total, ratio * 100, ratio_limit * 100),
                    detail={
                        "window_seconds": window,
                        "samples": total,
                        "failures": failures,
                        "ratio": round(ratio, 4),
                        "threshold": ratio_limit,
                    },
                    now=stamp,
                )
            else:
                await self.recover("send_failure_rate", "发送失败率已回落")
        except Exception:  # pragma: no cover - defensive
            logger.exception("notifier record_send failed")

    # ------------------------------------------------------------ internal
    def _record(
        self,
        *,
        kind: str,
        key: str,
        event: str,
        severity: str,
        title: str,
        message: str,
        detail: dict | None,
    ) -> dict:
        return {
            "ts": int(time.time() * 1000),
            "time": datetime.now().astimezone().isoformat(timespec="seconds"),
            "kind": kind,
            "key": key,
            "event": event,
            "severity": severity,
            "title": title,
            "message": str(message or ""),
            "detail": detail or {},
        }

    async def _write(self, record: dict) -> None:
        await asyncio.to_thread(self._append, record)

    def _append(self, record: dict) -> None:
        self.alerts_path.parent.mkdir(parents=True, exist_ok=True)
        with self.alerts_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")

    async def _deliver(self, record: dict) -> None:
        title = "[%s] %s" % (record.get("severity"), record.get("title"))
        message = str(record.get("message") or "")
        if self._desktop_enabled():
            try:
                if self._desktop_sender is not None:
                    self._desktop_sender(title, message)
                elif sys.platform == "win32":
                    await asyncio.to_thread(self._windows_toast, title, message)
            except Exception:
                logger.debug("desktop alert failed", exc_info=True)

        qq = self._rules.get("qq") or {}
        severities = {str(s).upper() for s in (qq.get("severities") or ["P0"])}
        if (
            self._qq_sender is not None
            and self._qq_enabled()
            and str(record.get("severity") or "").upper() in severities
        ):
            text = "%s %s" % (title, message)
            self._in_alert = True
            try:
                ok = await self._qq_sender(text)
                if not ok:
                    logger.warning("qq alert not delivered: %s", record.get("key"))
            except Exception:
                logger.warning("qq alert failed: %s", record.get("key"), exc_info=True)
            finally:
                self._in_alert = False

    def _windows_toast(self, title: str, body: str) -> bool:
        """Windows 10/11 系统 Toast；没有通知权限时静默失败。"""
        script = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null
$template = [Windows.UI.Notifications.ToastTemplateType]::ToastText02
$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent($template)
$texts = $xml.GetElementsByTagName('text')
$texts.Item(0).AppendChild($xml.CreateTextNode($env:CCP_TOAST_TITLE)) > $null
$texts.Item(1).AppendChild($xml.CreateTextNode($env:CCP_TOAST_BODY)) > $null
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:CCP_TOAST_APPID).Show($toast)
"""
        env = os.environ.copy()
        env["CCP_TOAST_TITLE"] = str(title)[:120]
        env["CCP_TOAST_BODY"] = str(body)[:300]
        env["CCP_TOAST_APPID"] = str((self._rules.get("desktop") or {}).get("app_id") or "Chatbot")
        subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                script,
            ],
            env=env,
            timeout=8,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return True
