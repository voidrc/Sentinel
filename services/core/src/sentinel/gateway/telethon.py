"""Telethon-backed TelegramGateway adapter."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import structlog
from telethon import TelegramClient
from telethon.errors import FloodWaitError as TlFloodWaitError
from telethon.errors import (
    PhoneNumberBannedError,
    UserDeactivatedBanError,
    UserDeactivatedError,
)
from telethon.errors.rpcerrorlist import UsernameInvalidError, UsernameNotOccupiedError
from telethon.tl.functions.messages import (
    GetBotCallbackAnswerRequest,
    ImportChatInviteRequest,
)
from telethon.tl.functions.users import GetFullUserRequest
from telethon.tl.types import Message

from sentinel.gateway.types import (
    EntityInfo,
    EntityNotFoundError,
    FloodWaitError,
    GatewayButton,
    GatewayMessage,
    SessionBannedError,
)

logger = structlog.get_logger()


class TelethonGateway:
    def __init__(self, client: TelegramClient) -> None:
        self.client = client

    async def connect(self) -> None:
        await self.client.connect()

    async def disconnect(self) -> None:
        await self.client.disconnect()

    async def get_entity(self, handle: str) -> EntityInfo:
        try:
            entity = await self._call(self.client.get_entity(handle))
        except (UsernameInvalidError, UsernameNotOccupiedError, ValueError) as exc:
            raise EntityNotFoundError(handle) from exc

        bio = ""
        try:
            full = await self._call(self.client(GetFullUserRequest(entity)))
            bio = getattr(getattr(full, "full_user", None), "about", "") or ""
        except Exception:
            pass

        first = getattr(entity, "first_name", "") or ""
        last = getattr(entity, "last_name", "") or ""
        display_name = f"{first} {last}".strip() or getattr(entity, "title", None)

        return EntityInfo(
            tg_id=int(entity.id),
            handle=handle,
            username=getattr(entity, "username", None),
            display_name=display_name,
            bio=bio or None,
            is_bot=bool(getattr(entity, "bot", False)),
        )

    async def send_message(self, entity: EntityInfo, text: str) -> None:
        await self._call(self.client.send_message(entity.tg_id, text))

    async def get_messages(
        self, entity: EntityInfo, limit: int = 10
    ) -> list[GatewayMessage]:
        raw: list[Message] = await self._call(
            self.client.get_messages(entity.tg_id, limit=limit)
        )
        return [self._to_gateway_message(m) for m in raw if isinstance(m, Message)]

    async def click_button(
        self, entity: EntityInfo, button: GatewayButton
    ) -> list[GatewayMessage]:
        """Click a callback button by matching text on recent messages."""
        messages = await self.get_messages(entity, limit=10)
        for msg in messages:
            if not msg.buttons:
                continue
            for row in msg.buttons:
                for b in row:
                    if b.text.strip().lower() == button.text.strip().lower() and b.data:
                        await self._call(
                            self.client(
                                GetBotCallbackAnswerRequest(
                                    peer=entity.tg_id,
                                    msg_id=msg.id,
                                    data=b.data,
                                )
                            )
                        )
                        return []
        return []

    async def join_invite(self, invite_hash: str) -> bool:
        try:
            await self._call(self.client(ImportChatInviteRequest(invite_hash)))
            return True
        except Exception as exc:
            logger.warning("join_invite_failed", error=str(exc))
            return False

    async def download_media(
        self, entity: EntityInfo, message_id: int
    ) -> bytes | None:
        messages = await self.client.get_messages(entity.tg_id, ids=[message_id])
        if not messages or not isinstance(messages[0], Message):
            return None
        data = await self._call(self.client.download_media(messages[0], bytes))
        return data if isinstance(data, bytes) else None

    async def _call(self, coro: Any) -> Any:
        try:
            return await coro
        except TlFloodWaitError as exc:
            raise FloodWaitError(float(exc.seconds)) from exc
        except (PhoneNumberBannedError, UserDeactivatedError, UserDeactivatedBanError) as exc:
            raise SessionBannedError(str(exc)) from exc

    @staticmethod
    def _to_gateway_message(message: Message) -> GatewayMessage:
        buttons: list[list[GatewayButton]] = []
        if message.reply_markup:
            for row in message.reply_markup.rows:
                out_row: list[GatewayButton] = []
                for b in row.buttons:
                    out_row.append(
                        GatewayButton(
                            text=getattr(b, "text", "") or "",
                            data=getattr(b, "data", None),
                            url=getattr(b, "url", None),
                        )
                    )
                buttons.append(out_row)

        date = message.date
        if not isinstance(date, datetime):
            date = datetime.utcnow()

        return GatewayMessage(
            id=message.id,
            date=date,
            text=message.text or "",
            sender_id=message.sender_id,
            buttons=buttons,
            has_media=bool(getattr(message, "media", None)),
        )
