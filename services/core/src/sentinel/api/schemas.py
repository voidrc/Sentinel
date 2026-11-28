"""Response models for the admin API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    token: str
    username: str
    role: str
    expires_at: datetime | None = None


class UserOut(BaseModel):
    id: str
    username: str
    role: str
    is_active: bool
    last_login_at: datetime | None = None


class SearchOut(BaseModel):
    state: Literal["stopped", "running", "paused", "stopping", "failed"]
    started_at: datetime | None = None
    last_error: str | None = None
    mode: Literal["list", "brute_force", "both"] = "both"


class SearchModeIn(BaseModel):
    mode: Literal["list", "brute_force", "both"]


class TargetOut(BaseModel):
    id: str
    handle: str
    tg_id: int | None
    username: str | None
    display_name: str | None
    bio: str | None
    status: str
    score: float | None
    band: str | None
    first_seen_at: datetime | None = None


class StatsOut(BaseModel):
    targets: int
    suspects: int
    runs: int


class RunOut(BaseModel):
    id: str
    name: str
    desired_state: str
    actual_state: str | None
    started_at: datetime | None
    stats: dict[str, Any]
