"""trace_id 上下文：每个请求一个 trace_id，响应头与响应体都带上。"""

from __future__ import annotations

import uuid
from contextvars import ContextVar

_trace_id_var: ContextVar[str | None] = ContextVar("trace_id", default=None)


def new_trace_id() -> str:
    return uuid.uuid4().hex


def set_trace_id(trace_id: str):
    return _trace_id_var.set(trace_id)


def reset_trace_id(token) -> None:
    _trace_id_var.reset(token)


def current_trace_id() -> str:
    trace_id = _trace_id_var.get()
    if trace_id is None:
        trace_id = new_trace_id()
        _trace_id_var.set(trace_id)
    return trace_id
