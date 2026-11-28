from __future__ import annotations

import asyncio
import codecs
import uuid
from collections.abc import AsyncIterator, Iterable
from tempfile import TemporaryFile
from typing import Annotated, Any, BinaryIO, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.api.deps import get_db, require
from sentinel.auth.rbac import Permission
from sentinel.discovery.generator import HandleGenerator
from sentinel.scoring.dictionaries import matchable_keyword, normalize_keyword
from sentinel.storage.database import (
    HandleList,
    HandleListItem,
    HandleListKind,
    User,
)

ListKind = Literal["targets", "keywords", "sources"]
MAX_UPLOAD_BYTES = 1024**3
BATCH_SIZE = 1000
router = APIRouter(prefix="/api/lists")
Db = Annotated[AsyncSession, Depends(get_db)]
Manager = Annotated[User, Depends(require(Permission.HANDLE_LIST_MANAGE))]
_import_lock = asyncio.Lock()


class EntriesIn(BaseModel):
    entries: list[str] = Field(min_length=1, max_length=BATCH_SIZE)


def list_id(kind: ListKind) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"sentinel:managed-list:{kind}")


def clean_entry(kind: ListKind, value: str) -> str:
    value = value.strip().lstrip("\ufeff")
    if kind == "targets":
        return HandleGenerator._normalize(value) if value.isascii() else ""
    if kind == "sources":
        if len(value) > 2048 or any(c.isspace() for c in value):
            return ""
        from urllib.parse import urlparse

        if "://" in value and not value.startswith(("http://", "https://")):
            return ""
        parsed = urlparse(value if "://" in value else f"https://{value}")
        host = parsed.hostname or ""
        if parsed.scheme not in ("http", "https") or ("." not in host and host != "localhost"):
            return ""
        return parsed.geturl()
    return value if len(value) <= 255 and matchable_keyword(value) else ""


def text_lines(file: BinaryIO) -> Iterable[str]:
    first = True
    while raw := file.readline(4097):
        if len(raw) > 4096:
            while raw and not raw.endswith(b"\n"):
                raw = file.readline(4097)
            yield ""
            continue
        try:
            text = raw.decode("utf-8-sig" if first else "utf-8")
        except UnicodeDecodeError as exc:
            raise HTTPException(400, "Upload must be UTF-8 plain text") from exc
        first = False
        if text.strip():
            yield text


async def receive_upload(request: Request, file: BinaryIO) -> int:
    length = request.headers.get("content-length")
    if length and int(length) >= MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File must be smaller than 1 GiB")
    decoder = codecs.getincrementaldecoder("utf-8-sig")()
    size = 0
    try:
        async for chunk in request.stream():
            size += len(chunk)
            if size >= MAX_UPLOAD_BYTES:
                raise HTTPException(413, "File must be smaller than 1 GiB")
            text = decoder.decode(chunk)
            if "\x00" in text:
                raise HTTPException(400, "Upload must be plain text")
            await asyncio.to_thread(file.write, chunk)
        decoder.decode(b"", final=True)
    except UnicodeDecodeError as exc:
        raise HTTPException(400, "Upload must be UTF-8 plain text") from exc
    if not size:
        raise HTTPException(400, "File is empty")
    file.seek(0)
    return size


async def add_entries(
    session: AsyncSession,
    kind: ListKind,
    entries: Iterable[str],
    user: User,
) -> dict[str, int]:
    await session.execute(
        insert(HandleList)
        .values(
            id=list_id(kind),
            name=f"Managed {kind}",
            kind=HandleListKind.MANUAL,
            created_by=user.id,
        )
        .on_conflict_do_nothing()
    )
    counts = {"added": 0, "duplicates": 0, "invalid": 0}
    batch: list[dict[str, Any]] = []

    async def flush() -> None:
        result = await session.execute(
            insert(HandleListItem)
            .values(batch)
            .on_conflict_do_nothing()
            .returning(HandleListItem.handle)
        )
        added = len(result.all())
        counts["added"] += added
        counts["duplicates"] += len(batch) - added
        batch.clear()

    for raw in entries:
        clean = clean_entry(kind, raw)
        if not clean:
            counts["invalid"] += 1
            continue
        batch.append({"list_id": list_id(kind), "handle": clean})
        if len(batch) == BATCH_SIZE:
            await flush()
    if batch:
        await flush()
    await session.commit()
    return counts


async def iter_entries(session_factory: Any, kind: ListKind) -> AsyncIterator[str]:
    cursor = ""
    while True:
        async with session_factory() as session:
            rows = list(
                (
                    await session.execute(
                        select(HandleListItem.handle)
                        .where(
                            HandleListItem.list_id == list_id(kind),
                            HandleListItem.handle > cursor,
                        )
                        .order_by(HandleListItem.handle)
                        .limit(BATCH_SIZE)
                    )
                ).scalars()
            )
        if not rows:
            return
        for entry in rows:
            yield entry
        cursor = rows[-1]


async def matching_samples(session: AsyncSession, texts: list[str]) -> list[str]:
    normalized = [normalize_keyword(text) for text in texts if text]
    cursor = ""
    matches: list[str] = []
    while True:
        rows = list(
            (
                await session.execute(
                    select(HandleListItem.handle)
                    .where(
                        HandleListItem.list_id == list_id("keywords"),
                        HandleListItem.handle > cursor,
                    )
                    .order_by(HandleListItem.handle)
                    .limit(BATCH_SIZE)
                )
            ).scalars()
        )
        if not rows:
            return matches
        for keyword in rows:
            clean = matchable_keyword(keyword)
            if clean and any(clean in text for text in normalized):
                matches.append(keyword)
                if len(matches) == 50:
                    return matches
        cursor = rows[-1]


@router.get("/{kind}")
async def entries(
    kind: ListKind,
    session: Db,
    _user: Manager,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> dict[str, Any]:
    condition = HandleListItem.list_id == list_id(kind)
    total = (
        await session.execute(select(func.count()).select_from(HandleListItem).where(condition))
    ).scalar_one()
    rows = (
        (
            await session.execute(
                select(HandleListItem.handle)
                .where(condition)
                .order_by(HandleListItem.handle)
                .offset(offset)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return {"entries": list(rows), "total": total}


@router.post("/{kind}")
async def add(kind: ListKind, body: EntriesIn, session: Db, user: Manager) -> dict[str, int]:
    async with _import_lock:
        return await add_entries(session, kind, body.entries, user)


@router.post("/{kind}/upload")
async def upload(kind: ListKind, request: Request, session: Db, user: Manager) -> dict[str, int]:
    with TemporaryFile() as file:
        await receive_upload(request, file)
        async with _import_lock:
            return await add_entries(session, kind, text_lines(file), user)
