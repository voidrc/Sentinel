"""Telegram user-session management: login flow, list, edit, enable/disable."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from inspect import isawaitable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError
from telethon.sessions import StringSession

from sentinel.api.deps import get_db, get_envelope, require
from sentinel.auth.rbac import Permission
from sentinel.storage.database import (
    TelegramApp,
    TgSession,
    TgSessionRole,
    TgSessionStatus,
    User,
)

router = APIRouter(prefix="/api/sessions")
Db = Annotated[AsyncSession, Depends(get_db)]
Manager = Annotated[User, Depends(require(Permission.SESSION_MANAGE))]


class SessionOut(BaseModel):
    id: str
    label: str
    status: str
    phone_masked: str | None
    tg_user_id: int | None
    enabled: bool
    last_used_at: str | None
    last_error: str | None


class LoginStart(BaseModel):
    label: str = Field(min_length=1, max_length=255)
    api_id: int
    api_hash: str = Field(min_length=1)
    phone: str = Field(min_length=3, max_length=64)


class LoginComplete(BaseModel):
    login_id: str
    code: str
    password: str | None = None


class SessionPatch(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=255)
    enabled: bool | None = None


@dataclass
class _PendingLogin:
    client: TelegramClient
    body: LoginStart
    phone_code_hash: str
    phone_masked: str


_pending: dict[str, _PendingLogin] = {}


async def _disconnect(client: TelegramClient) -> None:
    result = client.disconnect()
    if isawaitable(result):
        await result


def _mask_phone(phone: str) -> str:
    digits = "".join(c for c in phone if c.isdigit())
    return "*" * max(0, len(digits) - 4) + digits[-4:]


def _out(s: TgSession) -> SessionOut:
    return SessionOut(
        id=str(s.id),
        label=s.label,
        status=str(s.status),
        phone_masked=s.phone_masked,
        tg_user_id=s.tg_user_id,
        enabled=s.status != TgSessionStatus.DISABLED,
        last_used_at=s.last_used_at.isoformat() if s.last_used_at else None,
        last_error=s.last_error,
    )


@router.get("", response_model=list[SessionOut])
async def list_sessions(session: Db, _user: Manager) -> list[SessionOut]:
    rows = (await session.execute(select(TgSession))).scalars().all()
    return [_out(s) for s in rows]


@router.post("/login/start")
async def login_start(body: LoginStart, _user: Manager) -> dict[str, str]:
    client = TelegramClient(StringSession(), body.api_id, body.api_hash)
    try:
        await client.connect()
        sent = await client.send_code_request(body.phone)
    except Exception as exc:
        await _disconnect(client)
        raise HTTPException(400, f"could not send login code: {exc}") from exc
    login_id = uuid.uuid4().hex
    _pending[login_id] = _PendingLogin(
        client=client,
        body=body,
        phone_code_hash=sent.phone_code_hash,
        phone_masked=_mask_phone(body.phone),
    )
    return {"login_id": login_id, "phone_masked": _mask_phone(body.phone)}


@router.post("/login/complete", response_model=SessionOut)
async def login_complete(body: LoginComplete, session: Db, _user: Manager) -> SessionOut:
    pending = _pending.get(body.login_id)
    if not pending:
        raise HTTPException(400, "login not started or expired — start again")
    envelope = get_envelope()
    try:
        try:
            await pending.client.sign_in(
                pending.body.phone,
                body.code,
                phone_code_hash=pending.phone_code_hash,
            )
        except SessionPasswordNeededError:
            if not body.password:
                raise HTTPException(428, "password_required") from None
            await pending.client.sign_in(password=body.password)
        me = await pending.client.get_me()
        session_string = pending.client.session.save()
    except HTTPException:
        raise
    except Exception as exc:
        await _disconnect(pending.client)
        _pending.pop(body.login_id, None)
        raise HTTPException(400, f"login failed: {exc}") from exc
    await _disconnect(pending.client)
    _pending.pop(body.login_id, None)

    app_row = (
        await session.execute(
            select(TelegramApp).where(
                TelegramApp.api_id == pending.body.api_id,
                TelegramApp.label == f"{pending.body.label} (app)",
            )
        )
    ).scalar_one_or_none()
    if app_row is None:
        app_row = TelegramApp(
            label=f"{pending.body.label} (app)",
            api_id=pending.body.api_id,
            api_hash_enc=envelope.encrypt(pending.body.api_hash),
        )
        session.add(app_row)
        await session.flush()

    tg = TgSession(
        label=pending.body.label,
        app_id=app_row.id,
        session_string_enc=envelope.encrypt(session_string),
        phone_masked=pending.phone_masked,
        tg_user_id=getattr(me, "id", None),
        role=TgSessionRole.CRAWLER,
        status=TgSessionStatus.ACTIVE,
    )
    session.add(tg)
    await session.commit()
    return _out(tg)


@router.patch("/{session_id}", response_model=SessionOut)
async def update_session(
    session_id: str, body: SessionPatch, session: Db, _user: Manager
) -> SessionOut:
    row = await session.get(TgSession, uuid.UUID(session_id))
    if not row:
        raise HTTPException(404, "session not found")
    if body.label is not None:
        row.label = body.label
    if body.enabled is not None:
        if body.enabled and row.status == TgSessionStatus.DISABLED:
            row.status = TgSessionStatus.ACTIVE
        elif not body.enabled and row.status != TgSessionStatus.DISABLED:
            row.status = TgSessionStatus.DISABLED
    await session.commit()
    return _out(row)
