import asyncio
from types import SimpleNamespace

from ccp.api.routes import delete_bot, gateway_start


class FakeBots:
    async def get(self, bot_id):
        return {"id": bot_id}

    async def delete(self, bot_id):
        self.deleted = bot_id

    async def count_dream(self):
        return 0


class FakeGateway:
    def __init__(self, started=True, running=True):
        self.started = started
        self.running = running
        self.stop_calls = 0
        self.start_calls = 0

    async def stop(self):
        self.stop_calls += 1
        self.running = False

    async def start(self, wait=True):
        self.start_calls += 1
        self.running = True
        self.started = True
        return True

    def status(self):
        return {"running": self.running, "ready": self.running, "pid": 1234}


def request_for(ctx):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(ctx=ctx)))


def test_delete_bot_does_not_stop_gateway():
    gateway = FakeGateway()
    ctx = SimpleNamespace(bots=FakeBots(), gateway=gateway)
    result = asyncio.run(delete_bot(request_for(ctx), "bot_x"))
    assert result["gateway_stopped"] is False
    assert gateway.stop_calls == 0


def test_gateway_start_noop_when_already_running():
    gateway = FakeGateway()
    ctx = SimpleNamespace(gateway=gateway)
    result = asyncio.run(gateway_start(request_for(ctx)))
    assert result["already_running"] is True
    assert gateway.start_calls == 0


def test_gateway_start_launches_stopped_gateway():
    gateway = FakeGateway(started=False, running=False)
    ctx = SimpleNamespace(gateway=gateway)
    result = asyncio.run(gateway_start(request_for(ctx)))
    assert gateway.start_calls == 1
    assert result["started"] is True
    assert result["ready"] is True
