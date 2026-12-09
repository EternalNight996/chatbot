from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.responses import RedirectResponse
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from mcp.server.transport_security import TransportSecuritySettings

from .. import __version__
from ..adapters.mock import MockAdapter
from ..adapters.official_registry import OfficialRegistry
from ..adapters.onebot import OneBotAdapter
from ..adapters.router import TransportRouter
from ..channels.registry import ChannelRegistry
from ..channels.security import CredentialVault
from ..gateway import GatewaySupervisor
from ..services.announcer import Announcer
from ..services.autoreply import AutoReply
from ..services.driver import DriverManager
from ..services.notifier import Notifier
from ..services.silence import SilentBotGuard
from ..services.watchdog import GatewayWatchdog
from ..services.onebot_sync import sync_account
from ..services.wechat_watcher import WeChatWatcher
from ..services.wechat_send_queue import WeChatSendQueue
from ..bus import EventBus
from ..config import Settings
from ..db import Database
from ..ids import new_id, now_ms
from ..ingest import Ingest
from ..services.messaging import send_text
from ..seed import seed
from ..services.antirevoke import AntirevokeService
from ..services.bots import BotService
from ..services.commands import CommandService
from ..services.fleet import FleetService
from ..services.groups import GroupRegistry
from ..services.v160 import (
    BotConfigService,
    ComplianceService,
    GroupAuthService,
    PersonaProfileService,
)
from ..services.memory import MemoryService
from ..services.observe import ObserveService
from ..services.onboarding import OnboardingService
from ..services.persona_memory import PersonaMemory, scrub_sensitive
from ..services.recommend import RecommendationService
from ..services.recruit import RecruitService
from ..services.eternal_memory import from_settings as eternal_from_settings
from ..services.qzone import QzoneAuthService, QzoneProvider
from ..services.native_faces import NativeFaceStore
from ..services.voice import VoiceService
from ..services.official_onboard import OfficialOnboard
from ..services.snowcat import SnowCatManager
from ..services.instances import InstanceRegistry
from ..services.shift_roles import ShiftManager
from ..services.shift_v2 import BotShiftScheduler
from ..writer import Writer
from .context import AppContext
from .channel_routes import router as channel_router
from .qzone_routes import router as qzone_router
from .native_face_routes import router as native_face_router
from .persona_preset_routes import router as persona_preset_router
from .mcp_server import build_mcp
from .routes import router
from .ws import events_ws

def _memory_setup_html() -> str:
    return """<!doctype html><html lang="zh"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>记忆库部署</title>
<style>body{margin:0;background:#0e1116;color:#e8edf5;font:14px/1.6 system-ui,Segoe UI,sans-serif;padding:28px}.card{max-width:760px;border:1px solid #263041;border-radius:14px;padding:22px;background:#141a23}h1{font-size:20px;margin:0 0 6px}.faint{color:#8b98ab;font-size:12px}.bar{height:10px;background:#202838;border-radius:99px;overflow:hidden;margin:16px 0}.bar i{display:block;height:100%;width:0;background:#5aa9ff;transition:width .2s}.row{display:flex;gap:10px;margin-top:16px}.btn{background:#2a3446;color:#e8edf5;border:1px solid #35435a;border-radius:8px;padding:8px 14px;cursor:pointer}.btn.primary{background:#2563eb;border-color:#3b82f6}.btn:disabled{opacity:.45;cursor:not-allowed}#detail{font-size:12px;color:#9fb0c7;margin-top:10px;white-space:pre-wrap}.ok{color:#39d98a}</style></head><body><div class="card"><h1>记忆库未就绪</h1><div class="faint">memory-eternal 没有启动或未安装。可在这里下载独立运行包（含 node.exe），下载完成后重启 Chatbot 即可。</div><div class="bar"><i id="bar"></i></div><div id="detail">准备下载…</div><div class="row"><button class="btn primary" id="start">开始下载</button><button class="btn" id="cancel">取消</button><button class="btn" id="retry">刷新状态</button></div><div class="faint" style="margin-top:16px">缓存目录：%LOCALAPPDATA%\\com.eternal.chatbot\\control-plane\\deps-cache<br>也可手动放入 memory-eternal-standalone.zip</div></div>
<script>
var timer=null;function el(id){return document.getElementById(id)};function set(t){el('detail').textContent=t}
function poll(){fetch('/api/deps/memory',{cache:'no-store'}).then(r=>r.json()).then(function(d){var j=d.job||{};var p=Number(j.percent||0);el('bar').style.width=p+'%';set((j.state==='downloading'?'下载中 '+(j.received/1048576).toFixed(1)+' MB · '+p+'%':j.state==='installing'?'解压中…':j.state==='ready'||d.installed?'已下载，重启 Chatbot 后生效':j.state==='cancelled'?'已取消':j.error||'准备下载'));if(j.state==='downloading'||j.state==='installing'){timer=setTimeout(poll,1000)}else{el('start').disabled=false}}).catch(function(e){set('读取失败：'+e.message)})}
el('start').onclick=function(){el('start').disabled=true;fetch('/api/deps/memory/download',{method:'POST'}).then(function(){set('开始下载…');poll()}).catch(function(e){el('start').disabled=false;set('下载失败：'+e.message)})};
el('cancel').onclick=function(){fetch('/api/deps/memory/cancel',{method:'POST'}).then(function(){set('已取消')})};
el('retry').onclick=function(){poll()};poll();
</script></body></html>"""


logger = logging.getLogger(__name__)


async def _onebot_shift_bot(bots: BotService) -> dict | None:
    items = await bots.list()
    pool = [item for item in items if item.get("transport") == "onebot"]
    return pool[0] if pool else None


def _onebot_cfg(bot: dict | None) -> dict:
    """解析 bot.config（可能是 JSON 字符串也可能是 dict）。"""
    if not isinstance(bot, dict):
        return {}
    raw = bot.get("config")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "{}")
        except (ValueError, TypeError):
            return {}
    return raw if isinstance(raw, dict) else {}


def _onebot_self_id(bot: dict | None) -> str:
    """``sync_account`` 登录成功才会写 self_id；非空即代表「这个账号曾经登录过」。"""
    return str(_onebot_cfg(bot).get("self_id") or "").strip()


def _onebot_sync_target(ctx: AppContext, bot: dict | None) -> tuple[str, str]:
    """优先用 bot 自己的 OneBot 端点；全局 CCP_ONEBOT_URL 只做自动发现回落。

    部署 SnowCat 实例后 bot.config.onebot_url 指向 3201 等独立端口，而全局 3010 可能
    没有服务；如果还拿全局地址做登录健康检查，会把在线实例误报成「登录态失效」。
    """
    cfg = _onebot_cfg(bot)
    base = str(cfg.get("onebot_url") or getattr(ctx.settings, "onebot_url", "") or "").strip()
    token = str(cfg.get("onebot_token") or getattr(ctx.settings, "onebot_token", "") or "").strip()
    return base, token


async def _onebot_bound(ctx: AppContext) -> bool:
    """bots 表里是否存在「曾绑定过」的 OneBot 账号（transport=onebot 且 self_id 非空）。"""
    try:
        rows = await ctx.db.query(
            "SELECT id, config FROM bots WHERE transport = 'onebot'"
        )
    except Exception:  # pragma: no cover - 读库失败按未绑定处理，宁可少告警
        logger.debug("onebot binding probe failed", exc_info=True)
        return False
    return any(_onebot_self_id(row) for row in rows or [])


async def _observe_onebot_login(
    ctx: AppContext, succeeded: bool, bound: bool, base_url: str = ""
) -> None:
    """按「是否曾绑定过账号」决定是否产生登录态告警。

    首次使用 / 未绑定 / 从未登录时同步失败是常态，不告警，只清零连续失败计数；
    曾绑定过（config.self_id 非空）才把失败计入阈值，真实掉线才提醒。
    """
    notifier = getattr(ctx, "notifier", None)
    if notifier is None:
        return
    if not bound:
        await notifier.reset_login("QQ 未绑定，忽略登录态告警")
        return
    if succeeded:
        await notifier.observe_login(True)
    else:
        target = base_url or str(getattr(ctx.settings, "onebot_url", "") or "")
        await notifier.observe_login(False, {"base_url": target})


async def _onebot_sync_loop(ctx: AppContext) -> None:
    """等 OneBot 就绪后把真实账号同步成员工，并定期刷新群列表。

    同步一直照跑（首次扫码登录要能自动发现并建号），只有告警判断交给
    :func:`_observe_onebot_login`。
    """
    while True:
        succeeded = False
        base_url = ""
        try:
            current = await _onebot_shift_bot(ctx.bots)
            base_url, token = _onebot_sync_target(ctx, current)
            bot = await sync_account(
                db=ctx.db,
                bots=ctx.bots,
                base_url=base_url,
                token=token,
            )
            succeeded = bot is not None
        except asyncio.CancelledError:
            raise
        except Exception:  # pragma: no cover - 协议端未就绪是常态
            logger.debug("onebot sync failed", exc_info=True)
        # 同步之后再判绑定：首次扫码成功会当场建号写 self_id。
        await _observe_onebot_login(ctx, succeeded, await _onebot_bound(ctx), base_url)
        if succeeded:
            await asyncio.sleep(300)
            continue
        await asyncio.sleep(10)


async def _proactive_loop(ctx: AppContext) -> None:
    """冷场主动开话题 + 兼容旧的固定间隔主动消息。"""
    import time as _time

    from ..services.companion import CompanionIdle
    from ..services.messaging import send_text

    idle = None
    if ctx.ai is not None:
        idle = CompanionIdle(
            ai=ctx.ai,
            db=ctx.db,
            bots=ctx.bots,
            settings=ctx.settings,
            send=lambda bot, sid, text: send_text(ctx, bot, sid, text),
            emit=ctx.ingest.emit,
        )
    last = 0.0
    while True:
        await asyncio.sleep(30)
        try:
            if idle is not None:
                await idle.tick()

            s = ctx.settings
            if not s.ai_proactive_enabled or ctx.ai is None or not s.ai_proactive_sessions.strip():
                continue
            interval = max(5, int(s.ai_proactive_interval or 60)) * 60
            if _time.time() - last < interval:
                continue
            sessions = [x.strip() for x in s.ai_proactive_sessions.split(",") if x.strip()]
            bots = await ctx.bots.list()
            pool = [b for b in bots if b.get("transport") in {"onebot", "wechat", "channel"}]
            if not pool:
                continue
            sent = False
            for bot in pool:
                target_sessions = [
                    sid for sid in sessions
                    if (str(sid).startswith("wechat:") if str(bot.get("transport") or "") == "wechat" else not str(sid).startswith("wechat:"))
                ]
                if not target_sessions:
                    continue
                text = await ctx.ai.generate_proactive(bot)
                if not text:
                    continue
                for sid in target_sessions[:5]:
                    try:
                        await send_text(ctx, bot, sid, text)
                        sent = True
                    except Exception:
                        logger.exception("proactive send failed: %s", sid)
            if sent:
                last = _time.time()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.debug("proactive tick failed", exc_info=True)


async def _health_loop(ctx: AppContext) -> None:
    failures = 0
    while True:
        await asyncio.sleep(20)
        try:
            bots = await ctx.db.query("SELECT id, status FROM bots")
            now = now_ms()
            for bot in bots:
                ok = 1 if bot["status"] == "online" else 0
                await ctx.writer.sql(
                    "INSERT INTO health_checks (bot_id, ts, ok, latency_ms, detail)"
                    " VALUES (?, ?, ?, ?, '{}')",
                    [bot["id"], now, ok, 12 if ok else None],
                )
            if failures and ctx.notifier is not None:
                await ctx.notifier.recover("health_loop_failed", "健康采样已恢复")
            failures = 0
        except asyncio.CancelledError:
            raise
        except Exception:  # pragma: no cover - defensive
            failures += 1
            logger.exception("health loop failed")
            if ctx.notifier is not None:
                await ctx.notifier.alert(
                    "health_loop_failed",
                    "健康采样循环连续失败 %d 次" % failures,
                    detail={"consecutive_failures": failures},
                )


async def _silent_loop(guard: SilentBotGuard) -> None:
    """静默告警巡检：working 有 @ 无出站时发 P1，恢复后补 recovered。"""
    while True:
        try:
            await guard.check()
        except asyncio.CancelledError:
            raise
        except Exception:  # pragma: no cover - 告警失败不能拖垮控制面
            logger.exception("silent bot check failed")
        await asyncio.sleep(guard.interval_seconds)


async def _group_auth_expire_loop(ctx: AppContext) -> None:
    """群授权到期巡检：最多 60 秒内翻转 expired，读接口仍即时兜底。"""
    while True:
        try:
            await ctx.group_auth.expire_due()
        except asyncio.CancelledError:
            raise
        except Exception:  # pragma: no cover - 巡检失败不能拖垮控制面
            logger.exception("group auth expiry loop failed")
        await asyncio.sleep(60)


async def _announce_loop(announcer: Announcer) -> None:
    """定时公告执行器；默认全关，配置显式 enabled 才会发送。"""
    await announcer.run()


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings: Settings = app.state.settings
    db = Database(settings.db_path, settings.schema_dir)
    await asyncio.to_thread(db.migrate)

    writer = Writer(db)
    await writer.start()
    notifier = Notifier(data_dir=settings.data_dir)
    bus = EventBus()
    ingest = Ingest(writer, bus)
    if settings.memory_enabled:
        # 关闭 CCP_MEMORY 时绝不改变 v1.0.10 的落库行为。
        ingest.redactor = scrub_sensitive

    fleet = FleetService(db)
    observe = ObserveService(db)
    memory = MemoryService(db, writer)
    persona_memory = PersonaMemory(db, writer, settings, emit=ingest.emit)
    # 人设迁移与记忆开关无关；即使 CCP_MEMORY=0 也要把旧内置人设/失效角色修正。
    try:
        seed_result = await persona_memory.seed_from_bot_personas()
        logger.info("persona seed: %s", seed_result)
        pruned = await persona_memory.prune_users()
        if pruned.get("profiles") or pruned.get("facts"):
            logger.info("user directory pruned: %s", pruned)
    except Exception:
        logger.exception("persona seed failed")
    bots = BotService(db, writer, ingest, memory)
    groups = GroupRegistry(db, writer)
    compliance = ComplianceService(db, writer)
    group_auth = GroupAuthService(db, writer, compliance=compliance)
    bot_config = BotConfigService(db, writer, bots)
    persona_profile = PersonaProfileService(db, writer)
    try:
        migrated = await groups.migrate_legacy()
        if migrated.get("inserted") or migrated.get("cleaned_bots"):
            logger.info("group legacy migration: %s", migrated)
    except Exception:
        logger.exception("group legacy migration failed")
    try:
        persona_migrated = await bots.ensure_persona_per_bot(persona_memory)
        if persona_migrated.get("migrated"):
            logger.info("persona per-bot migration: %s", persona_migrated)
    except Exception:
        logger.exception("persona per-bot migration failed")
    eternal_memory = eternal_from_settings(settings)
    # QQ 空间能力已列入未来待办，默认不启动；CCP_QZONE_ENABLED=1 才启用。
    qzone_auth = QzoneAuthService(settings) if getattr(settings, "qzone_enabled", False) else None
    qzone_provider = QzoneProvider(qzone_auth) if qzone_auth is not None else None
    native_faces = NativeFaceStore(db, writer, settings.data_dir)
    voice = VoiceService(settings, settings.data_dir)
    recommendation = RecommendationService(settings.data_dir, db, writer)
    recruit = RecruitService(settings.data_dir)
    onboarding = OnboardingService()
    antirevoke = AntirevokeService(db, writer, ingest)
    commands = CommandService(db, writer, ingest, bots)
    ingest.on_recall = antirevoke.handle_recall

    mock_adapter: MockAdapter | None = None
    if settings.mock:
        mock_adapter = MockAdapter(ingest, db, bots)
        await mock_adapter.start()

    supervisor: GatewaySupervisor | None = None
    if settings.provider == "embedded":
        gateway_cmd = settings.gateway_cmd or r".\node.exe index.mjs"
        gateway_cwd = settings.gateway_cwd or str(settings.data_dir / "driver" / "snowluma")
        supervisor = GatewaySupervisor(
            gateway_cmd,
            gateway_cwd,
            settings.gateway_ready_url,
            settings.onebot_token,
            log_path=settings.data_dir / "gateway.log",
            task_name=settings.gateway_task,
            http_port=settings.gateway_http_port,
            ws_port=settings.gateway_ws_port,
            webhook_url=f"http://{settings.host}:{settings.port}/api/onebot/event",
            uin=settings.driver_uin,
        )
        dream_row = await db.query_one("SELECT COUNT(*) AS n FROM bots WHERE mode = 'dream'")
        has_dream = int((dream_row or {}).get("n") or 0) > 0
        if has_dream or settings.gateway_force_start or settings.driver_auto_start:
            asyncio.create_task(supervisor.start(), name="ccp-gateway")
        else:
            logger.info("gateway: idle until a 梦神(dream) bot is created")
            flag = settings.data_dir / "gateway.enabled"
            if flag.exists():
                logger.info("gateway: cleaning up previously enabled gateway")
                await supervisor.stop()

    # 全局 URL 只作为缺省回落；每个 bot 的 config.onebot_url 才是首选端点。
    # 即使 CCP_ONEBOT_URL 为空也必须建 adapter，否则多开个人 QQ 的
    # chat/send、message.send、shift 都会被 onebot_not_configured 拦住。
    onebot: OneBotAdapter = OneBotAdapter(
        ingest, db, bots, settings.onebot_url, settings.onebot_token
    )
    await onebot.start()

    shift_manager = ShiftManager(
        db,
        writer,
        adapter_getter=lambda: onebot,
        bot_getter=lambda: _onebot_shift_bot(bots),
        settings=settings,
        emit=ingest.emit,
    )
    # v1.5.1 起真正跑的是 per-bot 固定班次调度：只改 shift_active + 审计，
    # 不在 bot 内换人格。ShiftManager 仅保留给 /api/roles/* 旧读数和手动入口。
    shift_scheduler = BotShiftScheduler(
        db,
        writer,
        emit=ingest.emit,
    )

    watchdog: GatewayWatchdog | None = None
    if supervisor is not None:
        watchdog = GatewayWatchdog(
            settings=settings, supervisor=supervisor, ingest=ingest, db=db, notifier=notifier
        )
        watchdog.start()

    driver = DriverManager(settings, supervisor)
    auto_reply: AutoReply | None = None
    send_router = TransportRouter(onebot, lambda: channels)
    if onebot is not None:
        auto_reply = AutoReply(
            db=db,
            ingest=ingest,
            bots=bots,
            settings=settings,
            adapter_getter=lambda: send_router,
            persona_memory=persona_memory,
            role_provider=lambda bot=None: str(
                (bot or {}).get("persona_role_id") or ""
            ),
            groups=groups,
            group_auth=group_auth,
            eternal=eternal_memory,
            native_faces=native_faces,
            voice=voice,
            recommend=recommendation,
            recruit=recruit,
        )
        ingest.on_message = auto_reply.handle

    wechat_watcher: WeChatWatcher | None = None
    if auto_reply is not None:
        wechat_watcher = WeChatWatcher(bots, auto_reply, ingest, db=db, antirevoke=antirevoke)
        wechat_watcher.start()

    adapters: dict[str, object] = {}
    official = OfficialRegistry(
        ingest,
        db,
        bots,
        token_url=settings.official_token_url,
        api_base=settings.official_api_base,
    )
    # 先按 DB 中已有 official bot 各起一条独立连接。
    await official.start()
    # 兼容只有环境变量、DB 里还没有 official bot 的旧部署。
    if not official.status()["items"] and settings.official_appid and settings.official_secret:
        legacy_bot = await bots.create(
            platform="qq",
            name="官方机器人",
            title="QQ 官方机器人",
            transport="official",
            endpoint="official",
            config={
                "app_id": settings.official_appid,
                "app_secret": settings.official_secret,
                "sandbox": settings.official_sandbox,
                "auto": True,
            },
            mode="official",
        )
        await official.register_bot(legacy_bot["id"])

    official_onboard = OfficialOnboard(bots, official)
    snowcat = SnowCatManager()
    instances = InstanceRegistry(settings.data_dir)
    try:
        _st = snowcat.status()
        if _st.get("can_start") and not _st.get("running") and not _st.get("webui"):
            snowcat.start()
    except Exception:
        logger.debug("snowcat auto-start skipped", exc_info=True)

    adapters["mock"] = mock_adapter
    if onebot is not None:
        adapters["onebot"] = onebot
    adapters["official"] = official

    channels: ChannelRegistry | None = None
    try:
        vault = CredentialVault(settings.data_dir)
        channels = ChannelRegistry(ingest, db, bots, vault)
        await channels.start()
        adapters["channel"] = channels
    except Exception:  # 凭证密钥不可用时只停渠道层，不拖垮值班主链路
        logger.exception("channels: registry init failed")
        channels = None

    commands.set_adapters(adapters)
    commands.set_adapter(mock_adapter)

    ctx = AppContext(
        settings=settings,
        db=db,
        writer=writer,
        bus=bus,
        ingest=ingest,
        fleet=fleet,
        observe=observe,
        bots=bots,
        onboarding=onboarding,
        commands=commands,
        antirevoke=antirevoke,
        onebot=onebot,
        gateway=supervisor,
        watchdog=watchdog,
        official=official,
        official_onboard=official_onboard,
        snowcat=snowcat,
        instances=instances,
        driver=driver,
        ai=auto_reply,
        persona_memory=persona_memory,
        shift_manager=shift_manager,
        notifier=notifier,
        groups=groups,
        group_auth=group_auth,
        bot_config=bot_config,
        persona_profile=persona_profile,
        compliance=compliance,
        eternal_memory=eternal_memory,
        qzone_auth=qzone_auth,
        qzone_provider=qzone_provider,
        native_faces=native_faces,
        recommendation=recommendation,
        recruit=recruit,
        channels=channels,
    )
    app.state.ctx = ctx
    wechat_queue = WeChatSendQueue(db, writer, bots)
    await wechat_queue.start()
    ctx.wechat_queue = wechat_queue
    app.state.wechat_queue = wechat_queue
    send_router.wechat_queue = wechat_queue
    if wechat_watcher is not None:
        wechat_watcher.set_queue(wechat_queue)

    async def _send_alert_to_boss(text: str) -> bool:
        if onebot is None:
            return False
        uin = notifier.qq_uin
        if not uin:
            logger.warning("alert qq sender: CCP_ALERT_QQ_UIN / qq.uin 未配置，跳过私聊告警")
            return False
        try:
            items = await ctx.bots.list()
        except Exception:
            return False
        pool = [b for b in items if b.get("transport") == "onebot"]
        if not pool:
            return False
        await onebot.invoke(
            "message.send",
            pool[0],
            {"session_id": f"qq:private:{uin}", "text": text},
        )
        return True

    notifier.set_qq_sender(_send_alert_to_boss)
    if onebot is not None:
        onebot.set_send_observer(notifier.record_send)
        onebot.set_inbound_observer(notifier.observe_inbound)

    silent_guard: SilentBotGuard | None = None
    if onebot is not None:
        silent_guard = SilentBotGuard(db, notifier)
    app.state.silent_guard = silent_guard

    announcer = Announcer(
        db=db,
        writer=writer,
        send=lambda bot, session_id, text: send_text(ctx, bot, session_id, text),
        emit=ingest.emit,
    )
    app.state.announcer = announcer

    if settings.mock:
        await seed(bots, db)

    proactive_task: asyncio.Task | None = None
    if auto_reply is not None:
        proactive_task = asyncio.create_task(_proactive_loop(ctx), name="ccp-proactive")
    if wechat_watcher is not None:
        app.state.wechat_watcher = wechat_watcher

    sync_task: asyncio.Task | None = None
    if settings.onebot_url:
        sync_task = asyncio.create_task(_onebot_sync_loop(ctx), name="ccp-onebot-sync")

    health_task: asyncio.Task | None = None
    if settings.mock:
        health_task = asyncio.create_task(_health_loop(ctx), name="ccp-health")

    announce_task = asyncio.create_task(_announce_loop(announcer), name="ccp-announce")
    shift_task: asyncio.Task | None = None
    if onebot is not None:
        shift_task = asyncio.create_task(
            shift_scheduler.run(), name="ccp-shift-v2"
        )
    silent_task: asyncio.Task | None = None
    if silent_guard is not None:
        silent_task = asyncio.create_task(
            _silent_loop(silent_guard), name="ccp-silent-bot"
        )
    group_auth_task = asyncio.create_task(
        _group_auth_expire_loop(ctx), name="ccp-group-auth-expiry"
    )
    logger.info("chatbot-cp ready (db=%s, mock=%s)", settings.db_path, settings.mock)

    mcp_session = app.state.mcp.session_manager.run()
    try:
        async with mcp_session:
            yield
    finally:
        if proactive_task:
            proactive_task.cancel()
        if sync_task:
            sync_task.cancel()
        if health_task:
            health_task.cancel()
        if announce_task:
            announce_task.cancel()
        if shift_task:
            shift_task.cancel()
        if silent_task:
            silent_task.cancel()
        group_auth_task.cancel()
        if mock_adapter:
            await mock_adapter.stop()
        watcher = getattr(app.state, "wechat_watcher", None)
        if watcher is not None:
            await watcher.stop()
        queue = getattr(app.state, "wechat_queue", None)
        if queue is not None:
            await queue.stop()
        if onebot:
            await onebot.stop()
        await official.stop()
        if channels is not None:
            await channels.stop()
        if watchdog:
            await watchdog.stop()
        if supervisor:
            await supervisor.stop()
        channel_app = getattr(app.state, "channel_app", None)
        if channel_app is not None:
            try:
                channel_app.state.store.close()
            except Exception:  # pragma: no cover - channel.db 关闭失败不阻塞主应用退出
                logger.warning("channel store close failed", exc_info=True)
        await eternal_memory.close()
        if qzone_auth is not None:
            try:
                await qzone_auth.close()
            except Exception:
                logger.warning("qzone auth close failed", exc_info=True)
        await writer.stop()
        logger.info("chatbot-cp stopped")


def create_app(settings: Settings | None = None) -> FastAPI:
    from ..logbuffer import install as _install_logs

    _install_logs()
    settings = settings or Settings.load()
    app = FastAPI(
        title="Chatbot Control Plane",
        version=__version__,
        description="Observe, command and remember across bot platforms.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["tauri://localhost", "http://tauri.localhost", "https://tauri.localhost", "null", "http://127.0.0.1:18787"],
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=False,
        allow_private_network=True,
    )

    @app.middleware("http")
    async def _mcp_auth(request, call_next):
        if request.url.path.startswith("/mcp"):
            try:
                import time as _time

                log = settings.data_dir / "mcp_audit.log"
                log.parent.mkdir(parents=True, exist_ok=True)
                with log.open("a", encoding="utf-8") as fh:
                    fh.write(
                        "%d %s %s %s\n"
                        % (
                            int(_time.time()),
                            request.method,
                            request.url.path,
                            request.client.host if request.client else "-",
                        )
                    )
            except Exception:
                pass
        if request.url.path.startswith("/mcp") and settings.mcp_token:
            auth = request.headers.get("authorization") or ""
            if auth != "Bearer " + settings.mcp_token:
                from fastapi.responses import JSONResponse

                return JSONResponse({"detail": "mcp_unauthorized"}, status_code=401)
        return await call_next(request)

    app.include_router(router, prefix="/api")
    app.include_router(qzone_router, prefix="/api")
    app.include_router(native_face_router, prefix="/api")
    app.include_router(persona_preset_router, prefix="/api")
    app.include_router(channel_router)
    app.add_api_websocket_route("/ws/events", events_ws)

    @app.get("/api/health", include_in_schema=False)
    async def api_health() -> dict:
        """Liveness alias used by the channel E2E/health gate."""
        return {"ok": True, "version": __version__}

    if settings.web_dir.exists():

        @app.middleware("http")
        async def _no_cache_static(request, call_next):
            response = await call_next(request)
            path = request.url.path
            if path.startswith("/static") or path == "/" or path.endswith((".js", ".css", ".html")):
                response.headers["cache-control"] = "no-store, must-revalidate"
            return response

        app.mount("/static", StaticFiles(directory=str(settings.web_dir)), name="static")

        @app.api_route("/memory-eternal/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
        async def memory_eternal_proxy(request: Request, path: str):
            """同源反向代理 memory-eternal 原生 UI，允许左侧栏 iframe 嵌入。"""
            import httpx
            target = str(getattr(settings, "memory_eternal_url", "http://127.0.0.1:7999")).rstrip("/") + "/" + path
            if request.url.query:
                target += "?" + request.url.query
            body = await request.body()
            headers = {k: v for k, v in request.headers.items() if k.lower() not in {"host", "content-length", "connection", "accept-encoding"}}
            try:
                async with httpx.AsyncClient(timeout=30.0) as client:
                    resp = await client.request(request.method, target, content=body, headers=headers)
            except Exception:
                # 记忆库未启动时，根页面直接给部署页；不按 Accept 头挑客户端。
                if path in {"", "/"}:
                    return HTMLResponse(_memory_setup_html(), status_code=200)
                raise HTTPException(status_code=503, detail="memory_unreachable")
            if resp.status_code >= 500 and path in {"", "/"}:
                return HTMLResponse(_memory_setup_html(), status_code=200)
            blocked = {"content-encoding", "transfer-encoding", "connection", "content-length"}
            out = {k: v for k, v in resp.headers.items() if k.lower() not in blocked}
            content = resp.content
            ctype = str(resp.headers.get("content-type") or "")
            if path in {"", "/"} and "text/html" in ctype:
                try:
                    html = content.decode("utf-8", "replace")
                    force_dark = (
                        "<style id=\"ccp-force-dark\">:root{color-scheme:dark!important}"
                        ".mx-root{--mx-bg:#14171c!important;--mx-panel:#1b1f26!important;--mx-panel-2:#20252e!important;"
                        "--mx-line:#2b323c!important;--mx-line-soft:#242a33!important;--mx-text:#e8ebf0!important;"
                        "--mx-dim:#98a1ad!important;--mx-faint:#6f7885!important;--mx-accent:#ff7a45!important;"
                        "--mx-accent-soft:rgba(255,122,69,.14)!important;background:#14171c!important;color:#e8ebf0!important}"
                        "</style>"
                    )
                    if "</head>" in html:
                        html = html.replace("</head>", force_dark + "</head>", 1)
                    else:
                        html = force_dark + html
                    content = html.encode("utf-8")
                except Exception:
                    pass
            return Response(content=content, status_code=resp.status_code, headers=out, media_type=ctype or None)

        @app.get("/", include_in_schema=False)
        async def index() -> HTMLResponse:
            html = (settings.web_dir / "index.html").read_text(encoding="utf-8")
            asset_files = [settings.web_dir / "live.js", settings.web_dir / "config-template.js"]
            try:
                asset_mtime = max(p.stat().st_mtime for p in asset_files if p.exists())
                asset_version = "%s-%s" % (__version__, int(asset_mtime))
            except (OSError, ValueError):
                asset_version = __version__
            html = html.replace("__CCP_ASSET_VERSION__", asset_version)
            html = html.replace("__CCP_VERSION__", __version__)
            return HTMLResponse(
                html,
                headers={"cache-control": "no-store, no-cache, must-revalidate, max-age=0"},
            )

        @app.get("/app", include_in_schema=False)
        async def pop_app() -> FileResponse:
            return FileResponse(settings.web_dir / "pop.html")

        @app.get("/host", include_in_schema=False)
        async def host_harness() -> FileResponse:
            return FileResponse(settings.web_dir / "host.html")

        @app.get("/memory-eternal", include_in_schema=False)
        async def memory_eternal_page() -> RedirectResponse:
            # 直接用原版 memory-eternal UI，不维护/不改写上游页面。
            return RedirectResponse(url="/memory-eternal/", status_code=302)

        @app.get("/groups", include_in_schema=False)
        async def groups_page() -> FileResponse:
            return FileResponse(settings.web_dir / "groups.html")

        @app.get("/v160-admin", include_in_schema=False)
        async def v160_admin_page() -> FileResponse:
            return FileResponse(settings.web_dir / "v160-admin.html")

    mcp = build_mcp(lambda: app.state.ctx)
    app.state.mcp = mcp
    if settings.mcp_allowed_hosts == ["*"]:
        security = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    else:
        security = TransportSecuritySettings(allowed_hosts=list(settings.mcp_allowed_hosts))
    mcp_app = mcp.streamable_http_app(
        streamable_http_path="/",
        stateless_http=True,
        transport_security=security,
    )
    app.mount("/mcp", mcp_app)

    # P0.5：渠道调度台并回主控制面，8788 单端口提供 /channel/dispatch。
    # channel 库固定落在 CCP_DATA_DIR/channel.db，和 ccp.db 分开。
    try:
        from ..channel.mcp_server import create_app as create_channel_app

        channel_app = create_channel_app(db_path=settings.data_dir / "channel.db")
        app.state.channel_app = channel_app
        app.mount("/channel", channel_app, name="channel")
    except Exception:  # pragma: no cover - 调度台故障不拖垮值班主链路
        logger.exception("channel dispatch mount failed; /channel unavailable")
    return app
