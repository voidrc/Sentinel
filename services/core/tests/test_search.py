import asyncio
import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from sentinel.api.routes import control_search, search_status
from sentinel.core.config import SentinelConfig
from sentinel.pipeline.control import SearchController
from sentinel.storage.database import User, UserRole


async def test_search_start_pause_resume_stop(monkeypatch):
    ticks = asyncio.Queue()
    closed = asyncio.Event()

    async def pipeline(config, checkpoint, bus):
        try:
            while True:
                await checkpoint()
                ticks.put_nowait(True)
                await asyncio.sleep(0.001)
        finally:
            closed.set()

    monkeypatch.setattr("sentinel.pipeline.control.run_pipeline", pipeline)
    controller = SearchController(SentinelConfig())
    assert controller.status()["state"] == "stopped"
    assert (await controller.start())["state"] == "running"
    await asyncio.wait_for(ticks.get(), timeout=1)
    with pytest.raises(ValueError, match="already active"):
        await controller.start()
    assert (await controller.pause())["state"] == "paused"
    while not ticks.empty():
        ticks.get_nowait()
    await asyncio.sleep(0.02)
    assert ticks.empty()
    assert (await controller.resume())["state"] == "running"
    await asyncio.wait_for(ticks.get(), timeout=1)
    await controller.pause()
    assert (await asyncio.wait_for(controller.stop(), timeout=1))["state"] == "stopped"
    assert closed.is_set()
    await controller.start()
    await asyncio.wait_for(ticks.get(), timeout=1)
    await controller.stop()


async def test_search_conflicting_starts_are_serialized(monkeypatch):
    async def pipeline(config, checkpoint, bus):
        await asyncio.Event().wait()

    monkeypatch.setattr("sentinel.pipeline.control.run_pipeline", pipeline)
    controller = SearchController(SentinelConfig())
    results = await asyncio.gather(controller.start(), controller.start(), return_exceptions=True)
    assert sum(isinstance(result, ValueError) for result in results) == 1
    await controller.stop()


async def test_search_failure_is_visible_and_sanitized(monkeypatch):
    async def pipeline(config, checkpoint, bus):
        raise RuntimeError("private upstream details")

    monkeypatch.setattr("sentinel.pipeline.control.run_pipeline", pipeline)
    controller = SearchController(SentinelConfig())
    await controller.start()
    await asyncio.sleep(0)
    assert controller.state == "failed"
    assert "private upstream details" not in controller.last_error
    assert "logs" in controller.last_error
    assert (await controller.stop())["state"] == "stopped"


@pytest.mark.parametrize("action", ["pause", "resume"])
async def test_search_rejects_invalid_transitions(action):
    controller = SearchController(SentinelConfig())
    with pytest.raises(ValueError):
        await getattr(controller, action)()
    assert controller.state == "stopped"


async def test_paused_producer_waits_before_publishing(monkeypatch):
    from sentinel.discovery.generator import HandleGenerator
    from sentinel.pipeline.bus import MemoryBus
    from sentinel.pipeline.stages import stage_produce
    from sentinel.pipeline.topics import CANDIDATES, GROUP

    async def entries(_factory, _kind):
        yield "alphabot"

    monkeypatch.setattr("sentinel.api.lists.iter_entries", entries)
    generator = HandleGenerator(
        {
            "handle_list": {"enabled": True},
            "brute_force": {"enabled": False},
        },
        object(),
    )
    bus = MemoryBus()
    ready = asyncio.Event()
    task = asyncio.create_task(stage_produce(bus, generator, lambda: False, checkpoint=ready.wait))
    await asyncio.sleep(0)
    assert not task.done()
    await bus.ensure_group(CANDIDATES, GROUP)
    assert await bus.read_group(CANDIDATES, GROUP, "test", block_ms=1) == []
    ready.set()
    assert await task == 1
    assert len(await bus.read_group(CANDIDATES, GROUP, "test", block_ms=1)) == 1


@pytest.mark.parametrize("stage", ["prefilter", "resolve", "interact"])
async def test_pause_after_read_prevents_new_batch_work(stage):
    from sentinel.pipeline.stages import stage_interact, stage_prefilter, stage_resolve

    checkpoint = AsyncMock(side_effect=[None, asyncio.CancelledError()])
    bus = AsyncMock()
    bus.read_group.return_value = [("1", {"handle": "alphabot"})]
    pool = MagicMock()
    prefilter = MagicMock()
    harvester = MagicMock()
    functions = {
        "prefilter": lambda: stage_prefilter(bus, prefilter, lambda: False, checkpoint=checkpoint),
        "resolve": lambda: stage_resolve(
            bus, pool, MagicMock(), lambda: False, checkpoint=checkpoint
        ),
        "interact": lambda: stage_interact(
            bus, pool, harvester, MagicMock(), lambda: False, checkpoint=checkpoint
        ),
    }
    with pytest.raises(asyncio.CancelledError):
        await functions[stage]()
    assert checkpoint.await_count == 2
    pool.execute.assert_not_called()
    prefilter.check_stream.assert_not_called()
    harvester.harvest.assert_not_called()
    bus.ack.assert_not_awaited()


async def test_supervisor_shutdown_waits_for_worker_cleanup():
    from sentinel.pipeline.supervisor import Supervisor

    supervisor = Supervisor()
    started, closed = asyncio.Event(), asyncio.Event()

    async def worker():
        try:
            started.set()
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)
            closed.set()

    supervisor.add_stage("worker", worker)
    await started.wait()
    await supervisor.shutdown()
    assert closed.is_set()
    assert not supervisor.status()["stages"]["worker"]["running"]


async def test_pipeline_setup_failure_closes_owned_resources(monkeypatch):
    from sentinel.pipeline.runner import run_pipeline

    db = MagicMock()
    db.engine.dispose = AsyncMock()
    db.create_tables = AsyncMock()
    db.session_factory = MagicMock()
    bus = AsyncMock()
    monkeypatch.setattr("sentinel.pipeline.runner.AsyncDatabase", lambda _: db)
    monkeypatch.setattr("sentinel.pipeline.runner.build_bus", lambda *_: bus)
    monkeypatch.setattr(
        "sentinel.pipeline.runner.build_gateway_pool",
        AsyncMock(side_effect=RuntimeError("no sessions")),
    )
    with pytest.raises(RuntimeError):
        await run_pipeline(SentinelConfig())
    db.engine.dispose.assert_awaited_once()
    bus.close.assert_awaited_once()
    bus.close.reset_mock()
    with pytest.raises(RuntimeError):
        await run_pipeline(SentinelConfig(), bus=bus)
    bus.close.assert_not_awaited()


@pytest.mark.parametrize("role", [UserRole.ANALYST, UserRole.AUDITOR])
@pytest.mark.parametrize("action", ["start", "pause", "resume", "stop"])
async def test_search_controls_require_run_permissions(role, action):
    request, session = MagicMock(), AsyncMock()
    user = User(id=uuid.uuid4(), username="viewer", role=role, is_active=True)
    with pytest.raises(HTTPException) as error:
        await control_search(action, request, session, user)
    assert error.value.status_code == 403
    request.app.state.search.start.assert_not_called()


@pytest.mark.parametrize("role", [UserRole.ADMIN, UserRole.INVESTIGATOR])
@pytest.mark.parametrize("action", ["start", "pause", "resume", "stop"])
async def test_search_controls_execute(role, action):
    request, session = MagicMock(), AsyncMock()
    controller = request.app.state.search
    operation = AsyncMock(return_value={"state": "stopped"})
    setattr(controller, action, operation)
    user = User(id=uuid.uuid4(), username="operator", role=role, is_active=True)
    await control_search(action, request, session, user)
    operation.assert_awaited_once()


async def test_search_transition_conflict_returns_409():
    request, session = MagicMock(), AsyncMock()
    request.app.state.search.start = AsyncMock(side_effect=ValueError("already active"))
    user = User(id=uuid.uuid4(), username="operator", role=UserRole.ADMIN, is_active=True)
    with pytest.raises(HTTPException) as error:
        await control_search("start", request, session, user)
    assert error.value.status_code == 409


@pytest.mark.parametrize("error", [RuntimeError("connect failed"), asyncio.CancelledError()])
async def test_gateway_initialization_failure_disconnects_clients(monkeypatch, error):
    from sentinel.gateway.factory import build_gateway_pool

    client = MagicMock()
    client.disconnect = AsyncMock()
    pool = MagicMock()
    pool.add_gateway = AsyncMock(side_effect=error)
    pool.close_all = AsyncMock()
    monkeypatch.setattr("sentinel.gateway.factory.TelegramClient", lambda *_a, **_k: client)
    monkeypatch.setattr("sentinel.gateway.factory.GatewayPool", lambda _: pool)
    monkeypatch.setattr("sentinel.gateway.factory.StringSession", lambda _: MagicMock())
    with pytest.raises(type(error)):
        await build_gateway_pool(SentinelConfig(), [("database-session", 123, "test", "test")])
    client.disconnect.assert_awaited_once()
    pool.close_all.assert_awaited_once()


async def test_gateway_rejects_legacy_environment_sessions(monkeypatch):
    from sentinel.gateway.factory import build_gateway_pool

    monkeypatch.setenv("TELEGRAM_API_ID_1", "123")
    monkeypatch.setenv("TELEGRAM_API_HASH_1", "test")
    monkeypatch.setenv("TELEGRAM_SESSION_STRING_1", "test")
    with pytest.raises(RuntimeError, match="No Telegram sessions configured"):
        await build_gateway_pool(SentinelConfig())


async def test_search_status_returns_controller_state():
    request = MagicMock()
    request.app.state.search.status.return_value = {"state": "paused"}
    user = User(id=uuid.uuid4(), username="viewer", role=UserRole.ANALYST, is_active=True)
    assert (await search_status(request, user)).state == "paused"


async def test_search_mode_defaults_from_config():
    assert SearchController(SentinelConfig()).mode == "list"
    config = SentinelConfig(
        discovery={
            "generators": {
                "handle_list": {"enabled": True},
                "brute_force": {"enabled": True},
            }
        }
    )
    assert SearchController(config).mode == "both"
    config = SentinelConfig(
        discovery={
            "generators": {
                "brute_force": {"enabled": True},
            }
        }
    )
    assert SearchController(config).mode == "brute_force"


async def test_search_set_mode_updates_status_and_config():
    controller = SearchController(
        SentinelConfig(
            discovery={
                "generators": {
                    "handle_list": {"enabled": True},
                    "brute_force": {"enabled": True},
                }
            }
        )
    )
    status = await controller.set_mode("list")
    assert status["mode"] == "list"
    config = controller._config_for_mode()
    assert config.discovery.generators["handle_list"]["enabled"] is True
    assert config.discovery.generators["brute_force"]["enabled"] is False
    await controller.set_mode("brute_force")
    config = controller._config_for_mode()
    assert config.discovery.generators["handle_list"]["enabled"] is False
    assert config.discovery.generators["brute_force"]["enabled"] is True
    assert controller.config.discovery.generators["brute_force"]["enabled"] is True


async def test_search_set_mode_rejects_invalid_and_active():
    controller = SearchController(SentinelConfig())
    with pytest.raises(ValueError, match="mode must be"):
        await controller.set_mode("invalid")
    controller._task = asyncio.create_task(asyncio.Event().wait())
    with pytest.raises(ValueError, match="while a search is active"):
        await controller.set_mode("list")
    controller._task.cancel()


async def test_search_mode_persists_across_controllers():
    from sentinel.storage.database import Setting

    stored: dict = {}

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, model, key):
            return stored.get(key)

        def add(self, obj):
            if isinstance(obj, Setting):
                stored[obj.key] = obj

        async def commit(self):
            pass

    first = SearchController(SentinelConfig(), session_factory=FakeSession)
    await first.load()
    assert first.mode == "list"
    await first.set_mode("brute_force")
    assert stored["search_mode"].value == {"mode": "brute_force"}

    second = SearchController(SentinelConfig(), session_factory=FakeSession)
    await second.load()
    assert second.mode == "brute_force"


async def test_search_mode_load_failure_falls_back():
    from sqlalchemy.exc import OperationalError

    def broken_factory():
        raise OperationalError("SELECT 1", {}, Exception("db down"))

    controller = SearchController(SentinelConfig(), session_factory=broken_factory)
    await controller.load()
    assert controller.mode == "list"


async def test_search_snapshots_mode_at_start(monkeypatch):
    captured = []

    async def pipeline(config, checkpoint, bus):
        captured.append(config)
        await asyncio.Event().wait()

    monkeypatch.setattr("sentinel.pipeline.control.run_pipeline", pipeline)
    controller = SearchController(SentinelConfig())
    await controller.set_mode("list")
    await controller.start()
    controller.mode = "brute_force"
    for _ in range(50):
        if captured:
            break
        await asyncio.sleep(0.01)
    await controller.stop()
    generators = captured[0].discovery.generators
    assert generators["handle_list"]["enabled"] is True
    assert generators["brute_force"]["enabled"] is False


async def test_set_search_mode_route_maps_db_errors():
    from sentinel.api.routes import set_search_mode
    from sentinel.api.schemas import SearchModeIn
    from sqlalchemy.exc import OperationalError

    user = User(id=uuid.uuid4(), username="operator", role=UserRole.ADMIN, is_active=True)
    request, session = MagicMock(), AsyncMock()
    request.app.state.search.set_mode = AsyncMock(
        return_value={
            "state": "stopped",
            "started_at": None,
            "last_error": None,
            "mode": "list",
        }
    )
    out = await set_search_mode(SearchModeIn(mode="list"), request, session, user)
    assert out.mode == "list"

    request.app.state.search.set_mode = AsyncMock(
        side_effect=OperationalError("UPDATE", {}, Exception("db down"))
    )
    with pytest.raises(HTTPException) as error:
        await set_search_mode(SearchModeIn(mode="list"), request, session, user)
    assert error.value.status_code == 503

    analyst = User(id=uuid.uuid4(), username="a", role=UserRole.ANALYST, is_active=True)
    with pytest.raises(HTTPException) as error:
        await set_search_mode(SearchModeIn(mode="list"), request, session, analyst)
    assert error.value.status_code == 403
