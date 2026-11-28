"""Domain models."""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


class InteractionType(enum.StrEnum):
    START = "start"
    BUTTON = "button"
    MESSAGE = "message"
    CALLBACK = "callback"


@dataclass
class Button:
    text: str
    data: bytes | None = None
    url: str | None = None


@dataclass
class Interaction:
    interaction_id: str
    target_handle: str
    interaction_type: InteractionType
    outbound_text: str | None = None
    inbound_messages: list[dict[str, Any]] = field(default_factory=list)
    buttons: list[list[Button]] = field(default_factory=list)
    timestamp: datetime = field(default_factory=datetime.utcnow)


@dataclass
class ExtractedEntity:
    entity_type: str  # url, handle, wallet_btc, wallet_xmr, wallet_usdt, email, phone
    value: str
    context: str = ""
    resolved_url: str | None = None
    http_status: int | None = None
    http_title: str | None = None


@dataclass
class ParsedContent:
    text: str
    substance_keywords: list[tuple[str, float]] = field(default_factory=list)
    currency_amounts: list[tuple[str, float, str]] = field(default_factory=list)
    weights: list[tuple[float, str]] = field(default_factory=list)
    entities: list[ExtractedEntity] = field(default_factory=list)
