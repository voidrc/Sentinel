"""Stream bus abstraction: Redis Streams in production, in-memory for tests."""

from __future__ import annotations

import asyncio
import itertools
import uuid
from typing import Any, Protocol, cast

import structlog

logger = structlog.get_logger()

MessageId = str
Fields = dict[str, Any]
Entry = tuple[MessageId, Fields]


class StreamBus(Protocol):
    async def publish(self, stream: str, fields: Fields) -> MessageId: ...

    async def ensure_group(self, stream: str, group: str) -> None: ...

    async def read_group(
        self,
        stream: str,
        group: str,
        consumer: str,
        count: int = 10,
        block_ms: int = 1000,
    ) -> list[Entry]: ...

    async def ack(self, stream: str, group: str, *ids: MessageId) -> None: ...

    async def close(self) -> None: ...


class RedisBus:
    def __init__(self, url: str) -> None:
        import redis.asyncio as aioredis

        self._redis = aioredis.from_url(url, decode_responses=True)

    async def publish(self, stream: str, fields: Fields) -> MessageId:
        flat = {k: str(v) for k, v in fields.items()}
        msg_id = await self._redis.xadd(stream, cast(Any, flat))
        return str(msg_id)

    async def ensure_group(self, stream: str, group: str) -> None:
        try:
            await self._redis.xgroup_create(stream, group, id="0", mkstream=True)
        except Exception as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    async def read_group(
        self,
        stream: str,
        group: str,
        consumer: str,
        count: int = 10,
        block_ms: int = 1000,
    ) -> list[Entry]:
        result: Any = await self._redis.xreadgroup(
            group, consumer, {stream: ">"}, count=count, block=block_ms
        )
        entries: list[Entry] = []
        for _stream, messages in result or []:
            for msg_id, fields in messages:
                entries.append((str(msg_id), dict(fields)))
        return entries

    async def ack(self, stream: str, group: str, *ids: MessageId) -> None:
        if ids:
            await self._redis.xack(stream, group, *ids)

    async def close(self) -> None:
        await self._redis.aclose()


class MemoryBus:
    """In-process bus with the same consumer-group semantics for tests/dev."""

    def __init__(self) -> None:
        self._streams: dict[str, list[Entry]] = {}
        self._cursors: dict[tuple[str, str], int] = {}
        self._pending: dict[tuple[str, str], set[MessageId]] = {}
        self._ids = itertools.count(1)
        self._cond = asyncio.Condition()

    async def publish(self, stream: str, fields: Fields) -> MessageId:
        async with self._cond:
            msg_id = f"{next(self._ids)}-0"
            self._streams.setdefault(stream, []).append((msg_id, dict(fields)))
            self._cond.notify_all()
            return msg_id

    async def ensure_group(self, stream: str, group: str) -> None:
        self._streams.setdefault(stream, [])
        self._cursors.setdefault((stream, group), 0)
        self._pending.setdefault((stream, group), set())

    async def read_group(
        self,
        stream: str,
        group: str,
        consumer: str,
        count: int = 10,
        block_ms: int = 1000,
    ) -> list[Entry]:
        key = (stream, group)
        deadline = asyncio.get_event_loop().time() + block_ms / 1000.0
        async with self._cond:
            while True:
                await self.ensure_group(stream, group)
                cursor = self._cursors[key]
                entries = self._streams.get(stream, [])[cursor : cursor + count]
                if entries:
                    self._cursors[key] = cursor + len(entries)
                    self._pending[key].update(mid for mid, _ in entries)
                    return entries
                remaining = deadline - asyncio.get_event_loop().time()
                if remaining <= 0:
                    return []
                try:
                    await asyncio.wait_for(self._cond.wait(), timeout=remaining)
                except TimeoutError:
                    return []

    async def ack(self, stream: str, group: str, *ids: MessageId) -> None:
        self._pending.get((stream, group), set()).difference_update(ids)

    async def close(self) -> None:
        pass


def build_bus(backend: str, redis_url: str = "redis://localhost:6379/0") -> StreamBus:
    if backend == "memory":
        return MemoryBus()
    if backend == "redis":
        return RedisBus(redis_url)
    raise ValueError(f"unknown pipeline backend: {backend}")


def consumer_name(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"
