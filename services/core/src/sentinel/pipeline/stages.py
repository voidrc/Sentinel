"""Pipeline stage workers.

Stages communicate only through the bus; each owns a consumer group on its
input stream and publishes to the next stream. Persistence happens in the
``interact`` stage.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.api.lists import matching_samples
from sentinel.core.models import Interaction
from sentinel.discovery.generator import HandleGenerator
from sentinel.discovery.prefilter import ExistencePrefilter
from sentinel.gateway.base import TelegramGateway
from sentinel.gateway.pool import GatewayPool
from sentinel.gateway.types import EntityInfo, EntityNotFoundError
from sentinel.graph.store import record_links, wallet_values
from sentinel.harvester.interaction import BotHarvester
from sentinel.pipeline.bus import StreamBus, consumer_name
from sentinel.pipeline.links import extract_links_from_messages
from sentinel.pipeline.topics import ALIVE, CANDIDATES, GROUP, INTERACTIONS, RESOLVED
from sentinel.scoring.extractors import extract_artifacts
from sentinel.storage.database import (
    Candidate,
    CandidateSource,
    CandidateState,
    Target,
)
from sentinel.storage.state import ProcessingState

logger = structlog.get_logger()


async def stage_produce(
    bus: StreamBus,
    generator: HandleGenerator,
    stop: Any,
    batch_pause: float = 0.05,
    checkpoint: Callable[[], Awaitable[None]] | None = None,
) -> int:
    """Stream generator output onto the candidates stream."""
    count = 0
    async for handle in generator.generate():
        if checkpoint is not None:
            await checkpoint()
        if stop():
            break
        await bus.publish(
            CANDIDATES,
            {"handle": handle, "source": CandidateSource.GENERATED, "depth": 0},
        )
        count += 1
        if count % 500 == 0:
            await _sleep(batch_pause)
    return count


async def stage_prefilter(
    bus: StreamBus,
    prefilter: ExistencePrefilter,
    stop: Any,
    worker: str | None = None,
    checkpoint: Callable[[], Awaitable[None]] | None = None,
) -> None:
    """Consume candidates, publish alive handles."""
    consumer = consumer_name(worker or "prefilter")
    await bus.ensure_group(CANDIDATES, GROUP)

    async def emit(handles: list[str], depths: dict[str, Any]) -> None:
        for h in handles:
            await bus.publish(ALIVE, {"handle": h, "depth": depths.get(h, 0)})

    while not stop():
        if checkpoint is not None:
            await checkpoint()
        entries = await bus.read_group(CANDIDATES, GROUP, consumer, count=50)
        if not entries:
            continue
        if checkpoint is not None:
            await checkpoint()
        batch = [f["handle"] for _, f in entries if "handle" in f]
        depths = {f["handle"]: f.get("depth", 0) for _, f in entries if "handle" in f}
        try:
            async for handle, exists in prefilter.check_stream(_aiter(batch)):
                if exists:
                    await emit([handle], depths)
        except Exception as exc:
            logger.warning("prefilter_stage_error", error=str(exc))
        await bus.ack(CANDIDATES, GROUP, *(mid for mid, _ in entries))


async def stage_resolve(
    bus: StreamBus,
    pool: GatewayPool,
    session_factory: Callable[[], AsyncSession],
    stop: Any,
    worker: str | None = None,
    checkpoint: Callable[[], Awaitable[None]] | None = None,
) -> None:
    """Consume alive handles, resolve entities, persist targets,
    publish resolved."""
    consumer = consumer_name(worker or "resolve")
    input_stream = ALIVE
    await bus.ensure_group(input_stream, GROUP)

    while not stop():
        if checkpoint is not None:
            await checkpoint()
        entries = await bus.read_group(input_stream, GROUP, consumer, count=20)
        if not entries:
            continue
        if checkpoint is not None:
            await checkpoint()
        async with session_factory() as db_session:
            state = ProcessingState(db_session)
            for _mid, fields in entries:
                handle = str(fields.get("handle", ""))
                if not handle:
                    continue
                if await state.is_processed(handle):
                    continue
                try:

                    async def _resolve(gw: TelegramGateway, h: str = handle) -> EntityInfo:
                        return await gw.get_entity(h)

                    entity = await pool.execute(_resolve)
                except EntityNotFoundError:
                    await state.mark_processed(handle, "nonexistent")
                    await _upsert_candidate(db_session, handle, fields, CandidateState.DONE)
                    continue
                except Exception as exc:
                    logger.warning("resolve_failed", handle=handle, error=str(exc))
                    continue

                metadata = {
                    "username": entity.username,
                    "display_name": entity.display_name,
                    "bio": entity.bio,
                    "entity_id": entity.tg_id,
                    "is_bot": entity.is_bot,
                }
                status = "active" if entity.is_bot else "inactive"
                await state.mark_processed(handle, status, metadata)
                await _upsert_candidate(db_session, handle, fields, CandidateState.RESOLVED)

                if entity.is_bot:
                    await bus.publish(
                        RESOLVED,
                        {
                            "handle": handle,
                            "depth": fields.get("depth", 0),
                            "tg_id": entity.tg_id,
                            "username": entity.username or "",
                            "display_name": entity.display_name or "",
                            "bio": entity.bio or "",
                        },
                    )
        await bus.ack(input_stream, GROUP, *(mid for mid, _ in entries))


async def stage_interact(
    bus: StreamBus,
    pool: GatewayPool,
    harvester: BotHarvester,
    session_factory: Callable[[], AsyncSession],
    stop: Any,
    worker: str | None = None,
    checkpoint: Callable[[], Awaitable[None]] | None = None,
    max_depth: int = 3,
) -> None:
    """Consume resolved bots: harvest, match sample keywords,
    trace links to new candidates."""
    consumer = consumer_name(worker or "interact")
    await bus.ensure_group(RESOLVED, GROUP)
    while not stop():
        if checkpoint is not None:
            await checkpoint()
        entries = await bus.read_group(RESOLVED, GROUP, consumer, count=5)
        if not entries:
            continue
        if checkpoint is not None:
            await checkpoint()
        async with session_factory() as db_session:
            state = ProcessingState(db_session)
            for _mid, fields in entries:
                handle = str(fields.get("handle", ""))
                if not handle:
                    continue
                try:
                    interactions = await harvester.harvest(handle)
                except Exception as exc:
                    logger.warning("harvest_failed", handle=handle, error=str(exc))
                    continue

                messages = await _fetch_history(pool, handle)
                all_msgs = _flatten_messages(interactions) + messages

                # link tracing: snowball candidates (deduped, depth-capped)
                links = extract_links_from_messages(all_msgs)
                depth = int(fields.get("depth") or 0)
                new_handles = {h for h in links["handles"] if h != handle.lower()}
                if new_handles and depth + 1 <= max_depth:
                    existing = set(
                        (
                            await db_session.execute(
                                select(Target.handle).where(Target.handle.in_(new_handles))
                            )
                        ).scalars()
                    ) | set(
                        (
                            await db_session.execute(
                                select(Candidate.handle).where(Candidate.handle.in_(new_handles))
                            )
                        ).scalars()
                    )
                    for h in new_handles - existing:
                        await bus.publish(
                            CANDIDATES,
                            {
                                "handle": h,
                                "source": CandidateSource.SNOWBALL,
                                "depth": depth + 1,
                            },
                        )
                for inv in links["invites"]:
                    await bus.publish(
                        INTERACTIONS,
                        {"handle": handle, "kind": "invite", "value": inv},
                    )
                texts = [
                    m.get("text", "") for m in all_msgs if isinstance(m, dict) and m.get("text")
                ]
                button_labels = [
                    b.text for i in interactions for row in (i.buttons or []) for b in row
                ]

                target = (
                    await db_session.execute(select(Target).where(Target.handle == handle))
                ).scalar_one_or_none()
                if target:
                    artifact_specs = extract_artifacts(" ".join(texts))
                    button_urls = {
                        b.url
                        for i in interactions
                        for row in (i.buttons or [])
                        for b in row
                        if b.url
                    }
                    await record_links(
                        db_session,
                        target,
                        links,
                        button_urls=button_urls,
                        wallets=wallet_values(artifact_specs),
                    )

                matches = await matching_samples(
                    db_session,
                    [
                        str(fields.get("display_name", "")),
                        str(fields.get("bio", "")),
                        *texts,
                        *button_labels,
                    ],
                )
                if matches:
                    await state.mark_processed(handle, "suspected")
                    await state.add_suspected_store(
                        handle, "Sample keywords: " + ", ".join(matches)
                    )
                else:
                    await state.mark_processed(handle, "active")

                await bus.publish(
                    INTERACTIONS,
                    {
                        "handle": handle,
                        "kind": "harvest",
                        "interactions": len(interactions),
                        "links": json.dumps(
                            {
                                "handles": sorted(links["handles"]),
                                "invites": sorted(links["invites"]),
                            }
                        ),
                    },
                )
        await bus.ack(RESOLVED, GROUP, *(mid for mid, _ in entries))


async def _fetch_history(pool: GatewayPool, handle: str) -> list[dict[str, Any]]:
    try:
        entity = await pool.execute(lambda gw: gw.get_entity(handle))
        msgs = await pool.execute(lambda gw: gw.get_messages(entity, limit=200))
    except Exception:
        return []
    return [
        {
            "id": m.id,
            "date": m.date.isoformat(),
            "text": m.text or "",
            "sender_id": m.sender_id,
            "has_media": m.has_media,
        }
        for m in msgs
    ]


def _flatten_messages(interactions: list[Interaction]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i in interactions:
        for m in i.inbound_messages:
            if isinstance(m, dict):
                out.append(m)
    return out


async def _upsert_candidate(
    session: AsyncSession,
    handle: str,
    fields: dict[str, Any],
    state: CandidateState,
) -> None:
    try:
        await session.rollback()
    except Exception:
        pass
    result = await session.execute(select(Candidate).where(Candidate.handle == handle))
    cand = result.scalar_one_or_none()
    src = str(fields.get("source", CandidateSource.MANUAL))
    if cand is None:
        try:
            source = CandidateSource(src)
        except ValueError:
            source = CandidateSource.MANUAL
        session.add(
            Candidate(
                handle=handle,
                source=source,
                source_ref=fields.get("source_ref"),
                state=state,
            )
        )
    else:
        cand.state = state
    await session.commit()


async def _aiter(items: list[str]) -> AsyncIterator[str]:
    for item in items:
        yield item


async def _sleep(seconds: float) -> None:
    import asyncio

    await asyncio.sleep(seconds)
