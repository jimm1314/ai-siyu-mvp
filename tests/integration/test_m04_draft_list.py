"""M04 审核工作台：待审草稿列表接口（GET /api/v1/drafts）集成测试。"""

from __future__ import annotations

import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.main import create_app
from app.seed_demo import seed_demo
from siyu_adapters.model import MockModelProvider
from siyu_application.pipeline import claim_job, execute_run
from siyu_application.settings import DEMO_TOKENS, load_settings
from siyu_persistence.models import Draft, User, Workspace
from siyu_persistence.repositories import hash_token

from ..conftest import auth
from ..pdf_samples import sample_a_pdf

REPO_ROOT = Path(__file__).resolve().parents[2]
OPERATOR = auth(DEMO_TOKENS["operator"])
REVIEWER = auth(DEMO_TOKENS["reviewer"])
SUPPORT = auth(DEMO_TOKENS["support"])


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


def _create_draft(api) -> dict:
    """走完整链路造一份待审草稿：上传资料 → 商品版本 → 生成任务 → worker 执行。"""
    asset = api.client.post(
        "/api/v1/assets",
        headers={**OPERATOR, "Idempotency-Key": "up-1"},
        files={"file": ("sample.pdf", sample_a_pdf(), "application/pdf")},
        data={
            "rights": "display_and_sales",
            "evidence": "contract-a-2026",
            "expires_at": "2099-01-01T00:00:00Z",
        },
    )
    assert asset.status_code in (200, 201), asset.text
    product = api.client.post(
        "/api/v1/products",
        headers={**OPERATOR, "Idempotency-Key": "prod-1"},
        json={"title": "原创三日复习计划"},
    )
    assert product.status_code == 201, product.text
    version = api.client.post(
        f"/api/v1/products/{product.json()['product_id']}/versions",
        headers={**OPERATOR, "Idempotency-Key": "ver-1"},
        data={"asset_ids": [asset.json()["asset_id"]], "price_fen": 1990, "currency": "CNY"},
        files={"delivery_file": ("delivery.pdf", sample_a_pdf(), "application/pdf")},
    )
    assert version.status_code == 201, version.text
    version_id = version.json()["product_version_id"]
    run = api.client.post(
        "/api/v1/runs",
        headers={**OPERATOR, "Idempotency-Key": "run-1"},
        json={
            "product_version_id": version_id,
            "audience": "在职备考",
            "channel": "xiaohongshu",
            "mode": "dry_run",
        },
    )
    assert run.status_code == 202, run.text
    with api.session_factory() as session:
        lease = claim_job(session, "worker-test")
    assert lease is not None
    outcome = execute_run(
        api.session_factory,
        MockModelProvider(),
        job_id=lease.job_id,
        lease_version=lease.lease_version,
    )
    assert outcome == "succeeded"
    with api.session_factory() as session:
        draft = session.scalar(select(Draft))
        assert draft is not None
        return {"draft_id": str(draft.id), "version_id": version_id}


def test_list_drafts_returns_workspace_summaries(api4) -> None:
    draft = _create_draft(api4)
    for headers in (OPERATOR, REVIEWER):
        response = api4.client.get("/api/v1/drafts", headers=headers)
        assert response.status_code == 200, response.text
        assert response.json()["trace_id"] == response.headers["X-Trace-Id"]
        items = response.json()["items"]
        assert len(items) == 1
        item = items[0]
        assert item["draft_id"] == draft["draft_id"]
        assert item["product_version_id"] == draft["version_id"]
        assert item["revision"] == 1
        assert item["status"] == "draft"
        assert item["approved_revision"] is None
        assert item["title"]
        assert isinstance(item["warnings"], list)
        assert item["created_at"]
        # 队列摘要不返回整份 content，避免列表接口过重
        assert "content" not in item


def test_list_drafts_forbidden_for_other_roles(api4) -> None:
    response = api4.client.get("/api/v1/drafts", headers=SUPPORT)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


def test_list_drafts_requires_authentication(api4) -> None:
    response = api4.client.get("/api/v1/drafts")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"


def test_list_drafts_reflects_review_decision(api4) -> None:
    draft = _create_draft(api4)
    approve = api4.client.post(
        f"/api/v1/drafts/{draft['draft_id']}/review",
        headers={**REVIEWER, "Idempotency-Key": "approve-1"},
        json={"revision": 1, "decision": "approve", "reason": "内容合规"},
    )
    assert approve.status_code == 200, approve.text
    listing = api4.client.get("/api/v1/drafts", headers=REVIEWER)
    assert listing.status_code == 200, listing.text
    item = listing.json()["items"][0]
    assert item["status"] == "approved"
    assert item["approved_revision"] == 1


def test_list_drafts_isolated_by_workspace(api4) -> None:
    _create_draft(api4)
    other_token = "other-workspace-operator-token"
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
                token_hash=hash_token(other_token),
                version=1,
            )
        )
        session.commit()
    response = api4.client.get("/api/v1/drafts", headers=auth(other_token))
    assert response.status_code == 200, response.text
    assert response.json()["items"] == []
