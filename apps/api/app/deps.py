"""FastAPI 依赖：会话、身份、trace_id。"""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from siyu_application.identity import Principal, authenticate

from .trace import current_trace_id


def get_session(request: Request) -> Iterator[Session]:
    session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()


def get_trace_id() -> str:
    return current_trace_id()


def _bearer_token(request: Request) -> str | None:
    header = request.headers.get("Authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return None


def get_principal(request: Request, session: Session = Depends(get_session)) -> Principal:
    settings = request.app.state.settings
    allow_demo = bool(settings.is_local and settings.demo_tokens_enabled)
    return authenticate(session, _bearer_token(request), allow_demo_tokens=allow_demo)
