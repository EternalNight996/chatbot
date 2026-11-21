import asyncio
import json

from ccp.services import onebot_sync


class FakeDB:
    def __init__(self, rows):
        self.rows = rows

    async def query(self, sql, params=None):
        return self.rows


class FakeBots:
    def __init__(self):
        self.patch = None

    async def update(self, bot_id, patch):
        self.patch = patch
        return {"id": bot_id, **patch}


def test_sync_does_not_overwrite_explicit_group_whitelist(monkeypatch):
    row = {
        "id": "bot_1",
        "name": "值班小舟",
        "config": json.dumps({"self_id": "2147314156", "groups": [111], "auto": False}),
    }

    async def fake_call(client, base, action, token):
        if action == "get_login_info":
            return {"user_id": 2147314156, "nickname": "小梦"}
        if action == "get_group_list":
            return [{"group_id": 222, "group_name": "发现群"}]
        return None

    monkeypatch.setattr(onebot_sync, "_call", fake_call)
    bots = FakeBots()
    asyncio.run(onebot_sync.sync_account(
        db=FakeDB([row]), bots=bots, base_url="http://127.0.0.1:3000", token=""
    ))
    cfg = bots.patch["config"]
    assert cfg["groups"] == [111]
    assert cfg["discovered_groups"] == [222]
    assert cfg["group_names"] == {"222": "发现群"}


def test_new_bot_starts_with_empty_whitelist(monkeypatch):
    async def fake_call(client, base, action, token):
        if action == "get_login_info":
            return {"user_id": 2147314156, "nickname": "小梦"}
        if action == "get_group_list":
            return [{"group_id": 222, "group_name": "发现群"}]
        return None

    class CreateBots(FakeBots):
        async def create(self, **kwargs):
            self.patch = kwargs
            return {"id": "new"}

    monkeypatch.setattr(onebot_sync, "_call", fake_call)
    bots = CreateBots()
    asyncio.run(onebot_sync.sync_account(
        db=FakeDB([]), bots=bots, base_url="http://127.0.0.1:3000", token=""
    ))
    cfg = bots.patch["config"]
    assert cfg["groups"] == []
    assert cfg["discovered_groups"] == [222]
