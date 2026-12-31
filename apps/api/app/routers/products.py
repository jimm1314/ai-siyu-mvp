"""商品与商品版本路由：创建商品、创建版本（multipart，含交付文件）、锁定与预览。"""

from __future__ import annotations

import hashlib
import uuid

from fastapi import APIRouter, Depends, File, Form, Header, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from siyu_application.idempotency import execute_idempotent, request_fingerprint
from siyu_application.identity import Principal
from siyu_application.products import (
    create_product,
    create_product_version,
    list_products,
    list_versions,
    lock_version,
    preview_version,
)

from ..deps import get_principal, get_session, get_trace_id

router = APIRouter(prefix="/api/v1", tags=["products"])


class ProductCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)


@router.post("/products")
def post_product(
    body: ProductCreateRequest,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> JSONResponse:
    request_hash = request_fingerprint("POST", "/api/v1/products", {"title": body.title.strip()})

    def operation() -> tuple[int, dict]:
        return create_product(session, principal, title=body.title, trace_id=trace_id)

    status, payload = execute_idempotent(
        session,
        workspace_id=principal.workspace_id,
        route="POST /api/v1/products",
        key=idempotency_key,
        request_hash=request_hash,
        operation=operation,
    )
    session.commit()
    return JSONResponse(status_code=status, content={"trace_id": trace_id, **payload})


@router.get("/products")
def get_products(
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
) -> dict:
    return {"trace_id": trace_id, "items": list_products(session, principal)}


@router.post("/products/{product_id}/versions")
async def post_product_version(
    product_id: uuid.UUID,
    request: Request,
    asset_ids: list[uuid.UUID] = Form(...),
    price_fen: int = Form(...),
    currency: str = Form(default="CNY"),
    delivery_file: UploadFile | None = File(default=None),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> JSONResponse:
    delivery_bytes = await delivery_file.read() if delivery_file is not None else None
    delivery_name = delivery_file.filename if delivery_file is not None else None
    request_hash = request_fingerprint(
        "POST",
        f"/api/v1/products/{product_id}/versions",
        {
            "asset_ids": sorted(str(a) for a in asset_ids),
            "price_fen": price_fen,
            "currency": currency.upper(),
            "delivery_sha256": hashlib.sha256(delivery_bytes).hexdigest() if delivery_bytes else "",
        },
    )

    def operation() -> tuple[int, dict]:
        return create_product_version(
            session,
            request.app.state.storage,
            principal,
            product_id=product_id,
            asset_ids=asset_ids,
            price_fen=price_fen,
            currency=currency,
            delivery_filename=delivery_name,
            delivery_bytes=delivery_bytes,
            trace_id=trace_id,
        )

    status, payload = execute_idempotent(
        session,
        workspace_id=principal.workspace_id,
        route=f"POST /api/v1/products/{product_id}/versions",
        key=idempotency_key,
        request_hash=request_hash,
        operation=operation,
    )
    session.commit()
    return JSONResponse(status_code=status, content={"trace_id": trace_id, **payload})


@router.get("/products/{product_id}/versions")
def get_product_versions(
    product_id: uuid.UUID,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
) -> dict:
    return {"trace_id": trace_id, "items": list_versions(session, principal, product_id)}


@router.post("/products/{product_id}/versions/{version_id}/lock")
def post_lock_version(
    product_id: uuid.UUID,
    version_id: uuid.UUID,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    revision: int | None = None,
) -> JSONResponse:
    request_hash = request_fingerprint(
        "POST",
        f"/api/v1/products/{product_id}/versions/{version_id}/lock",
        {"revision": revision},
    )

    def operation() -> tuple[int, dict]:
        return lock_version(
            session,
            principal,
            product_id=product_id,
            version_id=version_id,
            version=revision,
            trace_id=trace_id,
        )

    status, payload = execute_idempotent(
        session,
        workspace_id=principal.workspace_id,
        route=f"POST /api/v1/products/{product_id}/versions/{version_id}/lock",
        key=idempotency_key,
        request_hash=request_hash,
        operation=operation,
    )
    session.commit()
    return JSONResponse(status_code=status, content={"trace_id": trace_id, **payload})


@router.get("/products/{product_id}/versions/{version_id}/preview")
def get_version_preview(
    product_id: uuid.UUID,
    version_id: uuid.UUID,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
) -> dict:
    return {
        "trace_id": trace_id,
        **preview_version(session, principal, product_id=product_id, version_id=version_id),
    }
