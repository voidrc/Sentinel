"""User authentication and session management."""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.auth.passwords import hash_password, needs_rehash, verify_password
from sentinel.storage.database import User, UserRole, UserSession


class AuthError(Exception):
    pass


class AccountLockedError(AuthError):
    pass


class InvalidCredentialsError(AuthError):
    pass


MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15
SESSION_TTL_HOURS = 12


async def create_user(
    session: AsyncSession,
    username: str,
    password: str,
    role: UserRole,
    created_by: User | None = None,
    must_change_password: bool = True,
) -> User:
    existing = await session.execute(select(User).where(User.username == username))
    if existing.scalar_one_or_none():
        raise AuthError("username already exists")
    user = User(
        id=uuid.uuid4(),
        username=username,
        password_hash=hash_password(password),
        role=role,
        created_by=created_by.id if created_by else None,
        must_change_password=must_change_password,
    )
    session.add(user)
    await session.flush()
    return user


async def bootstrap_admin(session: AsyncSession, username: str, password: str) -> User | None:
    await session.execute(select(func.pg_advisory_xact_lock(76483129)))
    result = await session.execute(select(User).where(User.role == UserRole.ADMIN))
    if result.scalars().first():
        return None
    username = username.strip()
    if not username or not password.strip():
        raise AuthError("ADMIN_USERNAME and ADMIN_PASSWORD must be nonblank to create an admin")
    return await create_user(session, username, password, UserRole.ADMIN, must_change_password=True)


async def authenticate(
    session: AsyncSession,
    username: str,
    password: str,
    ip: str | None = None,
    user_agent: str | None = None,
) -> tuple[User, UserSession, str]:
    result = await session.execute(select(User).where(User.username == username))
    user = result.scalar_one_or_none()
    if not user or not user.is_active:
        raise InvalidCredentialsError("invalid credentials")

    now = datetime.now(UTC)
    if user.locked_until and user.locked_until > now.replace(tzinfo=None):
        raise AccountLockedError("account locked")

    if not verify_password(password, user.password_hash):
        user.failed_logins += 1
        if user.failed_logins >= MAX_FAILED_LOGINS:
            user.locked_until = now.replace(tzinfo=None) + timedelta(minutes=LOCKOUT_MINUTES)
        await session.flush()
        raise InvalidCredentialsError("invalid credentials")

    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)

    user.failed_logins = 0
    user.locked_until = None
    user.last_login_at = now.replace(tzinfo=None)

    token = secrets.token_urlsafe(48)
    user_session = UserSession(
        id=uuid.uuid4(),
        user_id=user.id,
        token_hash=_hash_token(token),
        ip=ip,
        user_agent=user_agent,
        expires_at=now.replace(tzinfo=None) + timedelta(hours=SESSION_TTL_HOURS),
    )
    session.add(user_session)
    await session.flush()
    return user, user_session, token


async def validate_session(session: AsyncSession, token: str) -> tuple[User, UserSession] | None:
    token_hash = _hash_token(token)
    result = await session.execute(select(UserSession).where(UserSession.token_hash == token_hash))
    sess = result.scalar_one_or_none()
    if not sess or sess.revoked_at or sess.expires_at < datetime.now(UTC).replace(tzinfo=None):
        return None
    user_result = await session.execute(select(User).where(User.id == sess.user_id))
    user = user_result.scalar_one_or_none()
    if not user or not user.is_active:
        return None
    return user, sess


async def revoke_session(session: AsyncSession, token: str) -> bool:
    token_hash = _hash_token(token)
    result = await session.execute(select(UserSession).where(UserSession.token_hash == token_hash))
    sess = result.scalar_one_or_none()
    if not sess or sess.revoked_at:
        return False
    sess.revoked_at = datetime.now(UTC).replace(tzinfo=None)
    await session.flush()
    return True


def _hash_token(token: str) -> str:
    import hashlib

    return hashlib.sha256(token.encode("utf-8")).hexdigest()
