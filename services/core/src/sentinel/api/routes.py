"""Admin API routers."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.api.deps import get_current_user, get_db, require
from sentinel.api.hub import BroadcastHub
from sentinel.api.schemas import (
    LoginRequest,
    LoginResponse,
    RunOut,
    SearchModeIn,
    SearchOut,
    StatsOut,
    TargetOut,
    UserOut,
)
from sentinel.auth.rbac import Permission, has_permission
from sentinel.auth.service import (
    AccountLockedError,
    InvalidCredentialsError,
    authenticate,
    revoke_session,
)
from sentinel.core.config import SentinelConfig
from sentinel.graph.query import MAX_GRAPH_DEPTH, graph_neighborhood, shared_wallets
from sentinel.pipeline.control import SearchController
from sentinel.storage.database import (
    Band,
    Run,
    Target,
    TargetStatus,
    User,
)

router = APIRouter(prefix="/api")
hub = BroadcastHub()

_config: SentinelConfig | None = None


def init_routes(config: SentinelConfig) -> None:
    global _config
    _config = config


def _cfg() -> SentinelConfig:
    assert _config is not None, "api not initialized"
    return _config


Db = Annotated[AsyncSession, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
TargetViewer = Annotated[User, Depends(require(Permission.TARGET_VIEW))]
RunViewer = Annotated[User, Depends(require(Permission.RUN_VIEW))]


def _target_out(t: Target) -> TargetOut:
    return TargetOut(
        id=str(t.id),
        handle=t.handle,
        tg_id=t.tg_id,
        username=t.username,
        display_name=t.display_name,
        bio=t.bio,
        status=str(t.status),
        score=float(t.score) if t.score is not None else None,
        band=str(t.band) if t.band is not None else None,
        first_seen_at=t.last_seen_at,
    )


# ---- auth ----


@router.post("/auth/login", response_model=LoginResponse)
async def login(body: LoginRequest, session: Db) -> LoginResponse:
    try:
        user, user_session, token = await authenticate(session, body.username, body.password)
        await session.commit()
    except AccountLockedError as exc:
        raise HTTPException(423, "account locked") from exc
    except InvalidCredentialsError as exc:
        raise HTTPException(401, "invalid credentials") from exc
    return LoginResponse(
        token=token,
        username=user.username,
        role=str(user.role),
        expires_at=user_session.expires_at,
    )


@router.post("/auth/logout")
async def logout(
    session: Db,
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, bool]:
    if authorization and authorization.lower().startswith("bearer "):
        await revoke_session(session, authorization.split(" ", 1)[1].strip())
        await session.commit()
    return {"ok": True}


@router.get("/auth/me", response_model=UserOut)
async def me(user: CurrentUser) -> UserOut:
    return UserOut(
        id=str(user.id),
        username=user.username,
        role=str(user.role),
        is_active=user.is_active,
        last_login_at=user.last_login_at,
    )


# ---- targets (search results) ----


@router.get("/targets", response_model=list[TargetOut])
async def list_targets(
    session: Db,
    _user: TargetViewer,
    status: TargetStatus | None = None,
    band: Band | None = None,
    include_suspected: bool = False,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[TargetOut]:
    q = select(Target).order_by(Target.last_seen_at.desc())
    if status == TargetStatus.ACTIVE and include_suspected:
        q = q.where(Target.status.in_([TargetStatus.ACTIVE, TargetStatus.SUSPECTED]))
    elif status:
        q = q.where(Target.status == status)
    if band:
        q = q.where(Target.band == band)
    rows = (await session.execute(q.limit(limit).offset(offset))).scalars().all()
    return [_target_out(t) for t in rows]


@router.get("/targets/{handle}", response_model=TargetOut)
async def get_target(handle: str, session: Db, _user: TargetViewer) -> TargetOut:
    target = (
        await session.execute(select(Target).where(Target.handle == handle))
    ).scalar_one_or_none()
    if not target:
        raise HTTPException(404, "target not found")
    return _target_out(target)


# ---- graph ----


@router.get("/graph/{handle}")
async def graph(
    handle: str,
    session: Db,
    _user: TargetViewer,
    depth: Annotated[int, Query(ge=1, le=MAX_GRAPH_DEPTH)] = 2,
    connection: Literal["all", "wallets", "bio_urls"] = "all",
) -> dict[str, Any]:
    return await graph_neighborhood(session, handle, depth=depth, connection=connection)


@router.get("/graph/wallets/shared")
async def wallets_shared(session: Db, _user: TargetViewer) -> list[dict[str, Any]]:
    return await shared_wallets(session)


# ---- stats / search / runs ----


@router.get("/stats", response_model=StatsOut)
async def stats(session: Db, _user: CurrentUser) -> StatsOut:
    async def count(model: Any, where: Any = None) -> int:
        q = select(func.count()).select_from(model)
        if where is not None:
            q = q.where(where)
        return int((await session.execute(q)).scalar_one())

    return StatsOut(
        targets=await count(Target),
        suspects=await count(Target, Target.status == TargetStatus.SUSPECTED),
        runs=await count(Run),
    )


@router.get("/search", response_model=SearchOut)
async def search_status(request: Request, _user: RunViewer) -> SearchOut:
    controller: SearchController = request.app.state.search
    return SearchOut(**controller.status())


@router.post("/search/{action}", response_model=SearchOut)
async def control_search(
    action: Literal["start", "pause", "resume", "stop"],
    request: Request,
    _session: Db,
    user: CurrentUser,
) -> SearchOut:
    permission = Permission.RUN_START if action in {"start", "resume"} else Permission.RUN_STOP
    if not has_permission(user, permission):
        raise HTTPException(403, f"requires {permission}")
    controller: SearchController = request.app.state.search
    operations = {
        "start": controller.start,
        "pause": controller.pause,
        "resume": controller.resume,
        "stop": controller.stop,
    }
    try:
        status = await operations[action]()
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return SearchOut(**status)


@router.put("/search/mode", response_model=SearchOut)
async def set_search_mode(
    body: SearchModeIn, request: Request, _session: Db, user: CurrentUser
) -> SearchOut:
    if not has_permission(user, Permission.RUN_START):
        raise HTTPException(403, f"requires {Permission.RUN_START}")
    controller: SearchController = request.app.state.search
    try:
        status = await controller.set_mode(body.mode, user)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(503, "could not persist search mode") from exc
    return SearchOut(**status)


@router.get("/runs", response_model=list[RunOut])
async def list_runs(session: Db, _user: RunViewer) -> list[RunOut]:
    rows = (
        (await session.execute(select(Run).order_by(Run.created_at.desc()).limit(50)))
        .scalars()
        .all()
    )
    return [
        RunOut(
            id=str(r.id),
            name=r.name,
            desired_state=str(r.desired_state),
            actual_state=str(r.actual_state) if r.actual_state else None,
            started_at=r.started_at,
            stats=r.stats or {},
        )
        for r in rows
    ]


# ---- websocket ----


@router.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    await hub.connect(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await hub.disconnect(ws)
