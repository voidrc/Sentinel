"""Gateway pool: throttled, flood-wait-aware pool of TelegramGateway sessions."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TypeVar

import structlog

from sentinel.core.config import SessionPoolConfig
from sentinel.gateway.base import TelegramGateway
from sentinel.gateway.types import FloodWaitError, SessionBannedError

logger = structlog.get_logger()

T = TypeVar("T")


@dataclass
class PooledGateway:
    label: str
    gateway: TelegramGateway
    last_used: float = 0.0
    locked_until: float = 0.0
    total_requests: int = 0
    flood_waits: int = 0
    failures: int = 0
    banned: bool = False

    @property
    def is_locked(self) -> bool:
        return self.banned or time.monotonic() < self.locked_until

    async def disconnect(self) -> bool:
        try:
            await self.gateway.disconnect()
            return True
        except Exception as exc:
            logger.warning("disconnect_failed", session=self.label, error=str(exc))
            return False


class GatewayPool:
    """Round-robin async pool of Telegram gateways.

    Mirrors the old SessionPool semantics (min inter-request delay,
    FloodWait lockout with padding, timeouts) but is transport-agnostic:
    members can be TelethonGateway or SimulatedGateway instances.
    """

    def __init__(self, config: SessionPoolConfig) -> None:
        self.config = config
        self._sessions: list[PooledGateway] = []
        self._index = 0
        self._lock = asyncio.Lock()

    @property
    def sessions(self) -> list[PooledGateway]:
        return list(self._sessions)

    async def add_gateway(self, label: str, gateway: TelegramGateway) -> PooledGateway:
        await gateway.connect()
        pooled = PooledGateway(label=label, gateway=gateway)
        self._sessions.append(pooled)
        logger.info("session_added", session=label)
        return pooled

    @asynccontextmanager
    async def acquire(
        self, timeout: float | None = None
    ) -> AsyncIterator[PooledGateway]:
        deadline = time.monotonic() + (timeout or 300.0)
        while True:
            session = await self._next_ready_session(deadline)
            if session is None:
                await asyncio.sleep(1.0)
                continue

            async with self._lock:
                now = time.monotonic()
                since_last = now - session.last_used
                delay_needed = max(0.0, self.config.min_delay_seconds - since_last)
                session.last_used = now + delay_needed

            if delay_needed > 0:
                logger.debug(
                    "session_delay", session=session.label, seconds=delay_needed
                )
                await asyncio.sleep(delay_needed)

            try:
                yield session
                session.total_requests += 1
                return
            except FloodWaitError as exc:
                lock_duration = exc.seconds + self.config.flood_wait_pad_seconds
                session.locked_until = time.monotonic() + lock_duration
                session.flood_waits += 1
                logger.warning(
                    "flood_wait_activated",
                    session=session.label,
                    wait_seconds=exc.seconds,
                    lock_duration=lock_duration,
                )
                raise
            except SessionBannedError as exc:
                session.banned = True
                session.failures += 1
                logger.error("session_banned", session=session.label, error=str(exc))
                raise
            except Exception as exc:
                session.failures += 1
                logger.warning(
                    "session_request_failed", session=session.label, error=str(exc)
                )
                raise

    async def _next_ready_session(self, deadline: float) -> PooledGateway | None:
        async with self._lock:
            if not self._sessions:
                return None
            candidates = [s for s in self._sessions if not s.is_locked]
            if not candidates:
                if time.monotonic() > deadline:
                    raise TimeoutError("No session available within timeout")
                return None
            session = candidates[self._index % len(candidates)]
            self._index = (self._index + 1) % len(candidates)
            return session

    async def execute(
        self, fn: Callable[[TelegramGateway], Awaitable[T]], timeout: float | None = None
    ) -> T:
        """Execute a coroutine on the next available gateway.

        FloodWait and banned sessions are marked by ``acquire`` and retried
        here on the next ready session.
        """
        deadline = time.monotonic() + (timeout or 300.0)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("No session available within timeout")
            try:
                async with self.acquire(timeout=remaining) as session:
                    return await fn(session.gateway)
            except (FloodWaitError, SessionBannedError):
                continue

    async def close_all(self) -> None:
        for session in self._sessions:
            await session.disconnect()
        self._sessions.clear()
