"""M04 指标导入集成测试：T14 重复导入只留一行并更新、测试来源不影响真实转化。"""

from __future__ import annotations

import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from app.main import create_app
from app.routers.metrics import router as metrics_router
from app.seed_demo import seed_demo
from siyu_application.settings import DEMO_TOKENS, load_settings
from siyu_persistence.models import Metric, User, Workspace
from siyu_persistence.repositories import hash_token

from ..conftest import auth

REPO_ROOT = Path(__file__).resolve().parents[2]
OPERATOR = auth(DEMO_TOKENS["operator"])
REVIEWER = auth(DEMO_TOKENS["reviewer"])
SUPPORT = auth(DEMO_TOKENS["support"])
FINANCE = auth(DEMO_TOKENS["finance"])


@pytest.fixture()
def api4(migrated_database: str, tmp_path: Path) -> SimpleNamespace:
    settings = load_settings(
        app_env="test",
        database_url=migrated_database,
        storage_dir=tmp_path / "private",
        alembic_ini=REPO_ROOT / "alembic.ini",
        worker_heartbeat_stale_seconds=30,
    )
    app = create_app(settings)
    app.include_router(metrics_router)
    with app.state.session_factory() as session:
        session.execute(
            text(
                "TRUNCATE audit_logs, idempotency_keys, worker_heartbeats, deliveries, entitlements, "
                "payment_events, order_items, orders, metrics, publications, reviews, drafts, "
                "steps, jobs, runs, product_assets, product_versions, products, asset_pages, "
                "assets, users, workspaces, seed_markers"
            )
        )
        session.commit()
        seed_demo(session)
    client = TestClient(app, raise_server_exceptions=False)
    return SimpleNamespace(
        app=app,
        settings=settings,
        client=client,
        session_factory=app.state.session_factory,
    )


def _import(
    api,
    *,
    key: str,
    work_id: str = "work-1",
    window: str = "24h",
    visitors: int = 100,
    orders: int = 5,
    source: str = "channel",
):
    return api.client.post(
        "/api/v1/metrics",
        headers={**OPERATOR, "Idempotency-Key": key},
        json={
            "work_id": work_id,
            "window": window,
            "visitors": visitors,
            "orders": orders,
            "source": source,
        },
    )


def _summary(api, work_id: str = "work-1", *, headers=OPERATOR):
    return api.client.get("/api/v1/metrics/summary", headers=headers, params={"work_id": work_id})


def test_t14_repeat_import_keeps_single_row_and_updates_values(api4) -> None:
    first = _import(api4, key="m-1", visitors=100, orders=5)
    assert first.status_code == 201, first.text
    first_body = first.json()
    assert first_body["work_id"] == "work-1"
    assert first_body["window"] == "24h"
    assert first_body["source"] == "channel"
    assert first_body["visitors"] == 100
    assert first_body["orders"] == 5
    assert first_body["upserted"] is False
    metric_id = first_body["metric_id"]

    # 同键同体重放返回原结果，不重复写入
    replay = _import(api4, key="m-1", visitors=100, orders=5)
    assert replay.status_code == 201
    assert replay.json()["metric_id"] == metric_id
    with api4.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Metric)) == 1
        row = session.scalar(select(Metric))
        assert (row.visitors, row.orders) == (100, 5)

    second = _import(api4, key="m-2", visitors=120, orders=8)
    assert second.status_code == 200, second.text
    second_body = second.json()
    assert second_body["metric_id"] == metric_id
    assert second_body["upserted"] is True
    assert second_body["visitors"] == 120
    assert second_body["orders"] == 8
    with api4.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Metric)) == 1
        row = session.scalar(select(Metric))
        assert (row.visitors, row.orders) == (120, 8)

    third = _import(api4, key="m-3", visitors=130, orders=9)
    assert third.status_code == 200
    assert third.json()["metric_id"] == metric_id
    with api4.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Metric)) == 1
        row = session.scalar(select(Metric))
        assert (row.visitors, row.orders) == (130, 9)

    summary = _summary(api4)
    assert summary.status_code == 200
    body = summary.json()
    assert body["work_id"] == "work-1"
    assert len(body["windows"]) == 1
    window = body["by_window"]["24h"]
    assert window["visitors"] == 130
    assert window["orders"] == 9
    assert window["only_test_data"] is False


def test_t14_test_source_does_not_change_real_summary(api4) -> None:
    real = _import(api4, key="real-1", work_id="work-1", window="24h", visitors=100, orders=5)
    assert real.status_code == 201
    test_row = _import(
        api4, key="test-1", work_id="work-1", window="24h", visitors=50, orders=40, source="test"
    )
    assert test_row.status_code == 201
    with api4.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Metric)) == 2

    body = _summary(api4, "work-1").json()
    window = body["by_window"]["24h"]
    assert window["visitors"] == 100
    assert window["orders"] == 5
    assert window["only_test_data"] is False
    assert window["real_sources"] == ["channel"]
    assert window["test_rows_excluded"] == 1

    # 某窗口只有 test 数据：orders=0 且注明 only_test_data=true
    only_test = _import(
        api4, key="test-only", work_id="work-2", window="7d", visitors=30, orders=10, source="test"
    )
    assert only_test.status_code == 201
    only_body = _summary(api4, "work-2").json()
    only_window = only_body["by_window"]["7d"]
    assert only_window["visitors"] == 0
    assert only_window["orders"] == 0
    assert only_window["only_test_data"] is True
    assert only_window["real_sources"] == []


def test_summary_groups_windows_and_real_sources(api4) -> None:
    assert _import(api4, key="s-1", window="24h", visitors=10, orders=1).status_code == 201
    assert (
        _import(api4, key="s-2", window="24h", visitors=5, orders=2, source="manual").status_code
        == 201
    )
    assert _import(api4, key="s-3", window="7d", visitors=50, orders=3).status_code == 201
    assert (
        _import(api4, key="s-4", window="72h", visitors=9, orders=9, source="test").status_code
        == 201
    )

    response = _summary(api4)
    assert response.status_code == 200
    body = response.json()
    assert [entry["window"] for entry in body["windows"]] == ["24h", "72h", "7d"]
    assert body["by_window"]["24h"]["visitors"] == 15
    assert body["by_window"]["24h"]["orders"] == 3
    assert body["by_window"]["24h"]["real_sources"] == ["channel", "manual"]
    assert body["by_window"]["72h"]["orders"] == 0
    assert body["by_window"]["72h"]["only_test_data"] is True
    assert body["by_window"]["7d"]["visitors"] == 50
    assert body["by_window"]["7d"]["orders"] == 3


def test_metrics_validation_and_permissions(api4) -> None:
    reviewer_denied = api4.client.post(
        "/api/v1/metrics",
        headers={**REVIEWER, "Idempotency-Key": "rev-m"},
        json={"work_id": "w", "window": "24h", "visitors": 1, "orders": 1, "source": "channel"},
    )
    assert reviewer_denied.status_code == 403

    missing_key = api4.client.post(
        "/api/v1/metrics",
        headers=OPERATOR,
        json={"work_id": "w", "window": "24h", "visitors": 1, "orders": 1, "source": "channel"},
    )
    assert missing_key.status_code == 422
    assert missing_key.json()["error"]["code"] == "idempotency_key_required"

    invalid_payloads = (
        {"work_id": "w", "window": "24h", "visitors": -1, "orders": 1, "source": "channel"},
        {"work_id": "w", "window": "24h", "visitors": 1, "orders": -1, "source": "channel"},
        {"work_id": "w", "window": "48h", "visitors": 1, "orders": 1, "source": "channel"},
        {"work_id": "w", "window": "24h", "visitors": 1, "orders": 1, "source": "ads"},
        {
            "work_id": "w",
            "window": "24h",
            "visitors": 1,
            "orders": 1,
            "source": "channel",
            "extra": True,
        },
        {"work_id": "   ", "window": "24h", "visitors": 1, "orders": 1, "source": "channel"},
    )
    for index, payload in enumerate(invalid_payloads):
        response = api4.client.post(
            "/api/v1/metrics",
            headers={**OPERATOR, "Idempotency-Key": f"invalid-{index}"},
            json=payload,
        )
        assert response.status_code == 422, (payload, response.text)

    missing_work_id = api4.client.get("/api/v1/metrics/summary", headers=OPERATOR)
    assert missing_work_id.status_code == 422
    blank_work_id = api4.client.get(
        "/api/v1/metrics/summary", headers=OPERATOR, params={"work_id": "   "}
    )
    assert blank_work_id.status_code == 422
    assert blank_work_id.json()["error"]["code"] == "validation_failed"

    support_denied = _summary(api4, "w", headers=SUPPORT)
    assert support_denied.status_code == 403
    finance_allowed = _summary(api4, "w", headers=FINANCE)
    assert finance_allowed.status_code == 200


def test_metrics_are_workspace_scoped(api4) -> None:
    assert _import(api4, key="w-a", work_id="shared-work", visitors=100, orders=5).status_code == 201

    token = "other-workspace-operator-token"
    with api4.session_factory() as session:
        workspace = Workspace(id=uuid.uuid4(), name="其他工作空间")
        session.add(workspace)
        session.flush()
        session.add(
            User(
                id=uuid.uuid4(),
                workspace_id=workspace.id,
                email="operator@other.local",
                display_name="其他运营",
                role="operator",
                status="active",
                token_hash=hash_token(token),
                version=1,
            )
        )
        session.commit()
    other = auth(token)

    other_import = api4.client.post(
        "/api/v1/metrics",
        headers={**other, "Idempotency-Key": "w-b"},
        json={
            "work_id": "shared-work",
            "window": "24h",
            "visitors": 999,
            "orders": 99,
            "source": "channel",
        },
    )
    assert other_import.status_code == 201
    with api4.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Metric)) == 2

    assert _summary(api4, "shared-work").json()["by_window"]["24h"]["orders"] == 5
    assert _summary(api4, "shared-work", headers=other).json()["by_window"]["24h"]["orders"] == 99
