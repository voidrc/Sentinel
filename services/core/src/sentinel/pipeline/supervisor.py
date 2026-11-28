"""Pipeline supervisor: runs stage workers, restarts failures, stops cleanly."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import structlog

logger = structlog.get_logger()

StageFn = Callable[..., Awaitable[Any]]


@dataclass
class StageStatus:
    name: str
    task: asyncio.Task[Any] | None = None
    restarts: int = 0
    last_error: str | None = None


@dataclass
class Supervisor:
    """Runs named stage coroutines as tasks; restarts on failure; stops on demand."""

    max_restarts: int = 10
    restart_backoff_seconds: float = 1.0
    stages: dict[str, StageStatus] = field(default_factory=dict)
    _stop_event: asyncio.Event = field(default_factory=asyncio.Event)
    started_at: float = 0.0

    def stop_requested(self) -> bool:
        return self._stop_event.is_set()

    def request_stop(self) -> None:
        self._stop_event.set()

    def add_stage(self, name: str, factory: Callable[[], Awaitable[Any]]) -> None:
        self.stages[name] = StageStatus(name=name)
        self.stages[name].task = asyncio.create_task(
            self._run_stage(name, factory), name=f"stage:{name}"
        )

    async def _run_stage(
        self, name: str, factory: Callable[[], Awaitable[Any]]
    ) -> None:
        status = self.stages[name]
        while not self._stop_event.is_set():
            try:
                await factory()
                if self._stop_event.is_set():
                    return
                # Stage returned on its own (e.g. producer finished) — done.
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                status.restarts += 1
                status.last_error = str(exc)
                logger.error(
                    "stage_failed", stage=name, error=str(exc),
                    restarts=status.restarts,
                )
                if status.restarts > self.max_restarts:
                    logger.error("stage_giving_up", stage=name)
                    return
                await asyncio.sleep(self.restart_backoff_seconds)

    async def shutdown(self) -> None:
        self.request_stop()
        tasks = [s.task for s in self.stages.values() if s.task]
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def run(self) -> dict[str, Any]:
        self.started_at = time.monotonic()
        try:
            await asyncio.gather(
                *(s.task for s in self.stages.values() if s.task),
            )
        except asyncio.CancelledError:
            pass
        finally:
            await self.shutdown()
        return self.status()

    def status(self) -> dict[str, Any]:
        return {
            "uptime_seconds": (
                round(time.monotonic() - self.started_at, 2)
                if self.started_at
                else 0
            ),
            "stages": {
                name: {
                    "running": bool(s.task and not s.task.done()),
                    "restarts": s.restarts,
                    "last_error": s.last_error,
                }
                for name, s in self.stages.items()
            },
        }
