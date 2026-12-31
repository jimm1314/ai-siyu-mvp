"""M04 内容审核集成测试：草稿预览、批准/驳回、T05 并发修订冲突、旧审批失效。"""

from __future__ import annotations

import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from app.main import create_app
from app.routers.review import router as review_router
from app.seed_demo import seed_demo
from siyu_adapters.model import MockModelProvider
from siyu_application.pipeline import claim_job, execute_run
from siyu_application.settings import DEMO_TOKENS, load_settings
from siyu_persistence.models import AuditLog, Draft, Review, User, Workspace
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
    app.include_router(review_router)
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


def _other_workspace_tokens(api) -> tuple[str, str]:
    operator_token = "other-workspace-operator-token"
    reviewer_token = "other-workspace-reviewer-token"
    with api.session_factory() as session:
        workspace = Workspace(id=uuid.uuid4(), name="其他工作空间")
        session.add(workspace)
        session.flush()
        for token, role in ((operator_token, "operator"), (reviewer_token, "reviewer")):
            session.add(
                User(
                    id=uuid.uuid4(),
                    workspace_id=workspace.id,
                    email=f"{role}@other.local",
                    display_name=f"其他{role}",
                    role=role,
                    status="active",
                    token_hash=hash_token(token),
                    version=1,
                )
            )
        session.commit()
    return operator_token, reviewer_token


def test_reviewer_approves_draft_sets_approved_revision(api4) -> None:
    draft = _create_draft(api4)
    response = api4.client.post(
        f"/api/v1/drafts/{draft['draft_id']}/review",
        headers={**REVIEWER, "Idempotency-Key": "rev-1"},
        json={"revision": 1, "decision": "approve", "reason": "内容合规"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "approved"
    assert body["approved_revision"] == 1
    assert body["revision"] == 1
    assert body["decision"] == "approve"
    assert body["trace_id"] == response.headers["X-Trace-Id"]

    for headers in (OPERATOR, REVIEWER):
        detail = api4.client.get(f"/api/v1/drafts/{draft['draft_id']}", headers=headers)
        assert detail.status_code == 200, detail.text
        assert detail.json()["status"] == "approved"
        assert detail.json()["approved_revision"] == 1
        assert detail.json()["content"]["slides"]

    with api4.session_factory() as session:
        reviews = session.scalars(select(Review)).all()
        assert len(reviews) == 1
        assert reviews[0].decision == "approve"
        assert reviews[0].revision == 1
        assert reviews[0].reason == "内容合规"
        logs = session.scalars(select(AuditLog).where(AuditLog.action == "draft.approved")).all()
        assert len(logs) == 1
        assert logs[0].trace_id == body["trace_id"]
        assert logs[0].before_state["revision"] == 1
        assert logs[0].after_state["approved_revision"] == 1


def test_review_permissions_and_idempotency_key(api4) -> None:
    draft = _create_draft(api4)
    url = f"/api/v1/drafts/{draft['draft_id']}/review"
    payload = {"revision": 1, "decision": "approve", "reason": ""}

    operator_denied = api4.client.post(
        url, headers={**OPERATOR, "Idempotency-Key": "rev-op"}, json=payload
    )
    assert operator_denied.status_code == 403

    missing_key = api4.client.post(url, headers=REVIEWER, json=payload)
    assert missing_key.status_code == 422
    assert missing_key.json()["error"]["code"] == "idempotency_key_required"

    support_denied = api4.client.get(f"/api/v1/drafts/{draft['draft_id']}", headers=SUPPORT)
    assert support_denied.status_code == 403

    reviewer_revise_denied = api4.client.post(
        f"/api/v1/drafts/{draft['draft_id']}/revise",
        headers={**REVIEWER, "Idempotency-Key": "revise-rev"},
        json={"revision": 1, "content": {"body": "x"}},
    )
    assert reviewer_revise_denied.status_code == 403

    # 同键同体重放返回原结果，不重复写 reviews
    first = api4.client.post(url, headers={**REVIEWER, "Idempotency-Key": "rev-same"}, json=payload)
    assert first.status_code == 200
    replay = api4.client.post(url, headers={**REVIEWER, "Idempotency-Key": "rev-same"}, json=payload)
    assert replay.status_code == 200
    assert replay.json()["review_id"] == first.json()["review_id"]
    with api4.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Review)) == 1


def test_reject_requires_reason_and_sets_rejected(api4) -> None:
    draft = _create_draft(api4)
    url = f"/api/v1/drafts/{draft['draft_id']}/review"

    empty_reason = api4.client.post(
        url,
        headers={**REVIEWER, "Idempotency-Key": "rej-empty"},
        json={"revision": 1, "decision": "reject", "reason": "   "},
    )
    assert empty_reason.status_code == 422
    assert empty_reason.json()["error"]["code"] == "validation_failed"
    detail = api4.client.get(f"/api/v1/drafts/{draft['draft_id']}", headers=OPERATOR).json()
    assert detail["status"] == "draft"
    with api4.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Review)) == 0

    rejected = api4.client.post(
        url,
        headers={**REVIEWER, "Idempotency-Key": "rej-1"},
        json={"revision": 1, "decision": "reject", "reason": "标题措辞需修改"},
    )
    assert rejected.status_code == 200, rejected.text
    body = rejected.json()
    assert body["status"] == "rejected"
    assert body["approved_revision"] is None
    assert body["decision"] == "reject"

    detail = api4.client.get(f"/api/v1/drafts/{draft['draft_id']}", headers=OPERATOR).json()
    assert detail["status"] == "rejected"
    assert detail["approved_revision"] is None
    with api4.session_factory() as session:
        logs = session.scalars(select(AuditLog).where(AuditLog.action == "draft.rejected")).all()
        assert len(logs) == 1


def test_t05_stale_revision_approval_returns_409_and_revision2_stays_draft(api4) -> None:
    draft = _create_draft(api4)
    draft_url = f"/api/v1/drafts/{draft['draft_id']}"

    revised = api4.client.post(
        f"{draft_url}/revise",
        headers={**OPERATOR, "Idempotency-Key": "revise-1"},
        json={"revision": 1, "content": {"body": "修订后的正文"}},
    )
    assert revised.status_code == 200, revised.text
    assert revised.json()["revision"] == 2
    assert revised.json()["status"] == "draft"

    # T05：两窗口打开修订 1，草稿已改到修订 2，再批准修订 1 必须 409
    stale = api4.client.post(
        f"{draft_url}/review",
        headers={**REVIEWER, "Idempotency-Key": "approve-stale"},
        json={"revision": 1, "decision": "approve", "reason": "旧窗口"},
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "version_conflict"

    detail = api4.client.get(draft_url, headers=REVIEWER).json()
    assert detail["revision"] == 2
    assert detail["status"] == "draft"
    assert detail["approved_revision"] is None
    with api4.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Review)) == 0
        stored = session.scalar(select(Draft))
        assert stored.revision == 2
        assert stored.status == "draft"
        assert stored.approved_revision is None


def test_revise_after_approval_invalidates_approval_and_changes_hash(api4) -> None:
    draft = _create_draft(api4)
    draft_url = f"/api/v1/drafts/{draft['draft_id']}"
    original = api4.client.get(draft_url, headers=OPERATOR).json()
    original_hash = original["content_hash"]
    original_content = original["content"]

    approved = api4.client.post(
        f"{draft_url}/review",
        headers={**REVIEWER, "Idempotency-Key": "approve-1"},
        json={"revision": 1, "decision": "approve", "reason": "通过"},
    )
    assert approved.status_code == 200

    revised = api4.client.post(
        f"{draft_url}/revise",
        headers={**OPERATOR, "Idempotency-Key": "revise-after-approve"},
        json={"revision": 1, "content": {"titles": ["新标题"], "tags": ["标签A", "标签B"]}},
    )
    assert revised.status_code == 200, revised.text
    body = revised.json()
    assert body["revision"] == 2
    assert body["status"] == "draft"
    assert body["approved_revision"] is None
    assert body["content_hash"] != original_hash
    assert body["content"]["titles"] == ["新标题"]
    assert body["content"]["tags"] == ["标签A", "标签B"]
    # 省略字段保持原值；claims 与 review 不被修订改动
    assert body["content"]["body"] == original_content["body"]
    assert body["content"]["claims"] == original_content["claims"]
    assert body["content"]["review"] == original_content["review"]
    assert body["warnings"] == original["warnings"]

    with api4.session_factory() as session:
        stored = session.scalar(select(Draft))
        assert stored.revision == 2
        assert stored.status == "draft"
        assert stored.approved_revision is None
        assert stored.content_hash == body["content_hash"]
        logs = session.scalars(select(AuditLog).where(AuditLog.action == "draft.revised")).all()
        assert len(logs) == 1
        assert logs[0].before_state["revision"] == 1
        assert logs[0].after_state["revision"] == 2

    # 修订后重新审批修订 2
    reapproved = api4.client.post(
        f"{draft_url}/review",
        headers={**REVIEWER, "Idempotency-Key": "approve-2"},
        json={"revision": 2, "decision": "approve", "reason": "再次通过"},
    )
    assert reapproved.status_code == 200, reapproved.text
    assert reapproved.json()["status"] == "approved"
    assert reapproved.json()["approved_revision"] == 2


def test_revise_validates_patch_fields_and_stale_revision(api4) -> None:
    draft = _create_draft(api4)
    draft_url = f"/api/v1/drafts/{draft['draft_id']}"
    original = api4.client.get(draft_url, headers=OPERATOR).json()

    for index, content in enumerate(
        (
            {"claims": []},
            {"review": {"decision": "pass", "findings": []}},
            {"unknown": "x"},
            {},
        )
    ):
        response = api4.client.post(
            f"{draft_url}/revise",
            headers={**OPERATOR, "Idempotency-Key": f"bad-{index}"},
            json={"revision": 1, "content": content},
        )
        assert response.status_code == 422, (content, response.text)
        assert response.json()["error"]["code"] == "validation_failed"

    bad_slides = api4.client.post(
        f"{draft_url}/revise",
        headers={**OPERATOR, "Idempotency-Key": "bad-slides"},
        json={
            "revision": 1,
            "content": {"slides": [{"index": 1, "heading": "问题", "text": "内容"}]},
        },
    )
    assert bad_slides.status_code == 422

    stale = api4.client.post(
        f"{draft_url}/revise",
        headers={**OPERATOR, "Idempotency-Key": "stale-revise"},
        json={"revision": 99, "content": {"body": "x"}},
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "version_conflict"

    # 合法 slides 修订（乱序提交）按 index 1..4 归一化
    new_slides = [
        {"index": 4, "heading": "调整", "text": "第 4 页"},
        {"index": 2, "heading": "方法", "text": "第 2 页"},
        {"index": 1, "heading": "问题", "text": "第 1 页"},
        {"index": 3, "heading": "实例", "text": "第 3 页"},
    ]
    ok = api4.client.post(
        f"{draft_url}/revise",
        headers={**OPERATOR, "Idempotency-Key": "slides-ok"},
        json={"revision": 1, "content": {"slides": new_slides}},
    )
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["revision"] == 2
    assert [s["index"] for s in body["content"]["slides"]] == [1, 2, 3, 4]
    assert [s["text"] for s in body["content"]["slides"]] == ["第 1 页", "第 2 页", "第 3 页", "第 4 页"]
    assert body["content"]["claims"] == original["content"]["claims"]
    assert body["content"]["review"] == original["content"]["review"]


def test_duplicate_review_returns_409(api4) -> None:
    draft = _create_draft(api4)
    url = f"/api/v1/drafts/{draft['draft_id']}/review"
    first = api4.client.post(
        url,
        headers={**REVIEWER, "Idempotency-Key": "dup-1"},
        json={"revision": 1, "decision": "approve", "reason": "通过"},
    )
    assert first.status_code == 200
    second = api4.client.post(
        url,
        headers={**REVIEWER, "Idempotency-Key": "dup-2"},
        json={"revision": 1, "decision": "approve", "reason": "重复"},
    )
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "review_already_exists"
    with api4.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Review)) == 1


def test_review_and_draft_are_workspace_scoped(api4) -> None:
    draft = _create_draft(api4)
    other_operator, other_reviewer = _other_workspace_tokens(api4)
    draft_url = f"/api/v1/drafts/{draft['draft_id']}"

    assert (
        api4.client.get(draft_url, headers=auth(other_operator)).status_code == 404
    )
    assert (
        api4.client.get(draft_url, headers=auth(other_reviewer)).status_code == 404
    )
    other_review = api4.client.post(
        f"{draft_url}/review",
        headers={**auth(other_reviewer), "Idempotency-Key": "other-rev"},
        json={"revision": 1, "decision": "approve", "reason": "越权"},
    )
    assert other_review.status_code == 404
    other_revise = api4.client.post(
        f"{draft_url}/revise",
        headers={**auth(other_operator), "Idempotency-Key": "other-revise"},
        json={"revision": 1, "content": {"body": "越权"}},
    )
    assert other_revise.status_code == 404
