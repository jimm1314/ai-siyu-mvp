"""本地/测试环境专用路由：模拟买家下单与模拟支付事件回调。

只在 local/test 环境由 main.py 按 settings.is_local 条件 include；
路由内部再做一次环境自检，防止误注册到非本地环境。
"""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from siyu_application.idempotency import request_fingerprint
from siyu_application.identity import Principal
from siyu_application.orders import create_test_order
from siyu_application.payments import process_test_payment
from siyu_domain.errors import not_found

from ..deps import get_principal, get_session, get_trace_id

router = APIRouter(prefix="/api/v1", tags=["test-payments"])


def _ensure_local(request: Request) -> None:
    settings = getattr(request.app.state, "settings", None)
    if settings is None or not settings.is_local:
        raise not_found()


class TestOrderCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_version_id: uuid.UUID
    buyer_id: str = Field(min_length=1, max_length=120)
    external_order_id: str | None = Field(default=None, max_length=120)
    channel: str = Field(default="xiaohongshu", min_length=1, max_length=60)
    merchant_id: str = Field(default="mock-shop", min_length=1, max_length=80)


class TestPaymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=1, max_length=120)
    order_id: uuid.UUID
    amount_fen: int = Field(ge=0)
    currency: str = Field(min_length=3, max_length=3)
    type: Literal["paid", "refunded"]


@router.post("/test/orders")
def post_test_order(
    body: TestOrderCreateRequest,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> JSONResponse:
    _ensure_local(request)
    buyer_id = body.buyer_id.strip()
    channel = body.channel.strip()
    merchant_id = body.merchant_id.strip()
    external_order_id = (body.external_order_id or "").strip() or None
    request_hash = request_fingerprint(
        "POST",
        "/api/v1/test/orders",
        {
            "product_version_id": str(body.product_version_id),
            "buyer_id": buyer_id,
            "external_order_id": external_order_id,
            "channel": channel,
            "merchant_id": merchant_id,
        },
    )
    status, payload = create_test_order(
        session,
        principal,
        product_version_id=body.product_version_id,
        buyer_id=buyer_id,
        external_order_id=external_order_id,
        channel=channel,
        merchant_id=merchant_id,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        trace_id=trace_id,
    )
    session.commit()
    return JSONResponse(status_code=status, content={"trace_id": trace_id, **payload})


@router.post("/test/payments")
def post_test_payment(
    body: TestPaymentRequest,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> JSONResponse:
    _ensure_local(request)
    event_id = body.event_id.strip()
    currency = body.currency.strip().upper()
    request_hash = request_fingerprint(
        "POST",
        "/api/v1/test/payments",
        {
            "event_id": event_id,
            "order_id": str(body.order_id),
            "amount_fen": body.amount_fen,
            "currency": currency,
            "type": body.type,
        },
    )
    status, payload = process_test_payment(
        session,
        request.app.state.storage,
        principal,
        event_id=event_id,
        order_id=body.order_id,
        amount_fen=body.amount_fen,
        currency=currency,
        event_type=body.type,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        trace_id=trace_id,
    )
    session.commit()
    return JSONResponse(status_code=status, content={"trace_id": trace_id, **payload})
