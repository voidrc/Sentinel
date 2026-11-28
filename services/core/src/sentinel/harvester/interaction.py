"""Interactive bot harvester: /start, button traversal, URL handling."""

from __future__ import annotations

import asyncio
import functools
import re
import time
import uuid
from typing import Any

import structlog

from sentinel.core.config import HarvesterConfig
from sentinel.core.models import Button, Interaction, InteractionType
from sentinel.gateway.base import TelegramGateway
from sentinel.gateway.pool import GatewayPool
from sentinel.gateway.types import (
    EntityInfo,
    EntityNotFoundError,
    GatewayButton,
    GatewayMessage,
)

logger = structlog.get_logger()

TELEGRAM_INVITE_RE = re.compile(r"t\.me/(?:joinchat/|\+)([a-zA-Z0-9_-]+)", re.IGNORECASE)
TELEGRAM_HANDLE_RE = re.compile(r"t\.me/([a-zA-Z0-9_]{5,32})", re.IGNORECASE)


class BotHarvester:
    def __init__(self, config: HarvesterConfig, pool: GatewayPool) -> None:
        self.config = config
        self.pool = pool

    async def harvest(self, handle: str) -> list[Interaction]:
        """Run /start and traverse buttons up to max_button_depth."""
        interactions: list[Interaction] = []
        try:
            entity, replies = await self.pool.execute(
                lambda gateway: self._send_start_and_wait(gateway, handle)
            )
        except Exception as exc:
            logger.warning("harvest_start_failed", handle=handle, error=str(exc))
            return interactions

        interactions.append(
            Interaction(
                interaction_id=str(uuid.uuid4()),
                target_handle=handle,
                interaction_type=InteractionType.START,
                outbound_text="/start",
                inbound_messages=[self._message_to_dict(m) for m in replies],
                buttons=self._extract_buttons(replies),
            )
        )

        visited: set[str] = set()
        stack: list[tuple[int, Button]] = []
        for row in self._extract_buttons(replies):
            for btn in row:
                stack.append((1, btn))

        while stack:
            depth, button = stack.pop()
            sig = self._signature(button)
            if sig in visited or len(interactions) >= self.config.max_total_interactions:
                continue
            visited.add(sig)
            if depth > self.config.max_button_depth:
                continue

            try:
                new_interactions = await self.pool.execute(
                    functools.partial(self._act_on_button, entity=entity, button=button)
                )
            except Exception as exc:
                logger.warning(
                    "button_action_failed",
                    handle=handle,
                    button=button.text,
                    error=str(exc),
                )
                continue

            interactions.extend(new_interactions)
            latest = new_interactions[-1].inbound_messages[-1] if new_interactions else None
            if latest:
                for row in self._extract_button_dicts([latest]):
                    for child in row:
                        if self._signature(child) not in visited:
                            stack.append((depth + 1, child))

        logger.info("harvest_complete", handle=handle, interactions=len(interactions))
        return interactions

    async def _send_start_and_wait(
        self, gateway: TelegramGateway, handle: str
    ) -> tuple[EntityInfo, list[GatewayMessage]]:
        entity = await gateway.get_entity(handle)
        await gateway.send_message(entity, "/start")
        await asyncio.sleep(self.config.start_timeout_seconds)
        started = time.monotonic()
        while time.monotonic() - started < self.config.reply_timeout_seconds:
            await asyncio.sleep(1.0)
            new = await gateway.get_messages(entity, limit=5)
            fresh = [m for m in new if m.date.timestamp() >= started - 5]
            if fresh:
                return entity, list(reversed(fresh))
        return entity, []

    async def _act_on_button(
        self, gateway: TelegramGateway, entity: EntityInfo, button: Button
    ) -> list[Interaction]:
        interaction = Interaction(
            interaction_id=str(uuid.uuid4()),
            target_handle=entity.handle,
            interaction_type=InteractionType.BUTTON,
            outbound_text=button.text,
        )

        if button.url:
            joined = await self._handle_url(gateway, button.url)
            interaction.inbound_messages = [{"note": f"url_button: {button.url}", "joined": joined}]
            return [interaction]

        gw_button = GatewayButton(text=button.text, data=button.data)
        await gateway.click_button(entity, gw_button)
        await asyncio.sleep(1.0)

        replies: list[GatewayMessage] = []
        started = time.monotonic()
        while time.monotonic() - started < self.config.reply_timeout_seconds:
            await asyncio.sleep(1.0)
            new = await gateway.get_messages(entity, limit=5)
            fresh = [m for m in new if m.date.timestamp() >= started - 5]
            if fresh:
                replies = list(reversed(fresh))
                break

        interaction.inbound_messages = [self._message_to_dict(m) for m in replies]
        return [interaction]

    async def _handle_url(self, gateway: TelegramGateway, url: str) -> bool:
        """Open/join Telegram URLs. Returns True if a channel was joined."""
        invite = TELEGRAM_INVITE_RE.search(url)
        if invite:
            joined = await gateway.join_invite(invite.group(1))
            if joined:
                logger.info("joined_invite", url=url)
            return joined

        handle_match = TELEGRAM_HANDLE_RE.search(url)
        if handle_match:
            try:
                await gateway.get_entity(handle_match.group(1))
                logger.info("resolved_telegram_url", url=url)
            except EntityNotFoundError:
                logger.debug("resolved_telegram_url_missing", url=url)
            return False

        logger.debug("external_url_skipped", url=url)
        return False

    def _message_to_dict(self, message: GatewayMessage) -> dict[str, Any]:
        return {
            "id": message.id,
            "date": message.date.isoformat(),
            "text": message.text or "",
            "sender_id": message.sender_id,
            "has_media": message.has_media,
            "reply_markup": (
                {
                    "rows": [
                        [
                            {"text": b.text, "url": b.url, "has_data": b.data is not None}
                            for b in row
                        ]
                        for row in message.buttons
                    ]
                }
                if message.buttons
                else None
            ),
        }

    def _extract_buttons(self, messages: list[GatewayMessage]) -> list[list[Button]]:
        rows: list[list[Button]] = []
        for msg in messages:
            for row in msg.buttons:
                rows.append([Button(text=b.text, data=b.data, url=b.url) for b in row])
        return rows

    def _extract_button_dicts(self, messages: list[dict[str, Any]]) -> list[list[Button]]:
        rows: list[list[Button]] = []
        for msg in messages:
            markup = msg.get("reply_markup")
            if not markup:
                continue
            for row in markup.get("rows", []):
                rows.append([Button(text=b.get("text", ""), url=b.get("url")) for b in row])
        return rows

    def _signature(self, button: Button) -> str:
        return f"{button.text.lower()}:{button.url or ''}"
