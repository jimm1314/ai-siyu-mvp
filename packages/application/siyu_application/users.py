"""用户与角色用例：只有管理员可改角色；敏感操作写审计日志并带 trace_id。"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from siyu_domain.errors import not_found, version_conflict
from siyu_domain.roles import Permission, Role
from siyu_persistence.repositories import AuditRepository, UserRepository

from .idempotency import execute_idempotent
from .identity import Principal


def list_users(session: Session, principal: Principal) -> list[dict]:
    principal.require(Permission.USER_MANAGE)
    users = UserRepository(session).list_in_workspace(principal.workspace_id)
    return [
        {
            "user_id": str(user.id),
            "email": user.email,
            "display_name": user.display_name,
            "role": user.role,
            "status": user.status,
            "version": user.version,
        }
        for user in users
    ]


def change_user_role(
    session: Session,
    *,
    principal: Principal,
    target_user_id: uuid.UUID,
    new_role: Role,
    version: int,
    idempotency_key: str | None,
    request_hash: str,
    trace_id: str,
    route: str,
) -> tuple[int, dict]:
    principal.require(Permission.USER_MANAGE)
    users = UserRepository(session)
    target = users.get_in_workspace(principal.workspace_id, target_user_id)
    if target is None:
        raise not_found("用户不存在或不在当前工作空间")

    def operation() -> tuple[int, dict]:
        before = {"role": target.role, "version": target.version}
        changed = users.update_role_if_version_matches(
            workspace_id=principal.workspace_id,
            user_id=target.id,
            version=version,
            role=new_role.value,
        )
        if changed == 0:
            raise version_conflict()
        session.refresh(target)
        after = {"role": target.role, "version": target.version}
        AuditRepository(session).add(
            workspace_id=principal.workspace_id,
            actor_id=principal.user_id,
            action="user.role_changed",
            object_type="user",
            object_id=str(target.id),
            before_state=before,
            after_state=after,
            trace_id=trace_id,
        )
        return 200, {"user_id": str(target.id), "role": target.role, "version": target.version}

    return execute_idempotent(
        session,
        workspace_id=principal.workspace_id,
        route=route,
        key=idempotency_key,
        request_hash=request_hash,
        operation=operation,
    )


def list_audit_logs(session: Session, principal: Principal, limit: int = 100) -> list[dict]:
    principal.require(Permission.AUDIT_READ)
    logs = AuditRepository(session).list_in_workspace(principal.workspace_id, limit=limit)
    return [
        {
            "id": str(log.id),
            "actor_id": str(log.actor_id) if log.actor_id else None,
            "action": log.action,
            "object_type": log.object_type,
            "object_id": log.object_id,
            "before_state": log.before_state,
            "after_state": log.after_state,
            "trace_id": log.trace_id,
            "created_at": log.created_at.isoformat(),
        }
        for log in logs
    ]
