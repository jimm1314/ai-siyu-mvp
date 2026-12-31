"""应用工厂：创建 FastAPI 实例、挂载路由、统一 trace_id 与错误信封。"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from siyu_adapters.storage import LocalPrivateStorage
from siyu_application.settings import Settings, load_settings
from siyu_domain.errors import AppError, ErrorCode
from siyu_persistence.session import create_db_engine, create_session_factory

from .routers import (
    assets,
    health,
    identity,
    metrics,
    orders,
    products,
    publications,
    review,
    runs,
    test_payments,
    users,
)
from .trace import current_trace_id, new_trace_id, reset_trace_id, set_trace_id

REPO_ROOT = Path(__file__).resolve().parents[3]
STATUS_TO_CODE = {
    400: ErrorCode.VALIDATION_FAILED,
    401: ErrorCode.UNAUTHENTICATED,
    403: ErrorCode.FORBIDDEN,
    404: ErrorCode.NOT_FOUND,
    405: ErrorCode.VALIDATION_FAILED,
    409: ErrorCode.VERSION_CONFLICT,
    422: ErrorCode.VALIDATION_FAILED,
    429: ErrorCode.BUDGET_EXCEEDED,
    503: ErrorCode.DEPENDENCY_UNAVAILABLE,
}


def _error_response(
    status_code: int,
    code: str,
    message: str,
    retryable: bool,
    trace_id: str,
    details: dict | None = None,
) -> JSONResponse:
    error: dict = {"code": code, "message": message, "retryable": retryable, "trace_id": trace_id}
    if details:
        error["details"] = details
    return JSONResponse(
        status_code=status_code,
        content={"error": error, "trace_id": trace_id},
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    settings.assert_safe_for_startup()

    engine = create_db_engine(settings.database_url)
    session_factory = create_session_factory(engine)

    app = FastAPI(title="AI 备考资料运营平台 API", version="0.1.0")
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.storage = LocalPrivateStorage(settings.storage_dir)
    app.state.alembic_ini = settings.alembic_ini or (REPO_ROOT / "alembic.ini")

    @app.middleware("http")
    async def trace_middleware(request: Request, call_next):
        trace_id = request.headers.get("X-Trace-Id") or new_trace_id()
        token = set_trace_id(trace_id)
        try:
            response = await call_next(request)
        finally:
            reset_trace_id(token)
        response.headers["X-Trace-Id"] = trace_id
        return response

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return _error_response(
            exc.status_code, exc.code, exc.message, exc.retryable, current_trace_id(), exc.details
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return _error_response(
            422, ErrorCode.VALIDATION_FAILED, "输入无效", False, current_trace_id()
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = STATUS_TO_CODE.get(exc.status_code, "http_error")
        return _error_response(
            exc.status_code, code, str(exc.detail), exc.status_code >= 500, current_trace_id()
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        return _error_response(
            500, "internal_error", "服务内部错误", True, current_trace_id()
        )

    app.include_router(health.router)
    app.include_router(identity.router)
    app.include_router(users.router)
    app.include_router(assets.router)
    app.include_router(products.router)
    app.include_router(runs.router)
    app.include_router(review.router)
    app.include_router(publications.router)
    app.include_router(metrics.router)
    app.include_router(orders.router)
    if settings.is_local:
        # 测试支付与测试下单路由只在 local/test 注册（生产不暴露）
        app.include_router(test_payments.router)
    return app


def create_local_app() -> FastAPI:
    """uvicorn 入口：app.main:create_local_app --factory。"""
    return create_app()


__all__ = ["create_app", "create_local_app"]
