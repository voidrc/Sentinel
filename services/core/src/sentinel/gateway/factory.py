"""Build a GatewayPool from config: real Telethon sessions."""

from __future__ import annotations

import asyncio

import structlog
from telethon import TelegramClient
from telethon.sessions import StringSession

from sentinel.core.config import SentinelConfig
from sentinel.gateway.pool import GatewayPool
from sentinel.gateway.telethon import TelethonGateway

logger = structlog.get_logger()


async def build_gateway_pool(
    config: SentinelConfig,
    extra_sessions: list[tuple[str, int, str, str]] | None = None,
) -> GatewayPool:
    """Build the pool from DB-managed sessions.

    ``extra_sessions`` tuples: (label, api_id, api_hash, session_string).
    """
    pool = GatewayPool(config.session_pool)
    if not extra_sessions:
        raise RuntimeError("No Telegram sessions configured; add one in the Sessions tab")

    client = None
    try:
        for label, api_id, api_hash, session_string in extra_sessions[
            : config.session_pool.max_sessions
        ]:
            client = TelegramClient(
                StringSession(session_string),
                api_id,
                api_hash,
                connection_retries=3,
                request_retries=2,
                timeout=int(config.session_pool.request_timeout),
            )
            await pool.add_gateway(label, TelethonGateway(client))
    except (Exception, asyncio.CancelledError):
        if client is not None:
            await client.disconnect()
        await pool.close_all()
        raise
    logger.info("gateway_pool_built", mode="telethon", count=len(pool.sessions))
    return pool
