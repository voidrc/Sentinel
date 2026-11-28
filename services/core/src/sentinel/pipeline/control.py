from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from sentinel.core.config import SentinelConfig
from sentinel.pipeline.bus import StreamBus
from sentinel.pipeline.runner import run_pipeline
from sentinel.storage.database import Setting, SettingsHistory, User

logger = structlog.get_logger()

_SEARCH_MODES = frozenset({"list", "brute_force", "both"})
_MODE_SETTING_KEY = "search_mode"


class SearchController:
    def __init__(
        self,
        config: SentinelConfig,
        bus: StreamBus | None = None,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self.config = config
        self.bus = bus
        self.session_factory = session_factory
        self._task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self._ready = asyncio.Event()
        self._ready.set()
        self.state = "stopped"
        self.started_at: datetime | None = None
        self.last_error: str | None = None
        self.mode = self._configured_mode()

    def _configured_mode(self) -> str:
        generators = self.config.discovery.generators
        use_list = generators.get("handle_list", {}).get("enabled", False)
        use_brute = generators.get("brute_force", {}).get("enabled", False)
        if use_list and use_brute:
            return "both"
        if use_brute:
            return "brute_force"
        return "list"

    def _config_for_mode(self) -> SentinelConfig:
        config = self.config.model_copy(deep=True)
        generators = config.discovery.generators
        generators.setdefault("handle_list", {})["enabled"] = self.mode in {
            "list",
            "both",
        }
        generators.setdefault("brute_force", {})["enabled"] = self.mode in {
            "brute_force",
            "both",
        }
        generators.setdefault("derived", {})["enabled"] = self.mode == "both"
        generators.setdefault("web_discovery", {})["enabled"] = self.mode == "both"
        return config

    def status(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "started_at": self.started_at,
            "last_error": self.last_error,
            "mode": self.mode,
        }

    async def load(self) -> None:
        """Restore the persisted mode, if any."""
        if self.session_factory is None:
            return
        try:
            async with self.session_factory() as session:
                row = await session.get(Setting, _MODE_SETTING_KEY)
        except SQLAlchemyError:
            logger.exception("search_mode_load_failed")
            return
        if row and row.value.get("mode") in _SEARCH_MODES:
            self.mode = row.value["mode"]

    async def set_mode(self, mode: str, user: User | None = None) -> dict[str, Any]:
        if mode not in _SEARCH_MODES:
            raise ValueError(f"mode must be one of {sorted(_SEARCH_MODES)}")
        async with self._lock:
            if self._task is not None and not self._task.done():
                raise ValueError("Cannot change mode while a search is active")
        # Persist outside the lock so slow DB I/O cannot block search controls.
        # A search started meanwhile already snapshotted its config in start().
        if self.session_factory is not None:
            await self._persist_mode(mode, user)
        async with self._lock:
            self.mode = mode
            return self.status()

    async def _persist_mode(self, mode: str, user: User | None) -> None:
        assert self.session_factory is not None
        async with self.session_factory() as session:
            row = await session.get(Setting, _MODE_SETTING_KEY)
            if row is None:
                row = Setting(key=_MODE_SETTING_KEY)
                session.add(row)
            row.value = {"mode": mode}
            row.updated_by = user.id if user else None
            session.add(
                SettingsHistory(
                    key=_MODE_SETTING_KEY,
                    value={"mode": mode},
                    updated_by=user.id if user else None,
                )
            )
            await session.commit()

    async def checkpoint(self) -> None:
        await self._ready.wait()

    async def start(self) -> dict[str, Any]:
        async with self._lock:
            if self._task is not None and not self._task.done():
                raise ValueError("Search is already active")
            self._ready.set()
            self.state = "running"
            self.started_at = datetime.now(UTC)
            self.last_error = None
            self._task = asyncio.create_task(self._run(self._config_for_mode()), name="search")
            return self.status()

    async def pause(self) -> dict[str, Any]:
        async with self._lock:
            if self.state != "running":
                raise ValueError("Only a running search can be paused")
            self._ready.clear()
            self.state = "paused"
            return self.status()

    async def resume(self) -> dict[str, Any]:
        async with self._lock:
            if self.state != "paused":
                raise ValueError("Only a paused search can be resumed")
            self._ready.set()
            self.state = "running"
            return self.status()

    async def stop(self) -> dict[str, Any]:
        async with self._lock:
            if self._task is not None and not self._task.done():
                self.state = "stopping"
                self._task.cancel()
                await asyncio.gather(self._task, return_exceptions=True)
            self.state = "stopped"
            return self.status()

    async def _run(self, config: SentinelConfig) -> None:
        try:
            await run_pipeline(config, checkpoint=self.checkpoint, bus=self.bus)
        except asyncio.CancelledError:
            raise
        except Exception:
            self.state = "failed"
            self.last_error = "Search failed. Check the core service logs."
            logger.exception("search_failed")
        finally:
            if self.state != "failed":
                self.state = "stopped"
