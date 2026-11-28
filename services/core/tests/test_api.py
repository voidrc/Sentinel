from sentinel.api.hub import BroadcastHub, HubPublisher
from sentinel.api.schemas import LoginResponse, StatsOut, TargetOut
from sentinel.pipeline.bus import MemoryBus


class FakeWS:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[str] = []
        self.fail = fail

    async def send_text(self, data: str) -> None:
        if self.fail:
            raise RuntimeError("disconnected")
        self.sent.append(data)


async def test_hub_broadcast_and_cleanup():
    hub = BroadcastHub()
    ws1, ws2, dead = FakeWS(), FakeWS(), FakeWS(fail=True)
    await hub.connect(ws1)
    await hub.connect(ws2)
    await hub.connect(dead)
    sent = await hub.broadcast("hello")
    assert sent == 2
    assert ws1.sent == ["hello"]
    assert hub.count == 2  # dead socket dropped


async def test_login_start_cleanup_supports_both_disconnect_return_types(monkeypatch):
    from unittest.mock import AsyncMock, MagicMock

    import pytest
    from fastapi import HTTPException
    from sentinel.api.sessions import LoginStart, login_start

    for disconnect in (MagicMock(return_value=None), AsyncMock()):
        client = MagicMock()
        client.connect = AsyncMock(side_effect=RuntimeError("connection failed"))
        client.disconnect = disconnect
        monkeypatch.setattr("sentinel.api.sessions.TelegramClient", MagicMock(return_value=client))
        body = LoginStart(label="test", api_id=123, api_hash="test", phone="12345")
        with pytest.raises(HTTPException) as error:
            await login_start(body, MagicMock())
        assert error.value.status_code == 400
        disconnect.assert_called_once()
        if isinstance(disconnect, AsyncMock):
            disconnect.assert_awaited_once()


async def test_hub_disconnect():
    hub = BroadcastHub()
    ws = FakeWS()
    await hub.connect(ws)
    await hub.disconnect(ws)
    assert await hub.broadcast("x") == 0


async def test_hub_publisher_forwards_stream_events():
    bus = MemoryBus()
    hub = BroadcastHub()
    ws = FakeWS()
    await hub.connect(ws)

    pub = HubPublisher(bus, hub, "sentinel:interactions")
    await pub.start()
    await bus.publish("sentinel:interactions", {"handle": "x", "kind": "harvest"})
    import asyncio

    for _ in range(50):
        if ws.sent:
            break
        await asyncio.sleep(0.02)
    await pub.stop()
    assert ws.sent
    assert '"handle": "x"' in ws.sent[0]


async def test_startup_provisions_configured_admin(monkeypatch, tmp_path):
    from unittest.mock import AsyncMock, MagicMock

    from sentinel.api.app import create_app
    from sentinel.core.config import SentinelConfig

    bootstrap = AsyncMock(return_value=None)
    monkeypatch.setattr("sentinel.api.app.bootstrap_admin", bootstrap)
    monkeypatch.setattr("sentinel.api.app.load_master_key", lambda: "test-key")
    db = MagicMock()
    session = AsyncMock()
    db.session.return_value.__aenter__ = AsyncMock(return_value=session)
    db.session.return_value.__aexit__ = AsyncMock(return_value=False)
    db.engine.dispose = AsyncMock()
    db.session_factory = None
    config = SentinelConfig(
        admin_username="configured-admin",
        admin_password="configured-password",
        media={"path": str(tmp_path)},
    )
    app = create_app(config, db=db)
    async with app.router.lifespan_context(app):
        bootstrap.assert_awaited_once_with(session, "configured-admin", "configured-password")
        session.commit.assert_awaited_once()
    db.engine.dispose.assert_awaited_once()


async def test_startup_without_credentials_skips_bootstrap(monkeypatch, tmp_path):
    from unittest.mock import AsyncMock, MagicMock

    from sentinel.api.app import create_app
    from sentinel.core.config import SentinelConfig

    bootstrap = AsyncMock()
    monkeypatch.setattr("sentinel.api.app.bootstrap_admin", bootstrap)
    monkeypatch.setattr("sentinel.api.app.load_master_key", lambda: "test-key")
    db = MagicMock()
    db.engine.dispose = AsyncMock()
    db.session_factory = None
    app = create_app(SentinelConfig(media={"path": str(tmp_path)}), db=db)
    async with app.router.lifespan_context(app):
        bootstrap.assert_not_awaited()


def test_schemas():
    out = StatsOut(targets=1, suspects=0, runs=3)
    assert out.targets == 1
    t = TargetOut(
        id="id",
        handle="h",
        tg_id=None,
        username=None,
        display_name=None,
        bio=None,
        status="suspected",
        score=0.7,
        band="high",
    )
    assert t.score == 0.7
    r = LoginResponse(token="t", username="u", role="admin")
    assert r.expires_at is None
