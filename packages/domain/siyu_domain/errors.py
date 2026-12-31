"""统一异常与错误码（来源：飞书 02.3 异常约定）。"""

from __future__ import annotations


class ErrorCode:
    UNAUTHENTICATED = "unauthenticated"
    FORBIDDEN = "forbidden"
    NOT_FOUND = "not_found"
    VERSION_CONFLICT = "version_conflict"
    IDEMPOTENCY_KEY_REQUIRED = "idempotency_key_required"
    IDEMPOTENCY_KEY_CONFLICT = "idempotency_key_conflict"
    VALIDATION_FAILED = "validation_failed"
    BUDGET_EXCEEDED = "budget_exceeded"
    DEPENDENCY_UNAVAILABLE = "dependency_unavailable"


class AppError(Exception):
    """业务异常：携带 HTTP 状态、稳定错误码、可重试标记与说明。"""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        retryable: bool = False,
        details: dict | None = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retryable = retryable
        self.details = details or {}


def unauthenticated(message: str = "未登录或凭证无效") -> AppError:
    return AppError(401, ErrorCode.UNAUTHENTICATED, message)


def forbidden(message: str = "角色权限不足") -> AppError:
    return AppError(403, ErrorCode.FORBIDDEN, message)


def not_found(message: str = "资源不存在") -> AppError:
    return AppError(404, ErrorCode.NOT_FOUND, message)


def version_conflict(message: str = "版本冲突，请重新获取当前版本") -> AppError:
    return AppError(409, ErrorCode.VERSION_CONFLICT, message)
