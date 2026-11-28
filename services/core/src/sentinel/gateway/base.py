"""Telegram gateway protocol."""

from __future__ import annotations

from typing import Protocol

from sentinel.gateway.types import EntityInfo, GatewayButton, GatewayMessage


class TelegramGateway(Protocol):
    """Minimal surface the pipeline needs from a Telegram account session."""

    async def connect(self) -> None: ...

    async def disconnect(self) -> None: ...

    async def get_entity(self, handle: str) -> EntityInfo: ...

    async def send_message(self, entity: EntityInfo, text: str) -> None: ...

    async def get_messages(
        self, entity: EntityInfo, limit: int = 10
    ) -> list[GatewayMessage]: ...

    async def click_button(
        self, entity: EntityInfo, button: GatewayButton
    ) -> list[GatewayMessage]: ...

    async def join_invite(self, invite_hash: str) -> bool: ...

    async def download_media(
        self, entity: EntityInfo, message_id: int
    ) -> bytes | None: ...
