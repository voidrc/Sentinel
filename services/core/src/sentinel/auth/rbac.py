"""Role-based access control for Sentinel."""

from __future__ import annotations

import enum
from collections.abc import Iterable

from sentinel.storage.database import User, UserRole


class Permission(enum.StrEnum):
    TARGET_VIEW = "target:view"
    RUN_VIEW = "run:view"
    RUN_START = "run:start"
    RUN_STOP = "run:stop"
    HANDLE_LIST_MANAGE = "handle_list:manage"
    SESSION_MANAGE = "session:manage"


ROLE_PERMISSIONS: dict[UserRole, frozenset[Permission]] = {
    UserRole.ADMIN: frozenset(Permission),
    UserRole.INVESTIGATOR: frozenset(
        {
            Permission.TARGET_VIEW,
            Permission.RUN_VIEW,
            Permission.RUN_START,
            Permission.RUN_STOP,
            Permission.HANDLE_LIST_MANAGE,
        }
    ),
    UserRole.ANALYST: frozenset(
        {
            Permission.TARGET_VIEW,
            Permission.RUN_VIEW,
        }
    ),
    UserRole.AUDITOR: frozenset(
        {
            Permission.TARGET_VIEW,
            Permission.RUN_VIEW,
        }
    ),
}


def has_permission(user: User, permission: Permission) -> bool:
    if not user.is_active:
        return False
    allowed = ROLE_PERMISSIONS.get(user.role)
    return allowed is not None and permission in allowed


def require_permissions(user: User, permissions: Iterable[Permission]) -> bool:
    return all(has_permission(user, p) for p in permissions)
