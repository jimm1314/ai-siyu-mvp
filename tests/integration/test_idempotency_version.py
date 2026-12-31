"""幂等与并发语义：同键同参返回原结果、同键异参 409、不重复写审计。"""

from __future__ import annotations

from siyu_application.settings import DEMO_TOKENS
from siyu_persistence.models import AuditLog, User

from ..conftest import auth

ADMIN = auth(DEMO_TOKENS["admin"])


def _target(api, role: str = "operator") -> User:
    with api.session_factory() as session:
        return session.query(User).filter(User.role == role).one()


def test_same_key_same_body_returns_original_result(api) -> None:
    target = _target(api)
    url = f"/api/v1/users/{target.id}/role"
    headers = {**ADMIN, "Idempotency-Key": "k-replay"}
    body = {"role": "reviewer", "version": target.version}

    first = api.client.patch(url, headers=headers, json=body)
    second = api.client.patch(url, headers=headers, json=body)

    assert first.status_code == 200
    assert second.status_code == 200
    # 原结果（角色与版本）被原样回放；trace_id 属于每次请求，各自独立。
    assert second.json()["role"] == first.json()["role"]
    assert second.json()["version"] == first.json()["version"]
    assert second.json()["user_id"] == first.json()["user_id"]
    assert second.json()["trace_id"] != first.json()["trace_id"]
    assert second.headers["X-Trace-Id"] == second.json()["trace_id"]
    with api.session_factory() as session:
        user = session.get(User, target.id)
        assert user.role == "reviewer"
        assert user.version == 2
        assert session.query(AuditLog).count() == 1


def test_same_key_different_body_returns_409(api) -> None:
    target = _target(api)
    url = f"/api/v1/users/{target.id}/role"
    headers = {**ADMIN, "Idempotency-Key": "k-conflict"}
    first = api.client.patch(url, headers=headers, json={"role": "reviewer", "version": 1})
    second = api.client.patch(url, headers=headers, json={"role": "finance", "version": 1})

    assert first.status_code == 200
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "idempotency_key_conflict"
    with api.session_factory() as session:
        assert session.get(User, target.id).role == "reviewer"


def test_key_is_scoped_to_workspace_and_route(api) -> None:
    operator = _target(api, "operator")
    finance = _target(api, "finance")
    headers = {**ADMIN, "Idempotency-Key": "k-shared"}

    first = api.client.patch(
        f"/api/v1/users/{operator.id}/role", headers=headers, json={"role": "reviewer", "version": 1}
    )
    second = api.client.patch(
        f"/api/v1/users/{finance.id}/role", headers=headers, json={"role": "support", "version": 1}
    )

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["user_id"] != second.json()["user_id"]


def test_trace_id_echoes_client_supplied_header(api) -> None:
    response = api.client.get("/health/live", headers={"X-Trace-Id": "trace-abc-123"})
    assert response.status_code == 200
    assert response.headers["X-Trace-Id"] == "trace-abc-123"
    assert response.json()["trace_id"] == "trace-abc-123"
