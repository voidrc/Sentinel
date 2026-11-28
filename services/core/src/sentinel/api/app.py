"""Admin API app factory."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

import structlog
from fastapi import FastAPI

from sentinel.api import deps
from sentinel.api.lists import router as lists_router
from sentinel.api.routes import hub, init_routes, router
from sentinel.api.sessions import router as sessions_router
from sentinel.auth.service import bootstrap_admin
from sentinel.core.config import SentinelConfig
from sentinel.crypto.envelope import Envelope, load_master_key
from sentinel.pipeline.bus import StreamBus
from sentinel.pipeline.control import SearchController
from sentinel.storage.database import AsyncDatabase

logger = structlog.get_logger()


def create_app(
    config: SentinelConfig,
    db: AsyncDatabase | None = None,
    bus: StreamBus | None = None,
    event_stream: str = "sentinel:interactions",
) -> FastAPI:
    db = db or AsyncDatabase(config.database_url)
    deps.init_app_state(db, Envelope(load_master_key()))
    init_routes(config)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> Any:
        if config.admin_username or config.admin_password.get_secret_value():
            async with db.session() as session:
                user = await bootstrap_admin(
                    session, config.admin_username, config.admin_password.get_secret_value()
                )
                await session.commit()
                logger.info("admin_created" if user is not None else "admin_bootstrap_skipped")
        await app.state.search.load()
        publisher = None
        if bus is not None:
            from sentinel.api.hub import HubPublisher

            publisher = HubPublisher(bus, hub, event_stream)
            await publisher.start()
        try:
            yield
        finally:
            await app.state.search.stop()
            if publisher is not None:
                await publisher.stop()
            if bus is not None:
                await bus.close()
            await db.engine.dispose()

    app = FastAPI(title="Sentinel Admin API", lifespan=lifespan)
    app.state.search = SearchController(config, bus=bus, session_factory=db.session_factory)
    app.include_router(router)
    app.include_router(lists_router)
    app.include_router(sessions_router)
    return app
