"""健康检查：/health/live 与 /health/ready（不在 /api/v1 前缀下）。"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from siyu_application.health import build_ready_report

from ..deps import get_session, get_trace_id

router = APIRouter(tags=["health"])


@router.get("/health/live")
def live(trace_id: str = Depends(get_trace_id)) -> dict:
    return {"status": "alive", "trace_id": trace_id}


@router.get("/health/ready")
def ready(
    request: Request,
    session: Session = Depends(get_session),
    trace_id: str = Depends(get_trace_id),
) -> JSONResponse:
    settings = request.app.state.settings
    alembic_ini = Path(request.app.state.alembic_ini)
    report = build_ready_report(
        session,
        alembic_ini=alembic_ini,
        storage_dir=Path(settings.storage_dir),
        worker_stale_seconds=settings.worker_heartbeat_stale_seconds,
    )
    payload = {"trace_id": trace_id, **report.as_dict()}
    return JSONResponse(status_code=200 if report.ready else 503, content=payload)
