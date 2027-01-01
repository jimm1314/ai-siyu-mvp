"""内容审核路由：草稿列表与详情、审核批准/驳回、修订。写请求必须带 Idempotency-Key。"""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from siyu_application.idempotency import request_fingerprint
from siyu_application.identity import Principal
from siyu_application.review import get_draft, list_drafts, review_draft, revise_draft

from ..deps import get_principal, get_session, get_trace_id

router = APIRouter(prefix="/api/v1", tags=["review"])


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=1)
    decision: Literal["approve", "reject"]
    reason: str = ""


class SlidePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int = Field(ge=1, le=4)
    heading: str = Field(max_length=200)
    text: str = Field(max_length=5000)


class ContentPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    titles: list[str] | None = None
    body: str | None = None
    slides: list[SlidePatch] | None = None
    tags: list[str] | None = None


class ReviseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=1)
    content: ContentPatch


@router.post("/drafts/{draft_id}/review")
def post_draft_review(
    draft_id: uuid.UUID,
    body: ReviewRequest,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> JSONResponse:
    path = f"/api/v1/drafts/{draft_id}/review"
    request_hash = request_fingerprint(
        "POST",
        path,
        {
            "revision": body.revision,
            "decision": body.decision,
            "reason": body.reason.strip(),
        },
    )
    status, payload = review_draft(
        session,
        principal,
        draft_id=draft_id,
        revision=body.revision,
        decision=body.decision,
        reason=body.reason,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        trace_id=trace_id,
        route=f"POST {path}",
    )
    session.commit()
    return JSONResponse(status_code=status, content={"trace_id": trace_id, **payload})


@router.post("/drafts/{draft_id}/revise")
def post_draft_revise(
    draft_id: uuid.UUID,
    body: ReviseRequest,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> JSONResponse:
    path = f"/api/v1/drafts/{draft_id}/revise"
    content_payload = body.content.model_dump(exclude_unset=True)
    request_hash = request_fingerprint(
        "POST",
        path,
        {"revision": body.revision, "content": content_payload},
    )
    status, payload = revise_draft(
        session,
        principal,
        draft_id=draft_id,
        revision=body.revision,
        content_patch=content_payload,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        trace_id=trace_id,
        route=f"POST {path}",
    )
    session.commit()
    return JSONResponse(status_code=status, content={"trace_id": trace_id, **payload})


@router.get("/drafts")
def get_draft_list(
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
) -> dict:
    """待审队列：操作员或审核人可见的草稿摘要列表（工作空间内）。"""
    return {"trace_id": trace_id, "items": list_drafts(session, principal)}


@router.get("/drafts/{draft_id}")
def get_draft_detail(
    draft_id: uuid.UUID,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
) -> dict:
    return {"trace_id": trace_id, **get_draft(session, principal, draft_id)}
