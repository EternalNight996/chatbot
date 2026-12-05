from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path


def repo_root() -> Path:
    """仓库根目录；PyInstaller 打包后指向解包目录。"""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[2]


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off", ""}


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return int(float(str(raw).strip()))
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return float(str(raw).strip())
    except (TypeError, ValueError):
        return default


def _env_ids(name: str, default: tuple[str, ...]) -> list[str]:
    raw = os.environ.get(name)
    if raw is None:
        return list(default)
    return [item for item in raw.replace(";", ",").split(",") if item.strip()]


@dataclass(slots=True)
class Settings:
    data_dir: Path
    db_path: Path
    schema_dir: Path
    web_dir: Path
    host: str = "127.0.0.1"
    port: int = 8787
    mock: bool = True
    event_page_size: int = 200
    max_page_size: int = 1000
    onebot_url: str = ""
    onebot_token: str = ""
    onebot_self_id: str = ""
    onebot_offline_seconds: int = 90
    provider: str = "external"
    mcp_token: str = ""
    gateway_cmd: str = ""
    gateway_cwd: str = ""
    gateway_ready_url: str = ""
    gateway_task: str = ""
    gateway_force_start: bool = False
    driver_auto_start: bool = True
    driver_source: str = ""
    driver_uin: str = ""
    gateway_admin_url: str = ""
    gateway_admin_user: str = "admin"
    gateway_admin_password: str = ""
    gateway_http_port: int = 3000
    gateway_ws_port: int = 3001
    official_appid: str = ""
    official_secret: str = ""
    official_sandbox: bool = False
    official_api_base: str = "https://api.sgroup.qq.com"
    official_token_url: str = "https://bots.qq.com/app/getAppAccessToken"
    llm_provider: str = "teamorouter"
    ai_proactive_enabled: bool = False
    ai_proactive_interval: int = 60
    ai_proactive_sessions: str = ""
    ai_proactive_prompt: str = ""
    official_qr_url: str = "https://q.qq.com/qqbot/{appid}"
    qr_mode: str = "login"
    ai_enabled: bool = False
    memory_enabled: bool = True
    # 群友档案/个人事实保留天数；0 表示不自动清理。
    user_memory_days: int = 30
    # QQ 空间授权/说说采集：已列入未来待办，默认关闭；代码保留但不在 UI 暴露。
    qzone_enabled: bool = False
    # memory-eternal 是跨项目共用的独立服务：优先复用官方默认实例。
    # 官方默认：7999 + ~/.dsh/memory-vault + memory-eternal.db。
    memory_eternal_enabled: bool = False
    memory_eternal_url: str = "http://127.0.0.1:7999"
    memory_eternal_db: str = "memory-eternal.db"
    memory_eternal_vault: str = ""
    memory_eternal_timeout: float = 2.0
    # 宿主名：免 token 过渡期用它归位到自己的空间（X-Memory-Agent 头）
    memory_eternal_agent: str = "chatbot"
    memory_eternal_token: str = ""
    memory_eternal_space: str = "chatbot"
    tts_provider: str = "edge"
    tts_vendor: str = "edge"
    tts_voice: str = "zh-CN-XiaoxiaoNeural"
    tts_base: str = ""
    tts_model: str = "tts-1"
    tts_key: str = ""
    tts_rate: str = "+0%"
    tts_volc_key: str = ""
    tts_resource_id: str = "seed-tts-2.0"
    llm_base: str = "https://api.teamorouter.cn/v1"
    llm_model: str = "deepseek-v4-flash"
    llm_key: str = ""
    provider_keys: dict = field(default_factory=dict)
    llm_key_file: str = ""
    llm_key_name: str = "TEAMOROUTER_API_KEY"
    ai_max_tokens: int = 1500
    ai_cooldown: int = 8
    ai_require_mention: bool = True
    ai_history: int = 8
    # 2026-11-24 成本管控令；默认值即线上约束，env 可覆盖。
    cost_control_enabled: bool = True
    cost_context_max_tokens: int = 400_000
    cost_max_steps_per_turn: int = 120
    cost_max_delegation_depth: int = 1
    cost_pro_model: str = "deepseek-v4-pro"
    cost_fallback_model: str = "deepseek-flash"
    cost_pro_whitelist: list[str] = field(
        default_factory=lambda: ["abae6a7a-8a53-4f06-890b-f3ab913fb87d"]
    )
    cost_daily_budget_cny: float = 100.0
    cost_bot_daily_budget_cny: float = 30.0
    cost_approval_threshold_cny: float = 100.0
    cost_owner_threshold_cny: float = 200.0
    cost_monthly_budget_cny: float = 3000.0
    cost_monthly_owner_ratio: float = 0.90
    cost_input_price_per_1k_cny: float = 0.001
    cost_output_price_per_1k_cny: float = 0.002
    web_search: bool = False
    ops_backup_dir: Path | None = None
    ops_run_dir: Path | None = None
    ops_backup_script: Path | None = None
    ops_backup_log: Path | None = None
    ops_backup_prefix: str = "staging-ccp-"
    ops_backup_keep: int = 7
    release_app_dir: Path | None = None
    release_script: Path | None = None
    release_spawn_mode: str = "cmd-start"
    release_lock_timeout: float = 6.0
    mcp_allowed_hosts: list[str] = field(
        default_factory=lambda: ["127.0.0.1", "127.0.0.1:*", "localhost", "localhost:*", "::1", "[::1]"]
    )

    @classmethod
    def load(cls, **overrides) -> "Settings":
        root = repo_root()
        data_dir = Path(os.environ.get("CCP_DATA_DIR", root / "data"))
        chatbot_root = Path(
            os.environ.get(
                "CCP_CHATBOT_ROOT",
                r"D:\Chatbot" if os.name == "nt" else str(root.parent),
            )
        )
        settings = cls(
            data_dir=data_dir,
            db_path=Path(os.environ.get("CCP_DB", data_dir / "ccp.db")),
            schema_dir=Path(os.environ.get("CCP_SCHEMA_DIR", root / "schema")),
            web_dir=Path(os.environ.get("CCP_WEB_DIR", Path(__file__).resolve().parent / "web")),
            host=os.environ.get("CCP_HOST", "127.0.0.1"),
            port=int(os.environ.get("CCP_PORT", "8787")),
            mock=_env_bool("CCP_MOCK", True),
            onebot_url=os.environ.get("CCP_ONEBOT_URL", "").strip(),
            onebot_token=os.environ.get("CCP_ONEBOT_TOKEN", "").strip(),
            onebot_self_id=os.environ.get("CCP_ONEBOT_SELF_ID", "").strip(),
            onebot_offline_seconds=int(os.environ.get("CCP_ONEBOT_OFFLINE_SECONDS", "90") or 90),
            provider=os.environ.get("CCP_PROVIDER", "external").strip().lower(),
            mcp_token=os.environ.get("CCP_MCP_TOKEN", "").strip(),
            gateway_cmd=os.environ.get("CCP_GATEWAY_CMD", "").strip(),
            gateway_cwd=os.environ.get("CCP_GATEWAY_CWD", "").strip(),
            gateway_ready_url=os.environ.get("CCP_GATEWAY_READY_URL", "").strip(),
            gateway_task=os.environ.get("CCP_GATEWAY_TASK", "").strip(),
            gateway_force_start=_env_bool("CCP_GATEWAY_FORCE_START", False),
            driver_auto_start=_env_bool("CCP_DRIVER_AUTO_START", True),
            driver_source=os.environ.get("CCP_DRIVER_SOURCE", "").strip(),
            driver_uin=os.environ.get("CCP_DRIVER_UIN", "").strip(),
            gateway_admin_url=os.environ.get("CCP_GATEWAY_ADMIN_URL", "").strip(),
            gateway_admin_user=os.environ.get("CCP_GATEWAY_ADMIN_USER", "admin").strip(),
            gateway_admin_password=os.environ.get("CCP_GATEWAY_ADMIN_PASSWORD", "").strip(),
            gateway_http_port=int(os.environ.get("CCP_GATEWAY_HTTP_PORT", "3000") or 3000),
            gateway_ws_port=int(os.environ.get("CCP_GATEWAY_WS_PORT", "3001") or 3001),
            official_appid=os.environ.get("CCP_OFFICIAL_APPID", "").strip(),
            official_secret=os.environ.get("CCP_OFFICIAL_SECRET", "").strip(),
            official_sandbox=_env_bool("CCP_OFFICIAL_SANDBOX", False),
            official_api_base=os.environ.get("CCP_OFFICIAL_API_BASE", "https://api.sgroup.qq.com").strip(),
            official_token_url=os.environ.get("CCP_OFFICIAL_TOKEN_URL", "https://bots.qq.com/app/getAppAccessToken").strip(),
            llm_provider=os.environ.get("CCP_LLM_PROVIDER", "teamorouter").strip(),
            ai_proactive_enabled=_env_bool("CCP_AI_PROACTIVE", False),
            ai_proactive_interval=int(os.environ.get("CCP_AI_PROACTIVE_INTERVAL", "60") or 60),
            ai_proactive_sessions=os.environ.get("CCP_AI_PROACTIVE_SESSIONS", "").strip(),
            ai_proactive_prompt=os.environ.get("CCP_AI_PROACTIVE_PROMPT", "").strip(),
            official_qr_url=os.environ.get("CCP_OFFICIAL_QR_URL", "https://q.qq.com/qqbot/{appid}").strip(),
            qr_mode=os.environ.get("CCP_QR_MODE", "login").strip(),
            ai_enabled=_env_bool("CCP_AI_ENABLED", False),
            memory_enabled=_env_bool("CCP_MEMORY", True),
            user_memory_days=max(0, min(3650, int(os.environ.get("CCP_USER_MEMORY_DAYS", "30") or 30))),
            qzone_enabled=_env_bool("CCP_QZONE_ENABLED", False),
            memory_eternal_enabled=_env_bool("CCP_MEMORY_ETERNAL", False),
            memory_eternal_url=os.environ.get(
                "CCP_MEMORY_ETERNAL_URL", "http://127.0.0.1:7999"
            ).strip(),
            memory_eternal_db=os.environ.get(
                "CCP_MEMORY_ETERNAL_DB", "memory-eternal.db"
            ).strip(),
            memory_eternal_vault=os.environ.get("CCP_MEMORY_ETERNAL_VAULT", "").strip(),
            memory_eternal_timeout=_env_float("CCP_MEMORY_ETERNAL_TIMEOUT", 2.0),
            memory_eternal_agent=os.environ.get("CCP_MEMORY_ETERNAL_AGENT", "chatbot").strip(),
            memory_eternal_token=os.environ.get("CCP_MEMORY_ETERNAL_TOKEN", "").strip(),
            memory_eternal_space=os.environ.get("CCP_MEMORY_ETERNAL_SPACE", "chatbot").strip(),
            tts_provider=os.environ.get("CCP_TTS_PROVIDER", "edge").strip() or "edge",
            tts_vendor=os.environ.get("CCP_TTS_VENDOR", "edge").strip() or "edge",
            tts_voice=os.environ.get("CCP_TTS_VOICE", "zh-CN-XiaoxiaoNeural").strip() or "zh-CN-XiaoxiaoNeural",
            tts_base=os.environ.get("CCP_TTS_BASE", "").strip(),
            tts_model=os.environ.get("CCP_TTS_MODEL", "tts-1").strip() or "tts-1",
            tts_key=os.environ.get("CCP_TTS_KEY", "").strip(),
            tts_rate=os.environ.get("CCP_TTS_RATE", "+0%").strip() or "+0%",
            tts_volc_key=os.environ.get("CCP_TTS_VOLC_KEY", "").strip(),
            tts_resource_id=os.environ.get("CCP_TTS_RESOURCE_ID", "seed-tts-2.0").strip() or "seed-tts-2.0",
            llm_base=os.environ.get("CCP_LLM_BASE", "https://api.teamorouter.cn/v1").strip(),
            llm_model=os.environ.get("CCP_LLM_MODEL", "deepseek-v4-flash").strip(),
            llm_key=os.environ.get("CCP_LLM_KEY", "").strip(),
            llm_key_file=os.environ.get("CCP_LLM_KEY_FILE", str(Path.home() / ".dsh" / ".env")).strip(),
            llm_key_name=os.environ.get("CCP_LLM_KEY_NAME", "TEAMOROUTER_API_KEY").strip(),
            ai_max_tokens=int(os.environ.get("CCP_AI_MAX_TOKENS", "1500") or 1500),
            ai_cooldown=int(os.environ.get("CCP_AI_COOLDOWN", "8") or 8),
            ai_require_mention=_env_bool("CCP_AI_REQUIRE_MENTION", True),
            ai_history=int(os.environ.get("CCP_AI_HISTORY", "8") or 8),
            cost_control_enabled=_env_bool("CCP_COST_CONTROL", True),
            cost_context_max_tokens=_env_int("CCP_CTX_MAX_TOKENS", 400_000),
            cost_max_steps_per_turn=_env_int("CCP_MAX_STEPS_PER_TURN", 120),
            cost_max_delegation_depth=_env_int("CCP_MAX_DELEGATION_DEPTH", 1),
            cost_pro_model=os.environ.get("CCP_PRO_MODEL", "deepseek-v4-pro").strip()
            or "deepseek-v4-pro",
            cost_fallback_model=os.environ.get("CCP_FALLBACK_MODEL", "deepseek-flash").strip()
            or "deepseek-flash",
            cost_pro_whitelist=_env_ids(
                "CCP_PRO_WHITELIST", ("abae6a7a-8a53-4f06-890b-f3ab913fb87d",)
            ),
            cost_daily_budget_cny=_env_float("CCP_DAILY_BUDGET_CNY", 100.0),
            cost_bot_daily_budget_cny=_env_float("CCP_BOT_DAILY_BUDGET_CNY", 30.0),
            cost_approval_threshold_cny=_env_float("CCP_APPROVAL_THRESHOLD_CNY", 100.0),
            cost_owner_threshold_cny=_env_float("CCP_OWNER_THRESHOLD_CNY", 200.0),
            cost_monthly_budget_cny=_env_float("CCP_MONTHLY_BUDGET_CNY", 3000.0),
            cost_monthly_owner_ratio=_env_float("CCP_MONTHLY_OWNER_RATIO", 0.90),
            cost_input_price_per_1k_cny=_env_float("CCP_INPUT_PRICE_PER_1K_CNY", 0.001),
            cost_output_price_per_1k_cny=_env_float("CCP_OUTPUT_PRICE_PER_1K_CNY", 0.002),
            web_search=_env_bool("CCP_WEB_SEARCH", False),
            ops_backup_dir=Path(
                os.environ.get("CCP_OPS_BACKUP_DIR", str(chatbot_root / "backup" / "daily"))
            ),
            ops_run_dir=Path(os.environ.get("CCP_OPS_RUN_DIR", str(chatbot_root / "run"))),
            ops_backup_script=Path(
                os.environ.get("CCP_OPS_BACKUP_SCRIPT", str(root / "scripts" / "backup_daily.py"))
            ),
            ops_backup_log=Path(
                os.environ.get("CCP_OPS_BACKUP_LOG", str(data_dir / "ops_backup_daily.log"))
            ),
            ops_backup_prefix=os.environ.get("CCP_OPS_BACKUP_PREFIX", "staging-ccp-").strip()
            or "staging-ccp-",
            ops_backup_keep=int(os.environ.get("CCP_OPS_BACKUP_KEEP", "7") or 7),
            release_app_dir=Path(os.environ.get("CCP_RELEASE_APP_DIR", str(chatbot_root / "app"))),
            release_script=Path(os.environ.get("CCP_RELEASE_SCRIPT", str(chatbot_root / "ops" / "release.ps1"))),
            release_spawn_mode=os.environ.get("CCP_RELEASE_SPAWN_MODE", "cmd-start").strip() or "cmd-start",
            release_lock_timeout=float(os.environ.get("CCP_RELEASE_LOCK_TIMEOUT", "6") or 6),
            mcp_allowed_hosts=[
                h.strip()
                for h in os.environ.get(
                    "CCP_MCP_ALLOWED_HOSTS",
                    "127.0.0.1,127.0.0.1:*,localhost,localhost:*,::1,[::1]",
                ).split(",")
                if h.strip()
            ],
        )
        for key, value in overrides.items():
            if value is not None:
                setattr(settings, key, value)
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        settings.apply_runtime_overrides()
        settings.apply_official_overrides()
        settings.apply_ai_overrides()
        settings.apply_driver_overrides()
        return settings

    RUNTIME_KEYS = (
        "ai_enabled",
        "memory_eternal_enabled",
        "user_memory_days",
        "qzone_enabled",
        "web_search",
        "group_reply_mode",
        "group_leader_bot_id",
        "llm_provider",
        "llm_model",
        "llm_base",
        "ai_cooldown",
        "ai_require_mention",
        "ai_max_tokens",
        "tts_provider",
        "tts_vendor",
        "tts_voice",
        "tts_base",
        "tts_model",
        "tts_key",
        "tts_rate",
        "tts_volc_key",
        "tts_resource_id",
        "ai_proactive_enabled",
        "ai_proactive_interval",
        "ai_proactive_sessions",
        "ai_proactive_prompt",
        "qr_mode",
        "official_qr_url",
    )
    AI_SECRET_KEYS = ("llm_key",)

    def apply_runtime_overrides(self) -> None:
        """data/runtime.json 覆盖（设置页保存的内容，重启后仍生效）。"""
        import json as _json

        path = self.data_dir / "runtime.json"
        try:
            data = _json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for key in self.RUNTIME_KEYS:
            if key in data:
                try:
                    setattr(self, key, data[key])
                except Exception:
                    pass

    def apply_driver_overrides(self) -> None:
        import json as _json

        path = self.data_dir / "driver.json"
        try:
            data = _json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if "auto_start" in data:
            self.driver_auto_start = bool(data["auto_start"])
        if data.get("install_path"):
            self.gateway_cwd = str(data["install_path"])
        if data.get("uin"):
            self.driver_uin = str(data["uin"])

    def save_driver_overrides(self, values: dict) -> None:
        import json as _json

        path = self.data_dir / "driver.json"
        current: dict = {}
        try:
            current = _json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            current = {}
        if "auto_start" in values:
            self.driver_auto_start = bool(values["auto_start"])
            current["auto_start"] = self.driver_auto_start
        if "install_path" in values:
            self.gateway_cwd = str(values["install_path"] or "")
            current["install_path"] = self.gateway_cwd
        if "uin" in values:
            self.driver_uin = str(values["uin"] or "")
            current["uin"] = self.driver_uin
        path.write_text(_json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")

    def apply_ai_overrides(self) -> None:
        import json as _json

        path = self.data_dir / "ai.json"
        try:
            data = _json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for key in self.RUNTIME_KEYS + self.AI_SECRET_KEYS:
            if key in data and data[key] not in (None, ""):
                setattr(self, key, data[key])
        if isinstance(data.get("provider_keys"), dict):
            self.provider_keys = {str(k): str(v) for k, v in data["provider_keys"].items() if v}

    def save_ai_overrides(self, values: dict) -> dict:
        import json as _json

        path = self.data_dir / "ai.json"
        current: dict = {}
        try:
            current = _json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            current = {}
        for key in self.RUNTIME_KEYS + self.AI_SECRET_KEYS:
            if key in values:
                setattr(self, key, values[key])
                current[key] = values[key]
        if values.get("llm_key"):
            provider = str(values.get("llm_provider") or self.llm_provider or "")
            if provider:
                self.provider_keys[provider] = str(values["llm_key"])
                current.setdefault("provider_keys", {})[provider] = str(values["llm_key"])
        path.write_text(_json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
        return current

    def apply_official_overrides(self) -> None:
        import json as _json

        path = self.data_dir / "official.json"
        try:
            data = _json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for key in ("official_appid", "official_secret", "official_sandbox", "official_api_base", "official_token_url"):
            if key in data and data[key] not in (None, ""):
                setattr(self, key, data[key])

    def save_official_overrides(self, values: dict) -> dict:
        import json as _json

        path = self.data_dir / "official.json"
        current: dict = {}
        try:
            current = _json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            current = {}
        for key in ("official_appid", "official_secret", "official_sandbox", "official_api_base", "official_token_url"):
            if key in values:
                setattr(self, key, values[key])
                current[key] = values[key]
        path.write_text(_json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
        return current

    def save_runtime_overrides(self, values: dict) -> dict:
        import json as _json

        path = self.data_dir / "runtime.json"
        current: dict = {}
        try:
            current = _json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            current = {}
        for key in self.RUNTIME_KEYS:
            if key in values:
                setattr(self, key, values[key])
                current[key] = values[key]
        path.write_text(_json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
        return current