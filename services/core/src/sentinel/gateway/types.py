"""Protocol-neutral types for the Telegram gateway."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


class GatewayError(Exception):
    pass


class EntityNotFoundError(GatewayError):
    pass


class FloodWaitError(GatewayError):
    def __init__(self, seconds: float) -> None:
        super().__init__(f"flood wait: {seconds}s")
        self.seconds = seconds


class SessionBannedError(GatewayError):
    pass


@dataclass
class EntityInfo:
    tg_id: int
    handle: str
    username: str | None = None
    display_name: str | None = None
    bio: str | None = None
    is_bot: bool = False


@dataclass
class GatewayButton:
    text: str
    data: bytes | None = None
    url: str | None = None


@dataclass
class GatewayMessage:
    id: int
    date: datetime
    text: str = ""
    sender_id: int | None = None
    buttons: list[list[GatewayButton]] = field(default_factory=list)
    has_media: bool = False
