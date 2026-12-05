"""QQ 原生表情目录：解析、收藏刷新、发送 segment。"""
from __future__ import annotations

import asyncio
from pathlib import Path

from ccp.db import Database
from ccp.services.native_faces import NativeFaceStore, emoji_intent, inventory_intent, show_favorite_intent
from ccp.writer import Writer

SCHEMA = Path(__file__).resolve().parents[1] / "schema"


async def _service(tmp_path: Path):
    db = Database(tmp_path / "native.db", SCHEMA)
    await asyncio.to_thread(db.migrate)
    writer = Writer(db)
    await writer.start()
    return NativeFaceStore(db, writer), db, writer


def test_emoji_intent():
    assert emoji_intent("来个表情")
    assert emoji_intent("发个表情包")
    assert emoji_intent("别的？")
    assert emoji_intent("换一个")
    assert not emoji_intent("这个表情包怎么用")
    assert not emoji_intent("Rust 生命周期")
    assert inventory_intent("你收藏了什么")
    assert inventory_intent("表情库存")
    assert show_favorite_intent("发收藏看看")
    assert not inventory_intent("Rust 生命周期")


async def test_capture_face_and_mface(tmp_path):
    service, db, writer = await _service(tmp_path)
    try:
        bot = {"id": "b1", "config": {"uin": "10001"}}
        payload = {
            "self_id": "10001",
            "text": "哈哈[CQ:face,id=14] [CQ:mface,emoji_id=e1,emoji_package_id=p1,key=k1,summary=笑]",
        }
        count = await service.capture(bot, payload)
        assert count == 2
        rows = await service.list("b1")
        assert {row["kind"] for row in rows} == {"face", "mface"}
        face = next(row for row in rows if row["kind"] == "face")
        assert face["face_id"] == "14"
        seg = service.segment(face)
        assert seg == {"type": "face", "data": {"id": "14"}}
        mface = next(row for row in rows if row["kind"] == "mface")
        assert service.segment(mface)["data"]["emoji_id"] == "e1"
    finally:
        await writer.stop()


async def test_refresh_favorites_maps_napcat_fields(tmp_path):
    service, _db, writer = await _service(tmp_path)
    try:
        class Adapter:
            async def invoke(self, action, bot, args, *, command_id=None):
                assert action == "fetch_custom_face_detail"
                return {
                    "data": [
                        {"md5": "e2", "epId": "p2", "resId": "k2", "desc": "无语"},
                        {"md5": "e3", "epId": "p3", "resId": "k3", "desc": "笑"},
                    ]
                }

        result = await service.refresh_favorites({"id": "b1", "config": {"uin": "10001"}}, Adapter())
        assert result == {"ok": True, "saved": 2, "total": 2}
        rows = await service.list("b1", kind="favorite")
        assert len(rows) == 2
        assert service.segment(rows[0])["type"] == "mface"
    finally:
        await writer.stop()



async def test_pick_seeds_builtin_faces(tmp_path):
    service, _db, writer = await _service(tmp_path)
    try:
        picked = await service.pick("bot-empty", prefer="face")
        assert picked is not None
        assert picked["kind"] == "face"
        assert picked["source"] == "builtin"
        assert service.segment(picked)["type"] == "face"
    finally:
        await writer.stop()



def test_imitate_intent_and_media_segment():
    from ccp.services.native_faces import imitate_intent

    assert imitate_intent("你不是说会模仿吗")
    assert imitate_intent("学一下这个表情")
    assert not imitate_intent("Rust 生命周期")


async def test_pick_image_segment(tmp_path):
    service, db, writer = await _service(tmp_path)
    try:
        await writer.sql(
            "INSERT INTO native_media (bot_id,account_id,sha256,file_path,summary,source,last_seen)"
            " VALUES ('b1','10001','abc','C:/tmp/x.png','动画表情','message',123)",
        )
        item = await service.pick_image("b1")
        assert item and service.segment(item) == {"type": "image", "data": {"file": "C:/tmp/x.png"}}
    finally:
        await writer.stop()



async def test_pick_image_prefers_same_session(tmp_path):
    service, _db, writer = await _service(tmp_path)
    try:
        for sha, sid, uid, path in (
            ("a", "qq:private:1", "1", "C:/tmp/a.gif"),
            ("b", "qq:private:2", "2", "C:/tmp/b.gif"),
        ):
            await writer.sql(
                "INSERT INTO native_media (bot_id,account_id,session_id,user_id,sha256,file_path,summary,source,last_seen)"
                " VALUES ('b1','10001',?,?,?,?,'','message',?)",
                [sid, uid, sha, path, 123],
            )
        item = await service.pick_image("b1", session_id="qq:private:2", user_id="2")
        assert item and item["file_path"] == "C:/tmp/b.gif"
    finally:
        await writer.stop()



async def test_search_and_feedback_auto_favorite(tmp_path):
    service, _db, writer = await _service(tmp_path)
    try:
        bot = {"id": "b1", "config": {"uin": "10001"}}
        await service.ensure_defaults("b1")
        hits = await service.search("b1", "无语")
        assert hits and hits[0]["kind"] == "face"
        gif = tmp_path / "x.gif"
        gif.write_bytes(b"GIF89a" + b"0" * 20)
        await writer.sql(
            "INSERT INTO native_media (bot_id,account_id,sha256,file_path,summary,source,last_seen)"
            " VALUES (?,?,?,?,?,?,?)",
            ["b1", "10001", "sha", str(gif), "动图", "message", 123],
        )
        media = (await service.list_media("b1"))[0]
        class Adapter:
            def __init__(self): self.calls = []
            async def invoke(self, action, bot, args, *, command_id=None):
                self.calls.append((action, args))
                return {"ok": True}
        adapter = Adapter()
        await service.record_sent("b1", "qq:private:1", "1", "image", str(media["id"]), "发个动图")
        result = await service.feedback_on_text(bot, "qq:private:1", "哈哈可爱", adapter)
        assert result["feedback"] == "positive"
        assert result["auto_favorited"] is True
        assert adapter.calls and adapter.calls[0][0] == "add_custom_face"
    finally:
        await writer.stop()
