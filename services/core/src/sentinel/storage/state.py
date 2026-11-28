"""Track processing state and suspected stores."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.storage.database import Candidate, CandidateState, Target, TargetStatus


class ProcessingState:
    """Simple state manager for handles and suspected stores."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _rollback_if_needed(self) -> None:
        """Recover from a failed transaction before running a new operation."""
        try:
            await self.session.rollback()
        except Exception:
            pass

    async def is_processed(self, handle: str) -> bool:
        await self._rollback_if_needed()
        result = await self.session.execute(select(Target).where(Target.handle == handle))
        return result.scalar_one_or_none() is not None

    async def mark_processed(
        self,
        handle: str,
        status: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        await self._rollback_if_needed()
        metadata = metadata or {}
        result = await self.session.execute(select(Target).where(Target.handle == handle))
        row = result.scalar_one_or_none()
        target_status = TargetStatus(status)
        if row:
            row.status = target_status
            row.updated_at = datetime.now(UTC).replace(tzinfo=None)
            row.username = metadata.get("username") or row.username
            row.display_name = metadata.get("display_name") or row.display_name
            row.bio = metadata.get("bio") or row.bio
            row.tg_id = metadata.get("entity_id") or row.tg_id
            row.is_bot = metadata.get("is_bot", row.is_bot)
        else:
            self.session.add(
                Target(
                    handle=handle,
                    username=metadata.get("username"),
                    display_name=metadata.get("display_name"),
                    bio=metadata.get("bio"),
                    tg_id=metadata.get("entity_id"),
                    is_bot=metadata.get("is_bot", False),
                    status=target_status,
                )
            )
        candidate = await self.session.execute(select(Candidate).where(Candidate.handle == handle))
        cand = candidate.scalar_one_or_none()
        if cand:
            cand.state = CandidateState.DONE
        await self.session.commit()

    async def add_suspected_store(self, handle: str, reason: str) -> None:
        await self._rollback_if_needed()
        result = await self.session.execute(select(Target).where(Target.handle == handle))
        target = result.scalar_one_or_none()
        if not target:
            return

        del reason  # reason kept in logs only; DB stores the status
        target.status = TargetStatus.SUSPECTED
        await self.session.commit()
