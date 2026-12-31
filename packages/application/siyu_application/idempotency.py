"""写请求幂等：同工作空间、同路由、同键且同请求体返回原结果；同键不同参返回 409。"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable

from sqlalchemy.orm import Session

from siyu_domain.errors import AppError, ErrorCode
from siyu_persistence.repositories import IdempotencyRepository


def request_fingerprint(method: str, path: str, body: object) -> str:
    payload = json.dumps(
        {"method": method.upper(), "path": path, "body": body},
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def execute_idempotent(
    session: Session,
    *,
    workspace_id: uuid.UUID,
    route: str,
    key: str | None,
    request_hash: str,
    operation: Callable[[], tuple[int, dict]],
) -> tuple[int, dict]:
    if not key:
        raise AppError(
            422,
            ErrorCode.IDEMPOTENCY_KEY_REQUIRED,
            "写请求必须携带 Idempotency-Key",
        )
    repo = IdempotencyRepository(session)
    existing = repo.get(workspace_id, route, key)
    if existing is not None:
        if existing.request_hash != request_hash:
            raise AppError(
                409,
                ErrorCode.IDEMPOTENCY_KEY_CONFLICT,
                "同一 Idempotency-Key 携带了不同的请求参数",
            )
        return existing.response_status, dict(existing.response_body)

    status, body = operation()
    repo.add(
        workspace_id=workspace_id,
        route=route,
        key=key,
        request_hash=request_hash,
        response_status=status,
        response_body=body,
    )
    return status, body
