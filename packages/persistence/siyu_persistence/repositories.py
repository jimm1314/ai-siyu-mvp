"""Repository：所有查询都带 workspace_id，跨空间资源不可见（404）。"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .models import AuditLog, IdempotencyKey, User, WorkerHeartbeat


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UserRepository:
    def __init__(self, session: Session):
        self.session = session

    def get_by_token_hash(self, token_hash: str) -> User | None:
        return self.session.scalar(select(User).where(User.token_hash == token_hash))

    def get_in_workspace(self, workspace_id: uuid.UUID, user_id: uuid.UUID) -> User | None:
        return self.session.scalar(
            select(User).where(User.id == user_id, User.workspace_id == workspace_id)
        )

    def list_in_workspace(self, workspace_id: uuid.UUID) -> list[User]:
        return list(
            self.session.scalars(
                select(User).where(User.workspace_id == workspace_id).order_by(User.email)
            )
        )

    def update_role_if_version_matches(
        self, *, workspace_id: uuid.UUID, user_id: uuid.UUID, version: int, role: str
    ) -> int:
        result = self.session.execute(
            update(User)
            .where(
                User.id == user_id,
                User.workspace_id == workspace_id,
                User.version == version,
            )
            .values(role=role, version=User.version + 1)
        )
        return result.rowcount or 0


class IdempotencyRepository:
    def __init__(self, session: Session):
        self.session = session

    def get(self, workspace_id: uuid.UUID, route: str, key: str) -> IdempotencyKey | None:
        return self.session.scalar(
            select(IdempotencyKey).where(
                IdempotencyKey.workspace_id == workspace_id,
                IdempotencyKey.route == route,
                IdempotencyKey.key == key,
            )
        )

    def add(
        self,
        *,
        workspace_id: uuid.UUID,
        route: str,
        key: str,
        request_hash: str,
        response_status: int,
        response_body: dict,
    ) -> IdempotencyKey:
        record = IdempotencyKey(
            id=uuid.uuid4(),
            workspace_id=workspace_id,
            route=route,
            key=key,
            request_hash=request_hash,
            response_status=response_status,
            response_body=response_body,
        )
        self.session.add(record)
        return record


class AuditRepository:
    def __init__(self, session: Session):
        self.session = session

    def add(
        self,
        *,
        workspace_id: uuid.UUID,
        actor_id: uuid.UUID | None,
        action: str,
        object_type: str,
        object_id: str,
        before_state: dict,
        after_state: dict,
        trace_id: str,
    ) -> AuditLog:
        record = AuditLog(
            id=uuid.uuid4(),
            workspace_id=workspace_id,
            actor_id=actor_id,
            action=action,
            object_type=object_type,
            object_id=object_id,
            before_state=before_state,
            after_state=after_state,
            trace_id=trace_id,
        )
        self.session.add(record)
        return record

    def list_in_workspace(self, workspace_id: uuid.UUID, limit: int = 100) -> list[AuditLog]:
        return list(
            self.session.scalars(
                select(AuditLog)
                .where(AuditLog.workspace_id == workspace_id)
                .order_by(AuditLog.created_at.desc())
                .limit(limit)
            )
        )


class HeartbeatRepository:
    def __init__(self, session: Session):
        self.session = session

    def upsert(self, worker_id: str, status: str, detail: dict, now: datetime | None = None) -> None:
        now = now or utcnow()
        existing = self.session.get(WorkerHeartbeat, worker_id)
        if existing is None:
            self.session.add(
                WorkerHeartbeat(worker_id=worker_id, last_seen_at=now, status=status, detail=detail)
            )
        else:
            existing.last_seen_at = now
            existing.status = status
            existing.detail = detail

    def latest(self) -> WorkerHeartbeat | None:
        return self.session.scalar(
            select(WorkerHeartbeat).order_by(WorkerHeartbeat.last_seen_at.desc()).limit(1)
        )

    def fresh(self, stale_after_seconds: int, now: datetime | None = None) -> WorkerHeartbeat | None:
        now = now or utcnow()
        latest = self.latest()
        if latest is None:
            return None
        if latest.last_seen_at < now - timedelta(seconds=stale_after_seconds):
            return None
        return latest


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
