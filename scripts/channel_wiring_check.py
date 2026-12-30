#!/usr/bin/env python
"""渠道接线自检：一个平台从后端到 UI 的 10 个接线点是否齐全。

用途：新增/改造 IM 渠道（个人 QQ、个人微信、企业微信、Telegram…）时，
在写代码前后各跑一次，避免「后端接了、UI 没入口」「UI 有卡片、注册表没登记」
「配置字段被 configure() 白名单静默丢掉」这类返工。

    python scripts/channel_wiring_check.py --platform telegram
    python scripts/channel_wiring_check.py --all
    python scripts/channel_wiring_check.py --platform wecom_bot --json

纯 stdlib、只读源码（ast + 正则），不 import ccp、不发网络请求、不连数据库。
退出码：0 = 无 FAIL（允许 WARN）；1 = 有 FAIL。

原则：这是「需要人看」的体检表，不是银弹。PASS 只证明接线点在，
不代表平台联调通过——真实收发必须另有凭证探活与回放证据。
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

try:  # Windows 控制台默认 GBK，中文会糊；不改变文件写入编码。
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):  # pragma: no cover
    pass

ROOT = Path(__file__).resolve().parents[1]
CH = ROOT / "src" / "ccp" / "channels"
# 渠道页真源：服务端 web_dir 默认就是 src/ccp/web，`/` 每请求读这份文件。
UI_SRC = ROOT / "src" / "ccp" / "web" / "index.html"
# 历史快照/打包残留：改了也没用，只用来判断「是不是改错文件了」。
UI_SNAPSHOTS = [
    ROOT / "desktop" / "ui" / "app" / "index.html",
    ROOT / "desktop" / "ui" / "static" / "index.html",
    ROOT / "desktop" / "src-tauri" / "resources" / "ccp" / "_internal" / "ccp" / "web" / "index.html",
]

# 纯内部调优键：不暴露给用户，configure() 丢掉它们属于正常，只提示不判死。
INTERNAL_KEYS = {
    "dedupe_maxsize",
    "buffer_size",
    "queue_size",
    "poll_interval",
    "max_items",
    "heartbeat_interval",
    "reconnect_max_delay",
}

# 多个平台键共用一个 UI 卡片（企业微信群机器人挂在「企业微信」卡片上，
# 靠 mode=bot 区分）：检查 UI 时按父卡片算，不要求为子键再画一张卡。
UI_SHARED = {"wecom_bot": "wecom"}

PASS, WARN, FAIL, SKIP = "PASS", "WARN", "FAIL", "SKIP"


# --------------------------------------------------------------------- helpers
def _lit(node: ast.AST):
    try:
        return ast.literal_eval(node)
    except (ValueError, SyntaxError):
        return ast.unparse(node) if hasattr(ast, "unparse") else None


def _parse(path: Path) -> ast.Module | None:
    if not path.exists():
        return None
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _module_consts(tree: ast.Module) -> dict[str, ast.AST]:
    out: dict[str, ast.AST] = {}
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    out[target.id] = node.value
    return out


def _dict_keys(node: ast.AST) -> list[str]:
    if not isinstance(node, ast.Dict):
        return []
    keys = []
    for key in node.keys:
        value = _lit(key) if key is not None else None
        if isinstance(value, str):
            keys.append(value)
    return keys


def _dict_of_dicts(node: ast.AST) -> dict[str, ast.AST]:
    if not isinstance(node, ast.Dict):
        return {}
    out: dict[str, ast.AST] = {}
    for key, value in zip(node.keys, node.values):
        name = _lit(key) if key is not None else None
        if isinstance(name, str):
            out[name] = value
    return out


def _tuple_strings(node: ast.AST) -> list[str]:
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return [v for v in (_lit(e) for e in node.elts) if isinstance(v, str)]
    return []


def _config_keys(adapter_src: str) -> set[str]:
    """适配器从 config 读到的键名；用于发现被 configure() 白名单丢掉字段。"""
    keys: set[str] = set()
    for match in re.finditer(r"config\.get\(\s*['\"]([A-Za-z0-9_]+)['\"]", adapter_src):
        keys.add(match.group(1))
    for match in re.finditer(r"config\[\s*['\"]([A-Za-z0-9_]+)['\"]\s*\]", adapter_src):
        keys.add(match.group(1))
    return keys


@dataclass
class Check:
    id: str
    title: str
    status: str
    detail: str = ""
    where: str = ""

    def as_dict(self) -> dict:
        return {"id": self.id, "title": self.title, "status": self.status,
                "detail": self.detail, "where": self.where}


@dataclass
class Report:
    platform: str
    checks: list[Check] = field(default_factory=list)

    def add(self, cid: str, title: str, status: str, detail: str = "", where: str = "") -> None:
        self.checks.append(Check(cid, title, status, detail, where))

    @property
    def failed(self) -> bool:
        return any(c.status == FAIL for c in self.checks)

    def counts(self) -> dict[str, int]:
        out = {PASS: 0, WARN: 0, FAIL: 0, SKIP: 0}
        for c in self.checks:
            out[c.status] = out.get(c.status, 0) + 1
        return out


# ----------------------------------------------------------------- source model
class Sources:
    """一次性读出所有接线点的现状。"""

    def __init__(self, root: Path = ROOT) -> None:
        self.root = root
        ch = root / "src" / "ccp" / "channels"
        self.cap_path = ch / "capabilities.py"
        self.reg_path = ch / "registry.py"
        self.route_path = root / "src" / "ccp" / "api" / "channel_routes.py"
        self.ui_src = root / "src" / "ccp" / "web" / "index.html"
        self.ui_snapshots = [
            root / "desktop" / "ui" / "app" / "index.html",
            root / "desktop" / "ui" / "static" / "index.html",
            root / "desktop" / "src-tauri" / "resources" / "ccp" / "_internal" / "ccp" / "web" / "index.html",
        ]
        self.base_path = ch / "base.py"

        cap_tree = _parse(self.cap_path) or ast.parse("")
        cap_consts = _module_consts(cap_tree)
        self.caps = _dict_of_dicts(cap_consts.get("CAPABILITIES", ast.parse("{}").body[0].value))
        self.aliases = {
            k: v for k, v in (
                (_lit(n), _lit(v))
                for n, v in zip(
                    (cap_consts.get("ALIASES", ast.parse("{}").body[0].value)).keys,
                    (cap_consts.get("ALIASES", ast.parse("{}").body[0].value)).values,
                )
            )
            if isinstance(k, str) and isinstance(v, str)
        }

        reg_tree = _parse(self.reg_path) or ast.parse("")
        reg_consts = _module_consts(reg_tree)
        self.adapters = _dict_of_dicts(reg_consts.get("PLATFORM_ADAPTERS", ast.parse("{}").body[0].value))
        self.secret_fields = {
            k: _tuple_strings(v)
            for k, v in _dict_of_dicts(reg_consts.get("SECRET_FIELDS", ast.parse("{}").body[0].value)).items()
        }
        self.required = {
            k: _tuple_strings(v)
            for k, v in _dict_of_dicts(reg_consts.get("REQUIRED_CREDENTIALS", ast.parse("{}").body[0].value)).items()
        }
        self.default_names = {
            k: _lit(v) for k, v in _dict_of_dicts(reg_consts.get("DEFAULT_NAMES", ast.parse("{}").body[0].value)).items()
        }
        public_node = reg_consts.get("PUBLIC_FIELDS", ast.parse("set()").body[0].value)
        self.public_fields = set(_tuple_strings(public_node)) if not isinstance(public_node, ast.Call) else set()
        # registry 里对某些平台做的「不支持 / 未实现」硬拦截
        reg_src = self.reg_path.read_text(encoding="utf-8") if self.reg_path.exists() else ""
        self.blocked: dict[str, str] = {}
        for match in re.finditer(r"if key in \{([^}]+)\}:\s*\n\s*raise ChannelError\(\"(\w+)\"", reg_src):
            names = [n.strip().strip("'\"") for n in match.group(1).split(",") if n.strip()]
            for name in names:
                self.blocked[name] = match.group(2)

        self.routes: list[tuple[str, tuple[str, ...]]] = []  # (path, methods)
        self.route_platforms: set[str] = set()
        if self.route_path.exists():
            route_src = self.route_path.read_text(encoding="utf-8")
            for match in re.finditer(
                r"@router\.(get|post|put|api_route)\(\s*['\"]([^'\"]+)['\"]"
                r"(?:,\s*methods=\[([^\]]*)\])?",
                route_src,
            ):
                verb, path = match.group(1), match.group(2)
                if verb == "api_route":
                    methods = tuple(m.strip().strip("'\"") for m in (match.group(3) or "").split(",") if m.strip())
                else:
                    methods = (verb.upper(),)
                self.routes.append((path, methods))
                seg = [p for p in path.split("/") if p and not p.startswith("{")]
                if seg:
                    self.route_platforms.add(seg[-1].lower() if len(seg) > 1 else seg[0].lower())
            for match in re.finditer(r"(handle_inbound|verify_url)\(\s*['\"]([A-Za-z0-9_]+)['\"]", route_src):
                self.route_platforms.add(match.group(2))

        self._ui = None

    # ------------------------------------------------------------------ UI
    @property
    def ui(self) -> dict:
        if self._ui is not None:
            return self._ui
        data = {"cards": [], "commented": [], "fields": [], "field_map": {},
                "hooks": [], "path": None, "snapshots": {}}
        if self.ui_src.exists():
            text = self.ui_src.read_text(encoding="utf-8", errors="replace")
            data["path"] = str(self.ui_src.relative_to(self.root))
            cards_block = _block(text, r"var CH_CARDS\s*=\s*\[", r"\n\s*\];")
            active, commented = _split_comments(cards_block)
            data["cards"] = re.findall(r"key:\s*'([A-Za-z0-9_]+)'", active)
            data["commented"] = re.findall(r"key:\s*'([A-Za-z0-9_]+)'", commented)
            fields_block = _block(text, r"var CH_FIELDS\s*=\s*\{", r"\n\s*\};")
            data["fields"] = re.findall(r"^\s{4}([A-Za-z0-9_]+):\s*\[", fields_block, flags=re.MULTILINE)
            data["field_map"] = {
                m.group(1): re.findall(r"k:\s*'([A-Za-z0-9_]+)'", m.group(2))
                for m in re.finditer(
                    r"^\s{4}([A-Za-z0-9_]+):\s*\[(.*?)^\s{4}\],", fields_block,
                    flags=re.MULTILINE | re.DOTALL,
                )
            }
            hooks_block = _block(text, r"var CH_HOOKS\s*=\s*\{", r"\n\s*\};")
            data["hooks"] = re.findall(r"^\s{4}([A-Za-z0-9_]+):\s*\{", hooks_block, flags=re.MULTILINE)
            for snap in self.ui_snapshots:
                if not snap.exists():
                    continue
                try:
                    snap_text = snap.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                same = snap_text == text
                data["snapshots"][str(snap.relative_to(self.root))] = {
                    "same": same,
                    "cards": re.findall(r"key:\s*'([A-Za-z0-9_]+)'",
                                        _split_comments(_block(snap_text, r"var CH_CARDS\s*=\s*\[", r"\n\s*\];"))[0]),
                }
        self._ui = data
        return data

    # -------------------------------------------------------------- adapter
    def adapter_source(self, platform: str) -> tuple[str, str]:
        node = self.adapters.get(platform)
        if node is None:
            return "", ""
        cls = node.id if isinstance(node, ast.Name) else ""
        for path in sorted(CH.glob("*.py")):
            if path.name == "__init__.py":
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if re.search(rf"^class\s+{re.escape(cls)}\b", text, flags=re.MULTILINE):
                return cls, text
        return cls, ""


def _block(text: str, start_pat: str, end_pat: str) -> str:
    start = re.search(start_pat, text)
    if not start:
        return ""
    rest = text[start.end():]
    end = re.search(end_pat, rest)
    return rest[: end.start()] if end else rest


def _base_class(text: str, cls: str) -> str:
    match = re.search(rf"^class\s+{re.escape(cls)}\(([^)]*)\)", text, flags=re.MULTILINE)
    if not match:
        return "?"
    bases = [b.split(".")[-1].strip() for b in match.group(1).split(",") if b.strip()]
    for base in bases:
        if base in {"HalfAdapter", "ChannelAdapter"}:
            return base
    return bases[0] if bases else "?"


# ------------------------------------------------------------------- the checks
def check_platform(src: Sources, platform: str) -> Report:
    key = src.aliases.get(platform, platform)
    report = Report(platform=key)

    # 1. capability 单一口径
    cap_node = src.caps.get(key)
    if cap_node is None:
        report.add("C1", "capability 矩阵有条目", FAIL,
                   f"src/ccp/channels/capabilities.py 的 CAPABILITIES 里没有 {key!r}",
                   "src/ccp/channels/capabilities.py")
    else:
        detail = ""
        if isinstance(cap_node, ast.Call):
            kwargs = {kw.arg: _lit(kw.value) for kw in cap_node.keywords if kw.arg}
            detail = (f"label={kwargs.get('label')!r} live={kwargs.get('live', True)} "
                      f"status={kwargs.get('status', 'ready')!r} "
                      f"send={kwargs.get('can_send_text')} recv={kwargs.get('can_receive')}")
        report.add("C1", "capability 矩阵有条目", PASS, detail, "src/ccp/channels/capabilities.py")

    # 2. 注册表硬拦截有没有解除
    if key in src.blocked:
        report.add("C2", "registry 未拦截该平台", FAIL,
                   f"_require_supported() 主动抛 {src.blocked[key]}；要在 registry 里删掉这条拦截再谈接入",
                   "src/ccp/channels/registry.py")
    else:
        report.add("C2", "registry 未拦截该平台", PASS, "", "src/ccp/channels/registry.py")

    # 3. 适配器登记 + 类实现
    cls, src_text = src.adapter_source(key)
    if key not in src.adapters:
        report.add("C3", "PLATFORM_ADAPTERS 已登记", FAIL,
                   "registry.PLATFORM_ADAPTERS 没有该平台 → configure/status/test 全都看不到它",
                   "src/ccp/channels/registry.py")
    elif not src_text:
        report.add("C3", "PLATFORM_ADAPTERS 已登记", FAIL,
                   f"登记为 {cls}，但 src/ccp/channels/ 里找不到这个类",
                   "src/ccp/channels/")
    else:
        report.add("C3", "PLATFORM_ADAPTERS 已登记", PASS, f"{cls}", "src/ccp/channels/registry.py")

    # 4. 六件事是否实现（start/stop/send_text/send_image/on_message/health）
    if src_text:
        base_cls = _base_class(src_text, cls)
        methods = set(re.findall(r"^\s{4}async def (\w+)", src_text, flags=re.MULTILINE))
        methods |= set(re.findall(r"^\s{4}def (\w+)", src_text, flags=re.MULTILINE))
        if base_cls in {"HalfAdapter", "ChannelAdapter"}:
            base_src = (CH / "half.py").read_text(encoding="utf-8", errors="replace") if base_cls == "HalfAdapter" else ""
            methods |= set(re.findall(r"^\s{4}async def (\w+)", base_src, flags=re.MULTILINE))
            methods |= set(re.findall(r"^\s{4}def (\w+)", base_src, flags=re.MULTILINE))
        missing = [m for m in ("start", "stop", "send_text", "send_image", "on_message", "health") if m not in methods]
        if missing:
            report.add("C4", "ChannelAdapter 六件事齐全", FAIL,
                       f"{cls}({base_cls}) 缺少 {', '.join(missing)}（抽象方法缺一个就实例化不了）",
                       "src/ccp/channels/")
        else:
            report.add("C4", "ChannelAdapter 六件事齐全", PASS,
                       f"{cls} ← {base_cls}", "src/ccp/channels/")
    else:
        report.add("C4", "ChannelAdapter 六件事齐全", SKIP,
                   "没有登记适配器类，跳过", "src/ccp/channels/")

    # 5. 凭证：SECRET_FIELDS / REQUIRED_CREDENTIALS
    secrets = src.secret_fields.get(key)
    required = src.required.get(key)
    if secrets is None:
        report.add("C5", "SECRET_FIELDS 声明密文键", WARN,
                   "没有声明 → 该平台所有字段都按明文写进 bots.config，凭证会落盘明文",
                   "src/ccp/channels/registry.py")
    else:
        report.add("C5", "SECRET_FIELDS 声明密文键", PASS, ", ".join(secrets), "src/ccp/channels/registry.py")
    if required is None:
        registry_src = src.reg_path.read_text(encoding="utf-8", errors="replace") if src.reg_path.exists() else ""
        special = f'platform == "{key}"' in registry_src or f"platform == '{key}'" in registry_src
        if special:
            report.add("C6", "REQUIRED_CREDENTIALS 声明必填", PASS,
                       "在 _missing_credentials() 里按平台特判（静态检查不展开判据）",
                       "src/ccp/channels/registry.py")
        else:
            report.add("C6", "REQUIRED_CREDENTIALS 声明必填", WARN,
                       "没声明 → 半配置也会被当成 configured=true，测试连接才会报缺字段",
                       "src/ccp/channels/registry.py")
    else:
        report.add("C6", "REQUIRED_CREDENTIALS 声明必填", PASS, ", ".join(required), "src/ccp/channels/registry.py")

    # 7. UI 上能填的每个字段，configure() 必须真的收得下
    accepted = set(src.public_fields) | set(secrets or ())
    ui_field_keys = (src.ui.get("field_map") or {}).get(key, [])
    src_label = "src/ccp/web/index.html"
    if ui_field_keys:
        dropped = [f for f in ui_field_keys if f not in accepted]
        if dropped:
            report.add("C7", "UI 字段后端能接收", FAIL,
                       f"CH_FIELDS 里有 {', '.join(dropped)}，但 PUBLIC_FIELDS / SECRET_FIELDS 都没它 → "
                       "configure() 静默丢弃，用户填了等于没填（最隐蔽的一类返工）",
                       f"{src_label} + src/ccp/channels/registry.py")
        else:
            report.add("C7", "UI 字段后端能接收", PASS, f"{len(ui_field_keys)} 个字段", src_label)
    else:
        report.add("C7", "UI 字段后端能接收", SKIP,
                   "CH_FIELDS 里没有该平台的凭证表单（专属面板/仅说明）", src_label)
    # 7b. 适配器读的配置键必须能被 configure() 存下来
    # 同一个适配器类可以登记多个平台键（wecom / wecom_bot 共用一个），
    # 因此按「共用该类的所有平台」的白名单取并集。
    if src_text:
        siblings = [p for p, node in src.adapters.items()
                    if isinstance(node, ast.Name) and node.id == cls]
        for sibling in siblings:
            accepted |= set(src.public_fields) | set(src.secret_fields.get(sibling) or ())
        read_keys = _config_keys(src_text)
        dropped = sorted(read_keys - accepted - {"mode", "timeout", "api_base"})
        hard = [k for k in dropped if k not in INTERNAL_KEYS]
        soft = [k for k in dropped if k in INTERNAL_KEYS]
        if hard:
            report.add("C7b", "适配器读的键可落库", FAIL,
                       f"适配器读 {', '.join(hard)}，白名单里没有 → 永远是默认值",
                       "src/ccp/channels/registry.py")
        elif soft:
            report.add("C7b", "适配器读的键可落库", WARN,
                       f"{', '.join(soft)} 属于内部调优键，不可通过 UI 配；默认值能否接受？",
                       "src/ccp/channels/")
        else:
            report.add("C7b", "适配器读的键可落库", PASS, f"{len(read_keys)} 个键", "src/ccp/channels/")
    else:
        report.add("C7b", "适配器读的键可落库", SKIP, "没有适配器源码可读", "src/ccp/channels/")

    # 8. 入站入口（webhook / 回调 / 长轮询）
    needs_route = key in src.route_platforms or key in (src.ui.get("hooks") or [])
    has_route = key in src.route_platforms
    if has_route:
        paths = [p for p, _m in src.routes if f"/{key}" in p]
        report.add("C8", "入站路由存在", PASS, " ".join(paths[:4]), "src/ccp/api/channel_routes.py")
    elif needs_route:
        report.add("C8", "入站路由存在", FAIL,
                   "UI 配了回调地址（CH_HOOKS）但 channel_routes.py 没有对应路由 → 平台回调会 404",
                   "src/ccp/api/channel_routes.py")
    elif src_text and "polling" in src_text.lower():
        report.add("C8", "入站路由存在", SKIP, "长轮询型，不需要公网回调路由", "src/ccp/channels/")
    else:
        report.add("C8", "入站路由存在", WARN,
                   "既没有回调路由也没看到 polling —— 确认收消息走哪条链路",
                   "src/ccp/api/channel_routes.py")

    # 9. UI 接线（别名算同一张卡；wecom_bot 复用 wecom 卡；被注释掉的卡片单独提示）
    ui = src.ui
    cards = ui.get("cards") or []
    commented = ui.get("commented") or []
    ui_keys = {k for k in cards if src.aliases.get(k, k) == key}
    shared = UI_SHARED.get(key)
    if shared and shared in cards:
        ui_keys.add(shared)
    src_label = "src/ccp/web/index.html"
    if not ui.get("path"):
        report.add("C9", "渠道页卡片", FAIL, "找不到渠道页真源 src/ccp/web/index.html", src_label)
    elif ui_keys:
        note = "共用父卡片 " + ", ".join(sorted(ui_keys)) if shared in ui_keys and key not in cards else "CH_CARDS"
        report.add("C9", "渠道页卡片", PASS, note, src_label)
    elif any(src.aliases.get(k, k) == key for k in commented) or (shared and shared in commented):
        report.add("C9", "渠道页卡片", WARN,
                   "卡片只在注释里（当前 UI 收敛为 QQ 个人号 / QQ 官方号 / 微信个人号）；"
                   "要放回就取消注释并从注释区移到 CH_CARDS 活跃段",
                   src_label)
    else:
        report.add("C9", "渠道页卡片", FAIL,
                   f"CH_CARDS 里没有 {key!r}（活跃：{', '.join(cards)}）→ 用户在渠道页看不到这个平台",
                   src_label)

    if ui_keys:
        mode = _card_mode(src, sorted(ui_keys)[0])
        if mode == "live":
            fields = ui.get("fields") or []
            hit = [k for k in ui_keys if k in fields]
            if not hit:
                report.add("C10", "渠道页表单字段", FAIL,
                           f"CH_FIELDS 没有 {key!r} → 点卡片只能看说明，填不了凭证", src_label)
            else:
                report.add("C10", "渠道页表单字段", PASS, "CH_FIELDS", src_label)
        else:
            report.add("C10", "渠道页表单字段", SKIP,
                       f"mode={mode}，走专属面板/说明路径，不用通用凭证表单", src_label)
    else:
        report.add("C10", "渠道页表单字段", SKIP, "卡片没上，谈不上表单字段", src_label)

    # 11. 改的是不是真源（desktop/ 下都是历史快照或打包残留，改了不会生效）
    snaps = ui.get("snapshots") or {}
    lagging = [p for p, s in snaps.items() if not s["same"]]
    if not snaps:
        report.add("C11", "UI 真源/快照", SKIP, "没有可比对的快照副本", src_label)
    elif lagging:
        report.add("C11", "UI 真源/快照", WARN,
                   "以下副本与真源不同（历史快照/打包残留，别改它们，改完重新打包）："
                   + ", ".join(lagging[:3]),
                   src_label)
    else:
        report.add("C11", "UI 真源/快照", PASS, "副本与真源一致", src_label)

    # 12. 测试覆盖（只认 tests/channels 下的适配器测试；不走 channels 骨架的平台直接跳过）
    tokens = _tokens_of(src, key)
    adapter_test, shared_note = _find_tests(tokens, cls)
    if key not in src.adapters:
        fallback = _find_any_test(tokens)
        report.add("C12", "适配器单测覆盖", SKIP,
                   "该平台没走 channels/ 骨架，适配器测试在别处"
                   + (f"（疑似 {fallback}）" if fallback else ""),
                   "tests/")
    elif adapter_test is not None:
        text = adapter_test.read_text(encoding="utf-8", errors="replace")
        count = len(re.findall(r"^\s*(?:async )?def test_", text, flags=re.MULTILINE))
        status = PASS if count >= 12 else WARN
        report.add("C12", "适配器单测覆盖", status,
                   f"{adapter_test.name}: {count} 条（{shared_note or '本平台'}；基线 12 条/平台）",
                   str(adapter_test.relative_to(ROOT)))
    else:
        report.add("C12", "适配器单测覆盖", FAIL,
                   f"没有 tests/channels 下的测试覆盖 {key}；至少 12 条："
                   "验签失败/幂等/429/5xx/重连/空内容/health 不含 token",
                   "tests/channels/")

    docs = _docs_mentioning({key} | {a for a, t in src.aliases.items() if t == key}, key)
    if docs:
        report.add("C13", "接入文档", PASS, ", ".join(docs[:3]), "docs/")
    else:
        report.add("C13", "接入文档", WARN,
                   f"docs/ 里没有提到 {key} 的接入步骤；照 docs/09-QQ接入.md 补一份，"
                   "否则下次还得口述一遍（协议端怎么装、凭证从哪抄、怎么验）",
                   "docs/")

    return report


def _split_comments(text: str) -> tuple[str, str]:
    """把 JS 片段拆成「活跃代码」与「被 /* */ 注释掉的代码」。

    渠道页当前的平台卡片一半在注释里（v1.9 收敛为 QQ+微信），
    必须区分「没写」和「写了但被注释」，否则会误判成已接入。
    """
    active: list[str] = []
    commented: list[str] = []
    depth = 0
    for line in text.splitlines():
        opens = line.count("/*")
        closes = line.count("*/")
        if depth > 0:
            commented.append(line)
        elif opens and not closes:
            commented.append(line)
        else:
            active.append(line)
        depth = max(0, depth + opens - closes)
    return "\n".join(active), "\n".join(commented)


def _card_mode(src: Sources, key: str) -> str:
    text = src.ui_src.read_text(encoding="utf-8", errors="replace") if src.ui_src.exists() else ""
    block = _block(text, r"var CH_CARDS\s*=\s*\[", r"\n\s*\];")
    for line in block.splitlines():
        if f"key: '{key}'" in line:
            match = re.search(r"mode:\s*'([a-z-]+)'", line)
            return match.group(1) if match else "live"
    return "live"


def _tokens_of(src: Sources, key: str) -> set[str]:
    """平台键 + 别名 + 下划线段，用于在测试/文档里定位同族内容。"""
    tokens = {key, *key.split("_")}
    tokens |= {alias for alias, target in src.aliases.items() if target == key}
    return {t for t in tokens if len(t) >= 2}


def _find_tests(tokens: set[str], cls: str) -> tuple[Path | None, str]:
    """只在 tests/channels 里找适配器测试；精确名优先，其次类名命中。"""
    root = ROOT / "tests" / "channels"
    if not root.exists():
        return None, ""
    files = sorted(root.glob("test_*.py"))
    exact = [p for p in files if p.stem.lower() in {f"test_{t.lower()}" for t in tokens}]
    if exact:
        return exact[0], ""
    if cls:
        for path in files:
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if cls in text:
                return path, f"共用 {path.name}"
    return None, ""


def _find_any_test(tokens: set[str]) -> str:
    root = ROOT / "tests"
    if not root.exists():
        return ""
    for path in sorted(root.rglob("test_*.py")):
        stem = path.stem.lower()
        if any(len(t) >= 4 and t.lower() in stem for t in tokens):
            return str(path.relative_to(ROOT))
    return ""


def _docs_mentioning(tokens: set[str], key: str) -> list[str]:
    """找出真正讲「这个平台怎么接」的文档，而不是顺便提到它的文档。"""
    docs = ROOT / "docs"
    if not docs.exists():
        return []
    hits: list[str] = []
    for path in docs.rglob("*.md"):
        if "evidence" in path.parts:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lowered = text.lower()
        onboarding = ("接入" in text or "onboard" in lowered) and ("步骤" in text or "## " in text or "1." in text)
        if not onboarding:
            continue
        name_hit = any(token.lower() in path.name.lower() for token in tokens if len(token) >= 3)
        # 正文要真的在讲这个平台，而不是顺带提一句
        body_hit = lowered.count(key.lower()) >= 3
        if name_hit or (body_hit and key.lower() in lowered):
            hits.append(str(path.relative_to(ROOT)))
    return hits


# ----------------------------------------------------------------------- output
ICON = {PASS: "PASS", WARN: "WARN", FAIL: "FAIL", SKIP: "SKIP"}


def print_report(report: Report) -> None:
    counts = report.counts()
    print(f"\n=== {report.platform} · {ICON[PASS]} {counts[PASS]}  {ICON[WARN]} {counts[WARN]}  "
          f"{ICON[FAIL]} {counts[FAIL]}  {ICON[SKIP]} {counts[SKIP]}")
    for c in report.checks:
        print(f"[{c.status}] {c.id:<4} {c.title}")
        if c.detail:
            print(f"         {c.detail}")
        if c.where:
            print(f"         @ {c.where}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="IM 渠道接线自检（10+ 接线点）")
    parser.add_argument("--platform", "-p", action="append", default=[],
                        help="平台键，可重复：telegram / wecom / wechat_personal / qq_onebot …")
    parser.add_argument("--all", action="store_true", help="逐个检查 capability 矩阵里的所有平台")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)

    src = Sources()
    targets = list(args.platform)
    if args.all or not targets:
        targets = list(src.caps)
    reports = [check_platform(src, t) for t in targets]

    if args.json:
        payload = {
            "reports": [
                {"platform": r.platform, "failed": r.failed, "counts": r.counts(),
                 "checks": [c.as_dict() for c in r.checks]}
                for r in reports
            ]
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif len(reports) == 1:
        print_report(reports[0])
    else:
        rows = []
        for r in reports:
            c = r.counts()
            verdict = "FAIL" if r.failed else ("WARN" if c[WARN] else "OK")
            rows.append((r.platform, verdict, c[PASS], c[WARN], c[FAIL], c[SKIP]))
        width = max(len(r[0]) for r in rows)
        print(f"\n{'platform':<{width}}  verdict  pass warn fail skip")
        for row in rows:
            print(f"{row[0]:<{width}}  {row[1]:<7}  {row[2]:>4} {row[3]:>4} {row[4]:>4} {row[5]:>4}")
        print("\n单个平台详情：python scripts/channel_wiring_check.py -p <platform>")

    return 1 if any(r.failed for r in reports) else 0


if __name__ == "__main__":
    sys.exit(main())
