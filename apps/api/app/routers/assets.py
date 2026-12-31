"""资料路由：上传（multipart）、列表、详情、逐页预览。写请求必须带 Idempotency-Key。"""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, Header, Request, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from siyu_application.assets import get_asset, list_assets, preview_page, upload_asset
from siyu_application.idempotency import execute_idempotent, request_fingerprint
from siyu_application.identity import Principal
from siyu_domain.rights import Rights

from ..deps import get_principal, get_session, get_trace_id

router = APIRouter(prefix="/api/v1", tags=["assets"])


@router.post("/assets")
async def post_asset(
    request: Request,
    file: UploadFile = File(...),
    rights: Rights = Form(...),
    evidence: str | None = Form(default=None),
    expires_at: str | None = Form(default=None),
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> JSONResponse:
    data = await file.read()
    parsed_expiry: datetime | None = None
    if expires_at:
        parsed_expiry = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
        if parsed_expiry.tzinfo is None:
            from datetime import timezone

            parsed_expiry = parsed_expiry.replace(tzinfo=timezone.utc)
    request_hash = request_fingerprint(
        "POST",
        "/api/v1/assets",
        {
            "sha256": __import__("hashlib").sha256(data).hexdigest(),
            "rights": rights.value,
            "evidence": (evidence or "").strip(),
            "expires_at": parsed_expiry.isoformat() if parsed_expiry else "",
        },
    )

    def operation() -> tuple[int, dict]:
        return upload_asset(
            session,
            request.app.state.storage,
            principal,
            filename=file.filename or "upload.bin",
            content_type=file.content_type or "application/octet-stream",
            data=data,
            rights=rights,
            evidence_key=evidence,
            expires_at=parsed_expiry,
            trace_id=trace_id,
        )

    status, payload = execute_idempotent(
        session,
        workspace_id=principal.workspace_id,
        route="POST /api/v1/assets",
        key=idempotency_key,
        request_hash=request_hash,
        operation=operation,
    )
    session.commit()
    return JSONResponse(status_code=status, content={"trace_id": trace_id, **payload})


@router.get("/assets")
def get_assets(
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
    rights: Rights | None = None,
) -> dict:
    return {"trace_id": trace_id, "items": list_assets(session, principal, rights)}


@router.get("/assets/{asset_id}")
def get_asset_detail(
    asset_id: uuid.UUID,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
) -> dict:
    return {"trace_id": trace_id, "asset": get_asset(session, principal, asset_id)}


@router.get("/assets/{asset_id}/pages/{page_no}")
def get_asset_page(
    asset_id: uuid.UUID,
    page_no: int,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
) -> dict:
    return {"trace_id": trace_id, **preview_page(session, principal, asset_id, page_no)}
