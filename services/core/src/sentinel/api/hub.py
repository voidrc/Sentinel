"""WebSocket broadcast hub for live pipeline events."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Protocol

import structlog

logger = structlog.get_logger()


class WebSocketLike(Protocol):
    async def send_text(self, data: str) -> None: ...


@dataclass
class BroadcastHub:
    """Fan-out text messages to connected websockets; drop dead sockets."""

    _connections: set[WebSocketLike] = field(default_factory=set)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def connect(self, ws: WebSocketLike) -> None:
        async with self._lock:
            self._connections.add(ws)

    async def disconnect(self, ws: WebSocketLike) -> None:
        async with self._lock:
            self._connections.discard(ws)

    async def broadcast(self, message: str) -> int:
        async with self._lock:
            dead: list[WebSocketLike] = []
            sent = 0
            for ws in self._connections:
                try:
                    await ws.send_text(message)
                    sent += 1
                except Exception:
                    dead.append(ws)
            for ws in dead:
                self._connections.discard(ws)
            return sent

    @property
    def count(self) -> int:
        return len(self._connections)


class HubPublisher:
    """Turn bus stream events into hub broadcasts."""

    def __init__(self, bus: Any, hub: BroadcastHub, stream: str) -> None:
        self._bus = bus
        self._hub = hub
        self._stream = stream
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()

    async def start(self, group: str = "ws-broadcast") -> None:
        import json

        from sentinel.pipeline.bus import consumer_name

        consumer = consumer_name("ws")
        await self._bus.ensure_group(self._stream, group)
        self._task = asyncio.create_task(self._run(group, consumer, json))

    async def _run(self, group: str, consumer: str, json: Any) -> None:
        while not self._stop.is_set():
            try:
                entries = await self._bus.read_group(
                    self._stream, group, consumer, count=50
                )
                for _mid, fields in entries:
                    await self._hub.broadcast(
                        json.dumps({"stream": self._stream, **fields}, default=str)
                    )
                if entries:
                    await self._bus.ack(
                        self._stream, group, *(mid for mid, _ in entries)
                    )
            except Exception as exc:
                logger.warning("hub_publisher_error", error=str(exc))
                await asyncio.sleep(1.0)

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
