"""身份、角色与工作空间隔离集成测试。"""

from __future__ import annotations

import uuid

from sqlalchemy import text

from siyu_application.settings import DEMO_TOKENS
from siyu_persistence.models import User, Workspace
from siyu_persistence.repositories import hash_token

from ..conftest import auth

ADMIN = auth(DEMO_TOKENS["admin"])
OPERATOR = auth(DEMO_TOKENS["operator"])
REVIEWER = auth(DEMO_TOKENS["reviewer"])


def _user_by_role(api, role: str) -> User:
    with api.session_factory() as session:
        return session.query(User).filter(User.role == role).one()


def test_me_requires_token(api) -> None:
    response = api.client.get("/api/v1/me")
    assert response.status_code == 401
    body = response.json()
    assert body["error"]["code"] == "unauthenticated"
    assert body["error"]["retryable"] is False
    assert body["error"]["trace_id"] == body["trace_id"]
    assert response.headers["X-Trace-Id"] == body["trace_id"]


def test_invalid_token_is_rejected(api) -> None:
    response = api.client.get("/api/v1/me", headers=auth("not-a-real-token"))
    assert response.status_code == 401


def test_me_derives_workspace_from_identity(api) -> None:
    response = api.client.get("/api/v1/me", headers=OPERATOR)
    assert response.status_code == 200
    user = response.json()["user"]
    assert user["role"] == "operator"
    assert user["workspace_id"] == str(
        __import__("app.seed_demo", fromlist=["WORKSPACE_ID"]).WORKSPACE_ID
    )
    assert user["permissions"] == ["draft:edit", "publication:export"]


def test_operator_cannot_list_users(api) -> None:
    response = api.client.get("/api/v1/users", headers=OPERATOR)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


def test_admin_lists_only_own_workspace_users(api) -> None:
    response = api.client.get("/api/v1/users", headers=ADMIN)
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 5
    assert {item["role"] for item in items} == {
        "operator",
        "reviewer",
        "support",
        "finance",
        "admin",
    }


def test_operator_cannot_change_role(api) -> None:
    target = _user_by_role(api, "reviewer")
    response = api.client.patch(
        f"/api/v1/users/{target.id}/role",
        headers={**OPERATOR, "Idempotency-Key": "k-forbidden"},
        json={"role": "admin", "version": target.version},
    )
    assert response.status_code == 403
    with api.session_factory() as session:
        assert session.get(User, target.id).role == "reviewer"


def test_admin_changes_role_and_audit_records_trace(api) -> None:
    target = _user_by_role(api, "operator")
    response = api.client.patch(
        f"/api/v1/users/{target.id}/role",
        headers={**ADMIN, "Idempotency-Key": "k-change-1"},
        json={"role": "reviewer", "version": target.version},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["role"] == "reviewer"
    assert body["version"] == target.version + 1

    logs = api.client.get("/api/v1/audit-logs", headers=ADMIN).json()["items"]
    assert len(logs) == 1
    entry = logs[0]
    assert entry["action"] == "user.role_changed"
    assert entry["before_state"] == {"role": "operator", "version": 1}
    assert entry["after_state"] == {"role": "reviewer", "version": 2}
    assert entry["trace_id"] == response.headers["X-Trace-Id"]


def test_role_change_with_stale_version_returns_409(api) -> None:
    target = _user_by_role(api, "support")
    first = api.client.patch(
        f"/api/v1/users/{target.id}/role",
        headers={**ADMIN, "Idempotency-Key": "k-stale-1"},
        json={"role": "finance", "version": target.version},
    )
    assert first.status_code == 200
    second = api.client.patch(
        f"/api/v1/users/{target.id}/role",
        headers={**ADMIN, "Idempotency-Key": "k-stale-2"},
        json={"role": "operator", "version": target.version},
    )
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "version_conflict"


def test_role_change_requires_idempotency_key(api) -> None:
    target = _user_by_role(api, "finance")
    response = api.client.patch(
        f"/api/v1/users/{target.id}/role",
        headers=ADMIN,
        json={"role": "support", "version": target.version},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "idempotency_key_required"


def test_validation_error_uses_envelope(api) -> None:
    target = _user_by_role(api, "finance")
    response = api.client.patch(
        f"/api/v1/users/{target.id}/role",
        headers={**ADMIN, "Idempotency-Key": "k-invalid"},
        json={"role": "root", "version": 1, "extra": True},
    )
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_failed"
    assert body["trace_id"] == response.headers["X-Trace-Id"]


def test_cross_workspace_target_is_not_found(api) -> None:
    other_workspace = uuid.uuid4()
    other_user = uuid.uuid4()
    with api.session_factory() as session:
        session.add(Workspace(id=other_workspace, name="另一个空间"))
        session.flush()
        session.add(
            User(
                id=other_user,
                workspace_id=other_workspace,
                email="other@demo.local",
                display_name="其他空间管理员",
                role="operator",
                status="active",
                token_hash=hash_token("other-workspace-token"),
                version=1,
            )
        )
        session.commit()
    response = api.client.patch(
        f"/api/v1/users/{other_user}/role",
        headers={**ADMIN, "Idempotency-Key": "k-cross"},
        json={"role": "admin", "version": 1},
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
    with api.session_factory() as session:
        assert session.get(User, other_user).role == "operator"
        assert session.execute(text("SELECT count(*) FROM users")).scalar() == 6
