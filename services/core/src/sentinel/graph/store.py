"""Persist entity links discovered during harvesting."""

from __future__ import annotations

from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.pipeline.links import extract_bio_urls
from sentinel.storage.database import ArtifactKind, Link, LinkKind, Target

logger = structlog.get_logger()


async def record_links(
    session: AsyncSession,
    target: Target,
    links: dict[str, set[str]],
    button_urls: set[str] | None = None,
    wallets: set[str] | None = None,
) -> int:
    """Write target->handle / target->invite / target->wallet edges.

    Upserts on the natural key so repeated harvests stay idempotent.
    """
    written = 0

    async def _ensure(dst_type: str, dst_ref: str, kind: LinkKind) -> None:
        nonlocal written
        existing = await session.execute(
            select(Link).where(
                Link.src_type == "target",
                Link.src_ref == target.handle,
                Link.dst_type == dst_type,
                Link.dst_ref == dst_ref,
                Link.kind == kind,
            )
        )
        if existing.scalar_one_or_none():
            return
        session.add(
            Link(
                src_type="target",
                src_ref=target.handle,
                dst_type=dst_type,
                dst_ref=dst_ref,
                kind=kind,
            )
        )
        written += 1

    for handle in links.get("handles", set()):
        h = handle.lower()
        if h != target.handle.lower():
            await _ensure("handle", h, LinkKind.MENTIONS)
    for invite in links.get("invites", set()):
        await _ensure("invite", invite, LinkKind.INVITE)
    for url in extract_bio_urls(target.bio or ""):
        await _ensure("url", url, LinkKind.BIO_LINK)
    for url in button_urls or set():
        await _ensure("url", url, LinkKind.BUTTON_URL)
    for wallet in wallets or set():
        await _ensure("wallet", wallet, LinkKind.WALLET_SHARED)

    await session.commit()
    return written


def wallet_values(specs: list[Any]) -> set[str]:
    return {str(s.normalized or s.value) for s in specs if s.kind is ArtifactKind.WALLET}
