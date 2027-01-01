"""订单、交付与下载路由：脱敏查询、触发交付、财务退款、权益下载。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from siyu_application.delivery import deliver_order, download_entitlement
from siyu_application.idempotency import execute_idempotent, request_fingerprint
from siyu_application.identity import Principal
from siyu_application.orders import get_order_detail, list_orders, refund_order
from ..deps import get_principal, get_session, get_trace_id

router = APIRouter(prefix="/api/v1", tags=["orders"])


class OrderRefundRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=500)



@router.get("/orders")
def get_orders(
    status: str | None = None,
    q: str | None = None,
    limit: int = 50,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
) -> dict:
    return {
        "trace_id": trace_id,
        "items": list_orders(session, principal, status=status, q=q, limit=limit),
    }

@router.get("/orders/{order_id}")
def get_order(
    order_id: uuid.UUID,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
) -> dict:
    return {"trace_id": trace_id, **get_order_detail(session, principal, order_id)}


@router.post("/orders/{order_id}/deliveries")
def post_delivery(
    order_id: uuid.UUID,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> JSONResponse:
    request_hash = request_fingerprint("POST", str(request.url.path), {})
    status, payload = execute_idempotent(
        session,
        workspace_id=principal.workspace_id,
        route=f"POST /api/v1/orders/{order_id}/deliveries",
        key=idempotency_key,
        request_hash=request_hash,
        operation=lambda: deliver_order(
            session,
            request.app.state.storage,
            principal,
            order_id=order_id,
            trace_id=trace_id,
        ),
    )
    session.commit()
    return JSONResponse(status_code=status, content={"trace_id": trace_id, **payload})


@router.post("/orders/{order_id}/refund")
def post_refund(
    order_id: uuid.UUID,
    body: OrderRefundRequest,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> JSONResponse:
    reason = body.reason.strip()
    request_hash = request_fingerprint("POST", str(request.url.path), {"reason": reason})
    status, payload = refund_order(
        session,
        principal,
        order_id=order_id,
        reason=reason,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        trace_id=trace_id,
    )
    session.commit()
    return JSONResponse(status_code=status, content={"trace_id": trace_id, **payload})


@router.get("/entitlements/{entitlement_id}/download")
def get_entitlement_download(
    entitlement_id: uuid.UUID,
    request: Request,
    buyer_id: str | None = Query(default=None),
    x_buyer_id: str | None = Header(default=None, alias="X-Buyer-Id"),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
) -> Response:
    effective_buyer = buyer_id if buyer_id is not None else x_buyer_id
    data = download_entitlement(
        session,
        request.app.state.storage,
        principal,
        entitlement_id=entitlement_id,
        buyer_id=effective_buyer,
        trace_id=trace_id,
    )
    session.commit()
    return Response(content=data, media_type="application/octet-stream")
