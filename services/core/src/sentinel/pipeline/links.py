"""Extract Telegram links (handles, invites) from harvested content."""

from __future__ import annotations

import re
from typing import Any

HANDLE_RE = re.compile(r"t\.me/([a-zA-Z0-9_]{5,32})", re.IGNORECASE)
INVITE_RE = re.compile(r"t\.me/(?:joinchat/|\+)([a-zA-Z0-9_-]+)", re.IGNORECASE)
AT_HANDLE_RE = re.compile(r"@([a-zA-Z0-9_]{5,32})\b")

_SKIP_HANDLES = {"telegram", "share", "joinchat", "addstickers", "proxy", "socks"}
BIO_URL_RE = re.compile(r"(?:https?://|www\.|t\.me/)[^\s<>\"']+", re.IGNORECASE)


def extract_bio_urls(text: str) -> set[str]:
    return {m.group(0).rstrip(".,;!)]}") for m in BIO_URL_RE.finditer(text)}


def extract_handle_links(text: str) -> set[str]:
    handles = {m.group(1).lower() for m in HANDLE_RE.finditer(text)}
    handles.update(m.group(1).lower() for m in AT_HANDLE_RE.finditer(text))
    return {h for h in handles if h not in _SKIP_HANDLES}


def extract_invite_links(text: str) -> set[str]:
    return {m.group(1) for m in INVITE_RE.finditer(text)}


def extract_links_from_messages(messages: list[dict[str, Any]]) -> dict[str, set[str]]:
    """Scan message dicts (text + button urls) for handles and invites."""
    handles: set[str] = set()
    invites: set[str] = set()
    for msg in messages:
        text = str(msg.get("text", "")) or ""
        handles.update(extract_handle_links(text))
        invites.update(extract_invite_links(text))
        markup = msg.get("reply_markup") or {}
        for row in markup.get("rows", []):
            for btn in row:
                url = str(btn.get("url", "") or "")
                if not url:
                    continue
                handles.update(extract_handle_links(url))
                invites.update(extract_invite_links(url))
    return {"handles": handles, "invites": invites}
