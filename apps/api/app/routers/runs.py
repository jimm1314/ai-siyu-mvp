"""生成任务路由：POST /runs（202）、GET /runs/{id}、GET /runs/{id}/draft。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from siyu_application.idempotency import request_fingerprint
from siyu_application.identity import Principal
from siyu_application.runs import create_run, get_draft, get_run, list_runs
from ..deps import get_principal, get_session, get_trace_id

router = APIRouter(prefix="/api/v1", tags=["runs"])


class RunCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_version_id: uuid.UUID
    audience: str = Field(min_length=1, max_length=120)
    channel: str = Field(min_length=1, max_length=60)
    mode: str = "dry_run"


@router.post("/runs")
def post_run(
    body: RunCreateRequest,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> JSONResponse:
    request_hash = request_fingerprint(
        "POST",
        "/api/v1/runs",
        {
            "product_version_id": str(body.product_version_id),
            "audience": body.audience.strip(),
            "channel": body.channel.strip(),
            "mode": body.mode,
        },
    )
    status, payload = create_run(
        session,
        principal,
        product_version_id=body.product_version_id,
        audience=body.audience,
        channel=body.channel,
        mode=body.mode,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        trace_id=trace_id,
    )
    session.commit()
    return JSONResponse(status_code=status, content={"trace_id": trace_id, **payload})



@router.get("/runs")
def get_runs(
    status: str | None = None,
    limit: int = 50,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
) -> dict:
    return {
        "trace_id": trace_id,
        "items": list_runs(session, principal, status=status, limit=limit),
    }

@router.get("/runs/{run_id}")
def get_run_detail(
    run_id: uuid.UUID,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
) -> dict:
    return {"trace_id": trace_id, **get_run(session, principal, run_id)}


@router.get("/runs/{run_id}/draft")
def get_run_draft(
    run_id: uuid.UUID,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
) -> dict:
    return {"trace_id": trace_id, **get_draft(session, principal, run_id)}
