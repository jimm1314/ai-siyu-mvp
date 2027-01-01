"""发布包路由：导出（prepare）、回填（confirm）与详情。写请求必须带 Idempotency-Key。"""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from siyu_application.idempotency import request_fingerprint
from siyu_application.identity import Principal
from siyu_application.publications import (
    confirm_publication,
    get_publication,
    list_publications,
    prepare_publication,
    read_publication_card,
    read_publication_package,
)
from ..deps import get_principal, get_session, get_trace_id

router = APIRouter(prefix="/api/v1", tags=["publications"])


class PublicationPrepareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    draft_id: uuid.UUID
    product_version_id: uuid.UUID
    channel: str = Field(min_length=1, max_length=60)
    account_alias: str = Field(min_length=1, max_length=80)


class PublicationConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    artifact_url: str | None = Field(default=None, max_length=500)
    receipt: str | None = None
    outcome: Literal["submitted", "timeout"] | None = None
    manual_verified: bool = False
    version: int | None = Field(default=None, ge=1)


@router.post("/publications/prepare")
def post_publication_prepare(
    body: PublicationPrepareRequest,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> JSONResponse:
    path = "/api/v1/publications/prepare"
    request_hash = request_fingerprint(
        "POST",
        path,
        {
            "draft_id": str(body.draft_id),
            "product_version_id": str(body.product_version_id),
            "channel": body.channel.strip(),
            "account_alias": body.account_alias.strip(),
        },
    )
    status, payload = prepare_publication(
        session,
        request.app.state.storage,
        principal,
        draft_id=body.draft_id,
        product_version_id=body.product_version_id,
        channel=body.channel,
        account_alias=body.account_alias,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        trace_id=trace_id,
        route=f"POST {path}",
    )
    session.commit()
    return JSONResponse(status_code=status, content={"trace_id": trace_id, **payload})


@router.post("/publications/{publication_id}/confirm")
def post_publication_confirm(
    publication_id: uuid.UUID,
    body: PublicationConfirmRequest,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> JSONResponse:
    path = f"/api/v1/publications/{publication_id}/confirm"
    request_hash = request_fingerprint(
        "POST",
        path,
        {
            "artifact_url": (body.artifact_url or "").strip(),
            "receipt": (body.receipt or "").strip(),
            "outcome": body.outcome,
            "manual_verified": body.manual_verified,
            "version": body.version,
        },
    )
    status, payload = confirm_publication(
        session,
        principal,
        publication_id=publication_id,
        artifact_url=body.artifact_url,
        receipt=body.receipt,
        outcome=body.outcome,
        manual_verified=body.manual_verified,
        version=body.version,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        trace_id=trace_id,
        route=f"POST {path}",
    )
    session.commit()
    return JSONResponse(status_code=status, content={"trace_id": trace_id, **payload})


@router.get("/publications/{publication_id}")
def get_publication_detail(
    publication_id: uuid.UUID,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
) -> dict:
    return {
        "trace_id": trace_id,
        **get_publication(session, principal, publication_id),
    }


@router.get("/publications")
def get_publications(
    draft_id: uuid.UUID | None = None,
    status: str | None = None,
    limit: int = 50,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
) -> dict:
    return {
        "trace_id": trace_id,
        "items": list_publications(
            session, principal, draft_id=draft_id, status=status, limit=limit
        ),
    }


@router.get("/publications/{publication_id}/package")
def get_publication_package(
    publication_id: uuid.UUID,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> Response:
    data, filename = read_publication_package(
        session, request.app.state.storage, principal, publication_id
    )
    return Response(
        content=data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/publications/{publication_id}/cards/{index}")
def get_publication_card(
    publication_id: uuid.UUID,
    index: int,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> Response:
    data = read_publication_card(
        session, request.app.state.storage, principal, publication_id, index
    )
    return Response(
        content=data,
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=60"},
    )
