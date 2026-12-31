"""用户与角色路由：写请求必须带 Idempotency-Key，更新带 version。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from siyu_application.idempotency import request_fingerprint
from siyu_application.identity import Principal
from siyu_application.users import change_user_role, list_audit_logs, list_users
from siyu_domain.roles import Role

from ..deps import get_principal, get_session, get_trace_id

router = APIRouter(prefix="/api/v1", tags=["users"])


class RoleChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Role
    version: int = Field(ge=1)


@router.get("/users")
def get_users(
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
) -> dict:
    return {"trace_id": trace_id, "items": list_users(session, principal)}


@router.patch("/users/{user_id}/role")
def patch_user_role(
    user_id: uuid.UUID,
    body: RoleChangeRequest,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> JSONResponse:
    route = f"PATCH /api/v1/users/{user_id}/role"
    request_hash = request_fingerprint(
        "PATCH", str(request.url.path), {"role": body.role.value, "version": body.version}
    )
    status, payload = change_user_role(
        session,
        principal=principal,
        target_user_id=user_id,
        new_role=body.role,
        version=body.version,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        trace_id=trace_id,
        route=route,
    )
    session.commit()
    return JSONResponse(status_code=status, content={"trace_id": trace_id, **payload})


@router.get("/audit-logs")
def get_audit_logs(
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
    limit: int = 100,
) -> dict:
    return {
        "trace_id": trace_id,
        "items": list_audit_logs(session, principal, limit=max(1, min(limit, 500))),
    }
