"""QQ 原生表情目录：经典 face、mface、收藏表情。

只存协议层标识，不下载或复制 QQ 自带素材。
"""
from __future__ import annotations

import hashlib
import html
import json
import logging
import random
import re
import time
from pathlib import Path
from urllib.parse import unquote
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_CQ_RE = re.compile(r"\[CQ:([a-zA-Z0-9_]+)((?:,[^\]]*)?)\]")
_CQ_FIELD_RE = re.compile(r",([a-zA-Z0-9_]+)=([^,\]]*)")
FACE_TAGS: dict[str, tuple[str, ...]] = {
    "14": ("微笑", "开心", "友好"),
    "13": ("呲牙", "开心", "笑"),
    "179": ("捂脸", "无语", "尴尬"),
    "178": ("斜眼笑", "看戏", "阴阳"),
    "182": ("笑哭", "好笑", "绷不住"),
    "180": ("奸笑", "坏笑", "得意"),
    "21": ("可爱", "卖萌", "喜欢"),
    "66": ("爱心", "喜欢", "爱"),
    "63": ("玫瑰", "送花", "喜欢"),
    "99": ("挥手", "再见", "打招呼"),
}

DEFAULT_FACES: tuple[tuple[str, str], ...] = (
    ("14", "微笑"),
    ("13", "呲牙"),
    ("179", "捂脸"),
    ("178", "斜眼笑"),
    ("182", "笑哭"),
    ("180", "奸笑"),
    ("21", "可爱"),
    ("66", "爱心"),
    ("63", "玫瑰"),
    ("99", "挥手"),
)

_EMOJI_INTENT_RE = re.compile(
    r"(?:来|发|整|甩|丢|扔)(?:个|一个|几个|点)?\s*.{0,8}(?:表情|表情包|贴图|动图|gif|GIF)|"
    r"(?:表情|表情包|贴图|动图)\s*(?:呢|拿来|发来|有没有|还有没|多吗)|"
    r"斗图|比图|表情大战|给我配个图|配张图|来张图|"
    r"^(?:表情|表情包|别的|换一[个张]|再来一[个张]|还有吗|其他|不是这个|不要这个|发张图)\s*[？?]?$"
)


_IMITATE_RE = re.compile(r"模仿|学一下|学我|发回来|复读|这个表情")

STICKER_TRIGGER_RULES = """【表情/贴图触发规则】
只有这些情况才考虑发一张表情，不要每句都发：
1. 用户明确要“表情/表情包/来一张/换个/还有吗/斗图/来张图”；
2. 用户让你模仿他刚发的表情图，或问“你会不会这个”；
3. 用户在问收藏表情、GIF、表情商城、收藏夹里有什么；
4. 对话明显需要一次情绪回应（无语/破防/绷不住/裂开/抓狂/好尬/可爱/想哭/羡慕/笑死），
   且发一张不会打断正事。
用户要“用声音说/语音回”时优先出语音，不要同时塞表情。
普通技术问题、争论、长解释、连续追问时不发；一条回复最多一张，不刷屏。
看到用户发图或 @ 了别人时，先用图和被 @ 的人的群昵称/记忆理解上下文，不要让用户再发一次。
不知道库存就说不知道，不要编“我只有一张”“我去网上找”。
需要配图时，在回复最后单独写一行 [[sticker:关键词]]；不需要就不要写。"""


def emoji_intent(text: str) -> bool:
    return bool(_EMOJI_INTENT_RE.search(str(text or "").strip()))


def imitate_intent(text: str) -> bool:
    return bool(_IMITATE_RE.search(str(text or "").strip()))


_INVENTORY_RE = re.compile(
    r"收藏了什么|收藏的什么|有什么收藏|库存|表情库|有多少表情|几个表情|什么表情包|"
    r"收藏夹|表情多吗|都有啥表情|都收了什么图"
)
_SHOW_FAVORITE_RE = re.compile(
    r"发收藏|看看收藏|发来看看|发几个|展示一下|看看表情库|"
    r"发给我看看|发我看看|给我看看|发一下|发出来|发给我|看看|"
    r"来几张|来点图|有什么好玩的|晒晒收藏"
)


def inventory_intent(text: str) -> bool:
    return bool(_INVENTORY_RE.search(str(text or "").strip()))


def show_favorite_intent(text: str) -> bool:
    return bool(_SHOW_FAVORITE_RE.search(str(text or "").strip()))


_EMOTION_RE = re.compile(
    r"无语|离谱|烦|累|崩溃|难受|难过|开心|高兴|笑死|哈哈|生气|火大|"
    r"委屈|尴尬|震惊|绝了|服了|麻了|精彩|好家伙|"
    r"破防|绷不住|笑不活|裂开|抓狂|心态崩|emo|汗|尬住|好尬|"
    r"羡慕|酸了|想哭|呜呜|好惨|可怜|无语子|离谱子|"
    r"可爱|好萌|卖萌|撒娇|抱抱|摸摸|亲亲|比心|撒花|鼓掌|牛逼|牛啊|厉害了"
)


def emotion_intent(text: str) -> str:
    match = _EMOTION_RE.search(str(text or "").strip())
    return match.group(0) if match else ""


def _cq_fields(raw: str) -> dict[str, str]:
    return {
        str(k).strip(): html.unescape(str(v)).strip()
        for k, v in _CQ_FIELD_RE.findall(raw or "")
    }


class NativeFaceStore:
    def __init__(self, db, writer, data_dir: str | Path = "") -> None:
        self._db = db
        self._writer = writer
        self.data_dir = Path(data_dir) if str(data_dir or "").strip() else Path(".")

    @staticmethod
    def _account_id(bot: dict, payload: dict | None = None) -> str:
        cfg = (bot or {}).get("config") or {}
        return str(
            cfg.get("uin")
            or cfg.get("self_id")
            or (payload or {}).get("self_id")
            or ""
        ).strip()

    async def _upsert(
        self,
        *,
        bot_id: str,
        account_id: str,
        kind: str,
        face_id: str = "",
        emoji_id: str = "",
        package_id: str = "",
        key: str = "",
        summary: str = "",
        source: str = "",
        raw: dict | None = None,
    ) -> None:
        if not bot_id:
            return
        await self._writer.sql(
            """
            INSERT INTO native_faces
              (bot_id, account_id, kind, face_id, emoji_id, package_id, key, summary, source, last_seen, usable, raw_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            ON CONFLICT(bot_id, account_id, kind, face_id, emoji_id, package_id) DO UPDATE SET
              key = excluded.key,
              summary = excluded.summary,
              source = excluded.source,
              last_seen = excluded.last_seen,
              usable = 1,
              raw_json = excluded.raw_json
            """,
            [
                str(bot_id),
                str(account_id or ""),
                kind,
                str(face_id or ""),
                str(emoji_id or ""),
                str(package_id or ""),
                str(key or ""),
                str(summary or "")[:80],
                str(source or kind),
                int(time.time() * 1000),
                json.dumps(raw or {}, ensure_ascii=False),
            ],
        )

    async def _store_image(
        self,
        bot_id: str,
        account_id: str,
        url: str,
        summary: str,
        source: str,
        *,
        session_id: str = "",
        user_id: str = "",
    ) -> bool:
        media_dir = self.data_dir / "native_media"
        try:
            media_dir.mkdir(parents=True, exist_ok=True)
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
                response = await client.get(url)
            response.raise_for_status()
            content = response.content
            if not content or len(content) > 5 * 1024 * 1024:
                return False
            digest = hashlib.sha256(content).hexdigest()
            suffix = ".gif" if content[:6] in {b"GIF87a", b"GIF89a"} else ".png"
            path = media_dir / (digest + suffix)
            if not path.exists():
                path.write_bytes(content)
            await self._writer.sql(
                """
                INSERT INTO native_media
                  (bot_id, account_id, sha256, file_path, summary, source, last_seen, session_id, user_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(bot_id, account_id, sha256) DO UPDATE SET
                  file_path = excluded.file_path, summary = excluded.summary,
                  source = excluded.source, last_seen = excluded.last_seen,
                  session_id = excluded.session_id, user_id = excluded.user_id
                """,
                [
                    bot_id, account_id, digest, str(path), summary[:80], source,
                    int(time.time() * 1000), str(session_id or ""), str(user_id or ""),
                ],
            )
            return True
        except Exception:
            logger.debug("native media download failed", exc_info=True)
            return False

    async def capture(
        self,
        bot: dict,
        payload: dict,
        *,
        session_id: str = "",
        user_id: str = "",
    ) -> int:
        """从入站 CQ 文本里保存 face/mface，供之后复用。"""
        text = str((payload or {}).get("text") or "")
        account_id = self._account_id(bot, payload)
        bot_id = str((bot or {}).get("id") or "")
        # QQ 客户端有时把本地表情图包成 <img src="file:///...">，不是 CQ 码。
        html_images = re.findall(r'<img[^>]+src=["\']([^"\']+)["\']', text, flags=re.I)
        if html_images and "[CQ:" not in text:
            count = 0
            for src in html_images:
                raw_path = unquote(src)
                if raw_path.startswith("file:///"):
                    raw_path = raw_path[8:]
                elif raw_path.startswith("file://"):
                    raw_path = raw_path[7:]
                path = Path(raw_path)
                if not path.exists() or not path.is_file():
                    continue
                try:
                    content = path.read_bytes()
                except OSError:
                    continue
                if not content or len(content) > 5 * 1024 * 1024:
                    continue
                digest = hashlib.sha256(content).hexdigest()
                suffix = ".gif" if content[:6] in {b"GIF87a", b"GIF89a"} else path.suffix.lower() or ".png"
                media_dir = self.data_dir / "native_media"
                media_dir.mkdir(parents=True, exist_ok=True)
                saved = media_dir / (digest + suffix)
                if not saved.exists():
                    saved.write_bytes(content)
                await self._writer.sql(
                    "INSERT INTO native_media"
                    " (bot_id,account_id,sha256,file_path,summary,source,last_seen,session_id,user_id)"
                    " VALUES (?,?,?,?,?,?,?,?,?)"
                    " ON CONFLICT(bot_id,account_id,sha256) DO UPDATE SET"
                    " file_path=excluded.file_path,summary=excluded.summary,source=excluded.source,"
                    " last_seen=excluded.last_seen,session_id=excluded.session_id,user_id=excluded.user_id",
                    [bot_id, account_id, digest, str(saved), "本地图片", "message",
                     int(time.time() * 1000), str(session_id or ""), str(user_id or "")],
                )
                count += 1
            return count
        if "[CQ:" not in text:
            return 0
        bot_id = str((bot or {}).get("id") or "")
        count = 0
        for kind, raw in _CQ_RE.findall(text):
            fields = _cq_fields(raw)
            if kind == "face" and fields.get("id"):
                await self._upsert(
                    bot_id=bot_id,
                    account_id=account_id,
                    kind="face",
                    face_id=fields.get("id") or "",
                    summary=fields.get("raw") or "",
                    source="message",
                    raw=fields,
                )
                count += 1
            elif kind in {"mface", "image"} and fields.get("emoji_id"):
                await self._upsert(
                    bot_id=bot_id,
                    account_id=account_id,
                    kind="mface",
                    emoji_id=fields.get("emoji_id") or "",
                    package_id=fields.get("emoji_package_id") or fields.get("package_id") or "",
                    key=fields.get("key") or "",
                    summary=fields.get("summary") or "",
                    source="message",
                    raw=fields,
                )
                count += 1
            elif kind == "image":
                url = fields.get("url") or ""
                if url and await self._store_image(
                    bot_id, account_id, url,
                    fields.get("summary") or "", "message",
                    session_id=session_id, user_id=user_id,
                ):
                    count += 1
        return count

    async def list(self, bot_id: str, *, kind: str = "", limit: int = 200) -> list[dict]:
        limit = max(1, min(int(limit or 200), 500))
        if kind:
            rows = await self._db.query(
                "SELECT * FROM native_faces WHERE bot_id = ? AND kind = ?"
                " ORDER BY last_seen DESC LIMIT ?",
                [str(bot_id), str(kind), limit],
            )
        else:
            rows = await self._db.query(
                "SELECT * FROM native_faces WHERE bot_id = ?"
                " ORDER BY kind, last_seen DESC LIMIT ?",
                [str(bot_id), limit],
            )
        return rows

    async def ensure_defaults(self, bot_id: str) -> None:
        """没有历史表情时，先放一组经典 QQ 表情，保证“来个表情”能发。"""
        if not str(bot_id or ""):
            return
        existing = await self._db.query_one(
            "SELECT id FROM native_faces WHERE bot_id = ? LIMIT 1", [str(bot_id)]
        )
        if existing is not None:
            return
        for face_id, summary in DEFAULT_FACES:
            await self._upsert(
                bot_id=str(bot_id),
                account_id="",
                kind="face",
                face_id=face_id,
                summary=summary,
                source="builtin",
                raw={"face_id": face_id, "summary": summary},
            )

    async def pick_image(self, bot_id: str, *, session_id: str = "", user_id: str = "") -> dict | None:
        rows = await self._db.query(
            "SELECT * FROM native_media WHERE bot_id = ? ORDER BY last_seen DESC LIMIT 80",
            [str(bot_id)],
        )
        if not rows:
            return None
        # 只模仿“这个用户在这个会话里”最近发的那张，避免拿别人的图。
        exact = [
            row for row in rows
            if (user_id and str(row.get("user_id") or "") == str(user_id))
            or (session_id and str(row.get("session_id") or "") == str(session_id))
        ]
        row = (exact or rows)[0]
        item = dict(row)
        item["kind"] = "image"
        return item

    async def pick(self, bot_id: str, *, prefer: str = "face", exclude: set[str] | None = None) -> dict | None:
        await self.ensure_defaults(bot_id)
        rows = await self.list(bot_id, limit=200)
        if not rows:
            return None
        excluded = {str(item) for item in (exclude or set())}
        preferred = [
            row for row in rows
            if row.get("kind") == prefer and row.get("usable") and str(row.get("id")) not in excluded
        ]
        pool = preferred or [
            row for row in rows if row.get("usable") and str(row.get("id")) not in excluded
        ]
        if not pool:
            pool = [row for row in rows if row.get("usable")]
        return random.choice(pool) if pool else None

    @staticmethod
    def segment(face: dict) -> dict | None:
        if not isinstance(face, dict):
            return None
        kind = str(face.get("kind") or "")
        if kind == "image" and str(face.get("file_path") or ""):
            return {"type": "image", "data": {"file": str(face["file_path"])}}
        if kind == "favorite":
            # 很多 SnowCat 版本不支持 send_custom_face，且收藏本地文件
            # isExist=false 时 mface 会 -13100；用 QQ 收藏的 CDN url 发图最稳。
            raw = face.get("raw_json") or face.get("raw") or {}
            if isinstance(raw, str):
                try:
                    raw = json.loads(raw)
                except (ValueError, TypeError):
                    raw = {}
            url = str(raw.get("url") or raw.get("thumbUrl") or "")
            if url:
                return {"type": "image", "data": {"file": url}}
        if kind == "face" and str(face.get("face_id") or ""):
            return {"type": "face", "data": {"id": str(face["face_id"])}}
        if kind in {"mface", "favorite"} and str(face.get("emoji_id") or ""):
            return {
                "type": "mface",
                "data": {
                    "emoji_id": str(face.get("emoji_id") or ""),
                    "emoji_package_id": str(face.get("package_id") or face.get("emoji_package_id") or ""),
                    "key": str(face.get("key") or ""),
                    "summary": str(face.get("summary") or ""),
                },
            }
        return None

    async def search(self, bot_id: str, query: str, *, limit: int = 5) -> list[dict]:
        """本地关键词/情绪搜索：先收藏，再经典，再 GIF/图片。"""
        q = str(query or "").strip().lower()
        if not q:
            return []
        rows = await self.list(bot_id, limit=500)
        media = await self.list_media(bot_id, limit=200)
        scored: list[tuple[int, dict]] = []
        for row in rows:
            kind = str(row.get("kind") or "")
            summary = str(row.get("summary") or "")
            face_id = str(row.get("face_id") or "")
            tags = list(FACE_TAGS.get(face_id, ())) + ([kind] if kind else [])
            hay = (summary + " " + " ".join(tags)).lower()
            score = 0
            if kind == "favorite" and any(x in q for x in ("收藏", "表情包", "库存")):
                score = 4
            if q in hay:
                score = max(score, 5)
            for token in re.split(r"[\s，,。？?]+", q):
                if token and token in hay:
                    score = max(score, 3)
            if score:
                scored.append((score, row))
        for row in media:
            hay = (str(row.get("summary") or "") + " " + str(row.get("file_path") or "")).lower()
            score = 0
            if any(x in q for x in ("gif", "动图", "动图表情")) and ".gif" in hay:
                score = 4
            if q in hay:
                score = max(score, 5)
            for token in re.split(r"[\s，,。？?]+", q):
                if token and token in hay:
                    score = max(score, 3)
            if score:
                item = dict(row)
                item["kind"] = "image"
                scored.append((score, item))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        out: list[dict] = []
        seen: set[str] = set()
        for _score, row in scored:
            key = str(row.get("id") or "") + ":" + str(row.get("kind") or "")
            if key in seen:
                continue
            seen.add(key)
            out.append(row)
            if len(out) >= max(1, int(limit or 5)):
                break
        return out

    async def list_media(self, bot_id: str, *, limit: int = 100) -> list[dict]:
        return await self._db.query(
            "SELECT * FROM native_media WHERE bot_id = ? ORDER BY last_seen DESC LIMIT ?",
            [str(bot_id), max(1, min(int(limit or 100), 500))],
        )

    async def delete_media(self, bot_id: str, media_id: int) -> bool:
        row = await self._db.query_one(
            "SELECT * FROM native_media WHERE id = ? AND bot_id = ?",
            [int(media_id), str(bot_id)],
        )
        if not row:
            return False
        await self._writer.sql("DELETE FROM native_media WHERE id = ? AND bot_id = ?", [int(media_id), str(bot_id)])
        path = Path(str(row.get("file_path") or ""))
        try:
            if path.exists() and path.is_file():
                path.unlink()
        except OSError:
            logger.debug("native media file delete failed", exc_info=True)
        return True

    async def record_sent(self, bot_id: str, session_id: str, user_id: str, kind: str, ref_id: str, query: str = "") -> None:
        await self._writer.sql(
            "INSERT INTO sticker_feedback (bot_id,session_id,user_id,kind,ref_id,query,created_at)"
            " VALUES (?,?,?,?,?,?,?)",
            [str(bot_id), str(session_id), str(user_id), str(kind), str(ref_id), str(query)[:120], int(time.time() * 1000)],
        )

    async def feedback_on_text(self, bot: dict, session_id: str, text: str, adapter) -> dict:
        """看用户对上一张表情的反应；正反馈尝试加入收藏。"""
        content = str(text or "").strip()
        if not content:
            return {}
        row = await self._db.query_one(
            "SELECT * FROM sticker_feedback WHERE bot_id = ? AND session_id = ? AND feedback = ''"
            " ORDER BY id DESC LIMIT 1",
            [str(bot.get("id") or ""), str(session_id)],
        )
        if not row:
            return {}
        if int(time.time() * 1000) - int(row.get("created_at") or 0) > 10 * 60 * 1000:
            return {}
        positive = re.search(r"哈哈|可爱|好笑|不错|喜欢|这个好|牛逼|666|再来|谢谢|笑死", content)
        negative = re.search(r"不好|难看|别发|不要|丑|恶心|发错", content)
        feedback = "positive" if positive else ("negative" if negative else "")
        if not feedback:
            return {}
        await self._writer.sql(
            "UPDATE sticker_feedback SET feedback = ?, feedback_at = ? WHERE id = ?",
            [feedback, int(time.time() * 1000), int(row["id"])],
        )
        result = {"feedback": feedback, "kind": row.get("kind"), "ref_id": row.get("ref_id")}
        if feedback != "positive":
            return result
        if str(row.get("kind") or "") != "image":
            return result
        media = await self._db.query_one(
            "SELECT * FROM native_media WHERE id = ? AND bot_id = ?",
            [int(row.get("ref_id") or 0), str(bot.get("id") or "")],
        )
        if not media or adapter is None:
            return result
        path = str(media.get("file_path") or "")
        if not path or not Path(path).exists():
            return result
        try:
            await adapter.invoke("add_custom_face", bot, {"file": path}, command_id=None)
            result["auto_favorited"] = True
        except Exception:
            logger.info("auto favorite failed", exc_info=True)
            result["auto_favorited"] = False
        return result

    async def inventory(self, bot_id: str) -> dict:
        faces = await self.list(bot_id, kind="favorite", limit=500)
        media = await self.list_media(bot_id, limit=500)
        classics = await self.list(bot_id, kind="face", limit=500)
        return {
            "favorites": len(faces),
            "media": len(media),
            "classic": len(classics),
            "favorite_summaries": [str(x.get("summary") or "") for x in faces[:6]],
        }

    async def refresh_favorites(self, bot: dict, adapter) -> dict:
        """调用 NapCat/SnowCat 的收藏表情动作，映射到 mface 字段。"""
        if adapter is None:
            return {"ok": False, "error": "adapter_missing"}
        try:
            result = await adapter.invoke(
                "fetch_custom_face_detail",
                bot,
                {"count": 200},
                command_id=None,
            )
        except Exception as exc:
            return {"ok": False, "error": type(exc).__name__, "message": str(exc)[:200]}
        data = result.get("data") if isinstance(result, dict) else result
        if isinstance(data, dict):
            data = data.get("list") or data.get("faces") or data.get("items") or []
        if not isinstance(data, list):
            return {"ok": False, "error": "bad_response"}
        account_id = self._account_id(bot)
        saved = 0
        for item in data:
            if not isinstance(item, dict):
                continue
            emoji_id = str(item.get("md5") or item.get("emoji_id") or "")
            package_id = str(item.get("epId") or item.get("emoji_package_id") or item.get("package_id") or "")
            key = str(item.get("resId") or item.get("key") or "")
            summary = str(item.get("desc") or item.get("summary") or "")
            if not emoji_id:
                continue
            await self._upsert(
                bot_id=str(bot.get("id") or ""),
                account_id=account_id,
                kind="favorite",
                emoji_id=emoji_id,
                package_id=package_id,
                key=key,
                summary=summary,
                source="favorites",
                raw=item,
            )
            saved += 1
        return {"ok": True, "saved": saved, "total": len(data)}
