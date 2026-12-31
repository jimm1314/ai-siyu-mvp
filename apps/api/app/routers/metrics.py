"""指标路由：导入（upsert）与按窗口汇总真实指标。写请求必须带 Idempotency-Key。"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from siyu_application.idempotency import request_fingerprint
from siyu_application.identity import Principal
from siyu_application.metrics import metrics_summary, record_metric

from ..deps import get_principal, get_session, get_trace_id

router = APIRouter(prefix="/api/v1", tags=["metrics"])


class MetricImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    work_id: str = Field(min_length=1, max_length=120)
    window: Literal["24h", "72h", "7d"]
    visitors: int = Field(ge=0)
    orders: int = Field(ge=0)
    source: Literal["channel", "manual", "test"]


@router.post("/metrics")
def post_metric(
    body: MetricImportRequest,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> JSONResponse:
    path = "/api/v1/metrics"
    request_hash = request_fingerprint(
        "POST",
        path,
        {
            "work_id": body.work_id.strip(),
            "window": body.window,
            "visitors": body.visitors,
            "orders": body.orders,
            "source": body.source,
        },
    )
    status, payload = record_metric(
        session,
        principal,
        work_id=body.work_id,
        window=body.window,
        visitors=body.visitors,
        orders=body.orders,
        source=body.source,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        trace_id=trace_id,
        route=f"POST {path}",
    )
    session.commit()
    return JSONResponse(status_code=status, content={"trace_id": trace_id, **payload})


@router.get("/metrics/summary")
def get_metric_summary(
    work_id: str,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
) -> dict:
    return {"trace_id": trace_id, **metrics_summary(session, principal, work_id=work_id)}
