"""当前身份与角色。"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from siyu_application.identity import Principal

from ..deps import get_principal, get_trace_id

router = APIRouter(prefix="/api/v1", tags=["identity"])


@router.get("/me")
def me(principal: Principal = Depends(get_principal), trace_id: str = Depends(get_trace_id)) -> dict:
    return {"trace_id": trace_id, "user": principal.as_dict()}
