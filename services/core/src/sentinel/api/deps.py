"""FastAPI dependencies: DB sessions, bearer auth, RBAC gates."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import Annotated, Any

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.auth.rbac import Permission, has_permission
from sentinel.auth.service import validate_session
from sentinel.crypto.envelope import Envelope, load_master_key
from sentinel.storage.database import AsyncDatabase, User

_db: AsyncDatabase | None = None
_envelope: Envelope | None = None


def init_app_state(db: AsyncDatabase, envelope: Envelope | None) -> None:
    global _db, _envelope
    _db = db
    _envelope = envelope or Envelope(load_master_key())


async def get_db() -> AsyncIterator[AsyncSession]:
    assert _db is not None, "app not initialized"
    async with _db.session_factory() as session:
        yield session


def get_envelope() -> Envelope:
    assert _envelope is not None
    return _envelope


async def get_current_user(
    session: Annotated[AsyncSession, Depends(get_db)],
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token")
    token = authorization.split(" ", 1)[1].strip()
    valid = await validate_session(session, token)
    if not valid:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid session")
    user, _sess = valid
    return user


def require(permission: Permission) -> Callable[..., Any]:
    async def _check(
        user: Annotated[User, Depends(get_current_user)],
    ) -> User:
        if not has_permission(user, permission):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, f"requires {permission}"
            )
        return user

    return _check
