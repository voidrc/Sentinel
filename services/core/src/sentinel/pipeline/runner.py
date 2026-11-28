"""Pipeline orchestrator: wires bus, gateway pool, and stage workers."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from functools import partial
from typing import Any

import structlog

from sentinel.core.config import SentinelConfig
from sentinel.discovery.generator import HandleGenerator
from sentinel.discovery.prefilter import ExistencePrefilter
from sentinel.gateway.factory import build_gateway_pool
from sentinel.harvester.interaction import BotHarvester
from sentinel.pipeline.bus import StreamBus, build_bus
from sentinel.pipeline.stages import (
    stage_interact,
    stage_prefilter,
    stage_produce,
    stage_resolve,
)
from sentinel.pipeline.supervisor import Supervisor
from sentinel.storage.database import AsyncDatabase

logger = structlog.get_logger()


async def _db_sessions(db: AsyncDatabase) -> list[tuple[str, int, str, str]]:
    """Load enabled DB-managed sessions (secrets decrypted in memory only)."""
    try:
        from sqlalchemy import select

        from sentinel.crypto.envelope import Envelope, EnvelopeError, load_master_key
        from sentinel.storage.database import (
            TelegramApp,
            TgSession,
            TgSessionStatus,
        )

        envelope = Envelope(load_master_key())
        async with db.session_factory() as session:
            rows = (
                await session.execute(
                    select(TgSession, TelegramApp)
                    .join(TelegramApp, TgSession.app_id == TelegramApp.id)
                    .where(
                        TgSession.status.notin_(
                            [
                                TgSessionStatus.DISABLED,
                                TgSessionStatus.BANNED,
                            ]
                        )
                    )
                )
            ).all()
        return [
            (
                f"db-{tg.label}",
                app.api_id,
                envelope.decrypt(app.api_hash_enc).decode(),
                envelope.decrypt(tg.session_string_enc).decode(),
            )
            for tg, app in rows
        ]
    except EnvelopeError:
        return []
    except Exception as exc:
        logger.warning("db_sessions_load_failed", error=str(exc))
        return []


async def run_pipeline(
    config: SentinelConfig,
    auto_stop_after_produce: bool = False,
    checkpoint: Callable[[], Awaitable[None]] | None = None,
    bus: StreamBus | None = None,
) -> dict[str, Any]:
    """Run the full pipeline until stopped.

    With ``auto_stop_after_produce``, stops once the producer has drained
    its generator and the stage settle timer expires — useful for
    short bounded runs.
    """
    async with AsyncExitStack() as stack:
        return await _run_pipeline(config, auto_stop_after_produce, checkpoint, bus, stack)


async def _run_pipeline(
    config: SentinelConfig,
    auto_stop_after_produce: bool,
    checkpoint: Callable[[], Awaitable[None]] | None,
    bus: StreamBus | None,
    stack: AsyncExitStack,
) -> dict[str, Any]:
    db = AsyncDatabase(config.database_url)
    stack.push_async_callback(db.engine.dispose)
    await db.create_tables()
    if bus is None:
        bus = build_bus(config.pipeline.backend, config.pipeline.redis_url)
        stack.push_async_callback(bus.close)
    pool = await build_gateway_pool(config, await _db_sessions(db))
    stack.push_async_callback(pool.close_all)
    prefilter = ExistencePrefilter(config.discovery.prefilter)
    stack.push_async_callback(prefilter.close)
    harvester = BotHarvester(config.harvester, pool)
    generator = HandleGenerator(config.discovery.generators, db.session_factory)

    supervisor = Supervisor()
    stack.push_async_callback(supervisor.shutdown)
    stop = supervisor.stop_requested

    supervisor.add_stage(
        "produce", lambda: stage_produce(bus, generator, stop, checkpoint=checkpoint)
    )
    for i in range(config.pipeline.prefilter_workers):
        supervisor.add_stage(
            f"prefilter-{i}",
            partial(stage_prefilter, bus, prefilter, stop, worker=f"pf{i}", checkpoint=checkpoint),
        )
    for i in range(config.pipeline.resolve_workers):
        supervisor.add_stage(
            f"resolve-{i}",
            partial(
                stage_resolve,
                bus,
                pool,
                db.session_factory,
                stop,
                worker=f"rs{i}",
                checkpoint=checkpoint,
            ),
        )
    for i in range(config.pipeline.interact_workers):
        supervisor.add_stage(
            f"interact-{i}",
            partial(
                stage_interact,
                bus,
                pool,
                harvester,
                db.session_factory,
                stop,
                worker=f"ix{i}",
                checkpoint=checkpoint,
                max_depth=config.discovery.max_discovery_depth,
            ),
        )

    watcher: asyncio.Task[None] | None = None
    if auto_stop_after_produce:

        async def idle_watcher() -> None:
            produce = supervisor.stages.get("produce")
            while not stop():
                await asyncio.sleep(1.0)
                if produce and produce.task and produce.task.done():
                    supervisor.request_stop()

        watcher = asyncio.create_task(idle_watcher())

    try:
        status = await supervisor.run()
    finally:
        if watcher:
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)

    return status
