"""Minimal in-test TelegramGateway double.

Implements the protocol surface the tests need — scripted bots only,
no network, no YAML scenario machinery.
"""

from __future__ import annotations

import asyncio
import itertools
from datetime import UTC, datetime
from typing import Any

from sentinel.gateway.types import (
    EntityInfo,
    EntityNotFoundError,
    FloodWaitError,
    GatewayButton,
    GatewayMessage,
    SessionBannedError,
)


class FakeGateway:
    def __init__(
        self,
        bots: dict[str, dict[str, Any]],
        latency_ms: int = 0,
        flood_wait_every_n: int = 0,
        banned: bool = False,
    ) -> None:
        self.bots = {h.lower(): b for h, b in bots.items()}
        self.latency_ms = latency_ms
        self.flood_wait_every_n = flood_wait_every_n
        self.banned = banned
        self.connected = False
        self._requests = 0
        self._msg_ids = itertools.count(1)
        self._logs: dict[str, list[GatewayMessage]] = {}
        self.joined_invites: list[str] = []

    async def connect(self) -> None:
        self.connected = True

    async def disconnect(self) -> None:
        self.connected = False

    async def _request(self) -> None:
        if self.latency_ms:
            await asyncio.sleep(self.latency_ms / 1000.0)
        if self.banned:
            raise SessionBannedError("fake session banned")
        self._requests += 1
        n = self.flood_wait_every_n
        if n and self._requests % n == 0:
            raise FloodWaitError(1.0)

    def _bot(self, handle: str) -> dict[str, Any]:
        bot = self.bots.get(handle.lower().lstrip("@"))
        if not bot:
            raise EntityNotFoundError(handle)
        return bot

    def _msg(
        self, text: str, sender_id: int,
        buttons: list[list[GatewayButton]] | None = None,
    ) -> GatewayMessage:
        return GatewayMessage(
            id=next(self._msg_ids),
            date=datetime.now(UTC).replace(tzinfo=None),
            text=text,
            sender_id=sender_id,
            buttons=buttons or [],
        )

    def _reply(self, bot: dict[str, Any], raw: dict[str, Any]) -> GatewayMessage:
        rows = [
            [
                GatewayButton(
                    text=str(b.get("text", "")),
                    url=b.get("url"),
                    data=str(b.get("text", "")).encode() if b.get("data", True) else None,
                )
                for b in row
            ]
            for row in (raw or {}).get("buttons") or []
        ]
        return self._msg(str((raw or {}).get("text", "")), bot["tg_id"], rows)

    async def get_entity(self, handle: str) -> EntityInfo:
        await self._request()
        bot = self._bot(handle)
        return EntityInfo(
            tg_id=bot["tg_id"],
            handle=handle.lower().lstrip("@"),
            username=bot.get("username", handle.lower()),
            display_name=bot.get("display_name"),
            bio=bot.get("bio"),
            is_bot=bot.get("is_bot", True),
        )

    async def send_message(self, entity: EntityInfo, text: str) -> None:
        await self._request()
        bot = self._bot(entity.handle)
        on_start = bot.get("on_start") or {}
        if text.strip().lower() == "/start" and (
            on_start.get("text") or on_start.get("buttons")
        ):
            msg = self._reply(bot, on_start)
            self._logs.setdefault(entity.handle.lower(), []).insert(0, msg)

    async def get_messages(
        self, entity: EntityInfo, limit: int = 10
    ) -> list[GatewayMessage]:
        await self._request()
        handle = entity.handle.lower()
        log = self._logs.get(handle)
        if log is None:
            bot = self._bot(entity.handle)
            log = [
                self._msg(str(m), bot["tg_id"])
                for m in reversed(bot.get("history", []))
            ]
            self._logs[handle] = log
        return log[:limit]

    async def click_button(
        self, entity: EntityInfo, button: GatewayButton
    ) -> list[GatewayMessage]:
        await self._request()
        bot = self._bot(entity.handle)
        raw = (bot.get("buttons") or {}).get(button.text.strip().lower())
        if not raw:
            return []
        msg = self._reply(bot, raw)
        self._logs.setdefault(entity.handle.lower(), []).insert(0, msg)
        return [msg]

    async def join_invite(self, invite_hash: str) -> bool:
        await self._request()
        self.joined_invites.append(invite_hash)
        return True

    async def download_media(
        self, entity: EntityInfo, message_id: int
    ) -> bytes | None:
        await self._request()
        return f"FAKE-MEDIA {entity.handle} {message_id}".encode()


def make_bot(
    handle: str,
    tg_id: int,
    is_bot: bool = True,
    bio: str | None = None,
    on_start: dict[str, Any] | None = None,
    buttons: dict[str, Any] | None = None,
    history: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "handle": handle,
        "tg_id": tg_id,
        "is_bot": is_bot,
        "bio": bio,
        "on_start": on_start or {},
        "buttons": buttons or {},
        "history": history or [],
    }
