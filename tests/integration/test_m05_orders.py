"""M05 订单集成测试：测试下单、外部订单号复用、脱敏查询、权限与财务退款。"""

from __future__ import annotations

import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from app.main import create_app
from app.routers import orders as orders_router
from app.routers import test_payments as test_payments_router
from app.seed_demo import seed_demo
from siyu_application.settings import DEMO_TOKENS, load_settings
from siyu_persistence.models import (
    AuditLog,
    Delivery,
    Entitlement,
    Order,
    OrderItem,
    User,
    Workspace,
)
from siyu_persistence.repositories import hash_token

from ..conftest import auth
from ..pdf_samples import sample_a_pdf

REPO_ROOT = Path(__file__).resolve().parents[2]
TRUNCATE_SQL = (
    "TRUNCATE audit_logs, idempotency_keys, worker_heartbeats, deliveries, entitlements, "
    "payment_events, order_items, orders, metrics, publications, reviews, drafts, "
    "steps, jobs, runs, product_assets, product_versions, products, asset_pages, "
    "assets, users, workspaces, seed_markers"
)

OPERATOR = auth(DEMO_TOKENS["operator"])
REVIEWER = auth(DEMO_TOKENS["reviewer"])
SUPPORT = auth(DEMO_TOKENS["support"])
FINANCE = auth(DEMO_TOKENS["finance"])
ADMIN = auth(DEMO_TOKENS["admin"])


@pytest.fixture()
def api(migrated_database: str, tmp_path: Path) -> SimpleNamespace:
    settings = load_settings(
        app_env="test",
        database_url=migrated_database,
        storage_dir=tmp_path / "private",
        alembic_ini=REPO_ROOT / "alembic.ini",
        worker_heartbeat_stale_seconds=30,
    )
    app = create_app(settings)
    app.include_router(orders_router.router)
    app.include_router(test_payments_router.router)
    with app.state.session_factory() as session:
        session.execute(text(TRUNCATE_SQL))
        session.commit()
        seed_demo(session)
    client = TestClient(app, raise_server_exceptions=False)
    return SimpleNamespace(
        app=app,
        settings=settings,
        client=client,
        session_factory=app.state.session_factory,
    )


def _make_product_version(
    api,
    *,
    key: str,
    delivery_bytes: bytes | None = None,
    price_fen: int = 1990,
    currency: str = "CNY",
    lock: bool = True,
) -> dict:
    asset = api.client.post(
        "/api/v1/assets",
        headers={**OPERATOR, "Idempotency-Key": f"{key}-asset"},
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
        headers={**OPERATOR, "Idempotency-Key": f"{key}-product"},
        json={"title": f"备考资料 {key}"},
    )
    assert product.status_code == 201, product.text
    product_id = product.json()["product_id"]
    version = api.client.post(
        f"/api/v1/products/{product_id}/versions",
        headers={**OPERATOR, "Idempotency-Key": f"{key}-version"},
        data={"asset_ids": [asset.json()["asset_id"]], "price_fen": price_fen, "currency": currency},
        files={"delivery_file": ("delivery.bin", delivery_bytes or sample_a_pdf(), "application/octet-stream")},
    )
    assert version.status_code == 201, version.text
    version_body = version.json()
    if lock:
        locked = api.client.post(
            f"/api/v1/products/{product_id}/versions/{version_body['product_version_id']}/lock",
            headers={**OPERATOR, "Idempotency-Key": f"{key}-lock"},
        )
        assert locked.status_code == 200, locked.text
        version_body = locked.json()
    return {
        "product_id": product_id,
        "product_version_id": version_body["product_version_id"],
        "delivery_bytes": delivery_bytes or sample_a_pdf(),
    }


def _create_order(
    api,
    version_id: str,
    *,
    key: str,
    buyer_id: str = "buyer-demo-001",
    external_order_id: str | None = None,
    headers: dict | None = None,
):
    body: dict = {"product_version_id": version_id, "buyer_id": buyer_id}
    if external_order_id is not None:
        body["external_order_id"] = external_order_id
    return api.client.post(
        "/api/v1/test/orders",
        headers={**(headers or OPERATOR), "Idempotency-Key": key},
        json=body,
    )


def _post_payment(
    api,
    *,
    key: str,
    event_id: str,
    order_id: str,
    amount_fen: int = 1990,
    currency: str = "CNY",
    event_type: str = "paid",
    headers: dict | None = None,
):
    return api.client.post(
        "/api/v1/test/payments",
        headers={**(headers or OPERATOR), "Idempotency-Key": key},
        json={
            "event_id": event_id,
            "order_id": order_id,
            "amount_fen": amount_fen,
            "currency": currency,
            "type": event_type,
        },
    )


def _create_other_workspace(api) -> dict:
    other_workspace = uuid.uuid4()
    with api.session_factory() as session:
        session.add(Workspace(id=other_workspace, name="另一个空间"))
        session.flush()
        for role in ("support", "finance"):
            session.add(
                User(
                    id=uuid.uuid4(),
                    workspace_id=other_workspace,
                    email=f"{role}@other.local",
                    display_name=f"其他空间{role}",
                    role=role,
                    status="active",
                    token_hash=hash_token(f"other-{role}-token"),
                    version=1,
                )
            )
        session.commit()
    return {
        "workspace_id": other_workspace,
        "support": auth("other-support-token"),
        "finance": auth("other-finance-token"),
    }


def test_create_order_returns_201_and_detail_masks_buyer(api) -> None:
    version = _make_product_version(api, key="ord1")
    response = _create_order(
        api,
        version["product_version_id"],
        key="o1",
        buyer_id="buyer-demo-001",
        external_order_id="ext-0001",
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "pending"
    assert body["amount_fen"] == 1990
    assert body["currency"] == "CNY"
    assert body["external_order_id"] == "ext-0001"
    assert body["deduplicated"] is False
    assert body["trace_id"] == response.headers["X-Trace-Id"]
    order_id = body["order_id"]

    detail = api.client.get(f"/api/v1/orders/{order_id}", headers=OPERATOR)
    assert detail.status_code == 200, detail.text
    payload = detail.json()
    assert payload["status"] == "pending"
    assert payload["delivery_status"] == "pending"
    assert payload["amount_fen"] == 1990
    assert payload["currency"] == "CNY"
    assert payload["product_version_id"] == version["product_version_id"]
    assert payload["buyer_id"] == "buye***"
    assert "buyer-demo-001" not in detail.text
    assert payload["entitlements"] == []
    assert payload["deliveries"] == []

    # 客服（ORDER_READ_MASKED）可读；审核人无权限
    assert api.client.get(f"/api/v1/orders/{order_id}", headers=SUPPORT).status_code == 200
    denied = api.client.get(f"/api/v1/orders/{order_id}", headers=REVIEWER)
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "forbidden"

    with api.session_factory() as session:
        order = session.get(Order, uuid.UUID(order_id))
        assert order.status == "pending"
        assert order.delivery_status == "pending"
        item = session.scalar(select(OrderItem).where(OrderItem.order_id == order.id))
        assert str(item.product_version_id) == version["product_version_id"]
        assert item.price_fen == 1990
        logs = session.scalars(select(AuditLog).where(AuditLog.action == "order.created")).all()
        assert len(logs) == 1
        assert logs[0].object_id == order_id
        assert logs[0].trace_id == response.headers["X-Trace-Id"]
        assert logs[0].after_state["buyer_id"] == "buye***"
        assert "buyer-demo-001" not in str(logs[0].after_state)


def test_any_authenticated_role_can_create_test_order(api) -> None:
    version = _make_product_version(api, key="ord2")
    response = _create_order(
        api,
        version["product_version_id"],
        key="o2",
        buyer_id="buyer-002",
        headers=REVIEWER,
    )
    assert response.status_code == 201, response.text

    unauth = api.client.post(
        "/api/v1/test/orders",
        headers={"Idempotency-Key": "o2-unauth"},
        json={"product_version_id": version["product_version_id"], "buyer_id": "buyer-002"},
    )
    assert unauth.status_code == 401
    assert unauth.json()["error"]["code"] == "unauthenticated"


def test_duplicate_external_order_id_reuses_existing_order(api) -> None:
    version = _make_product_version(api, key="ord3")
    first = _create_order(api, version["product_version_id"], key="o3-1", external_order_id="ext-dup")
    assert first.status_code == 201, first.text

    # 同幂等键同参：原样回放首次结果
    replay = _create_order(api, version["product_version_id"], key="o3-1", external_order_id="ext-dup")
    assert replay.status_code == 201
    assert replay.json()["order_id"] == first.json()["order_id"]

    # 新幂等键但外部订单号相同：返回已有订单，不重复创建
    second = _create_order(api, version["product_version_id"], key="o3-2", external_order_id="ext-dup")
    assert second.status_code == 200
    assert second.json()["order_id"] == first.json()["order_id"]
    assert second.json()["deduplicated"] is True

    with api.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Order)) == 1
        assert session.scalar(select(func.count()).select_from(OrderItem)) == 1
        assert (
            session.scalar(
                select(func.count()).select_from(AuditLog).where(AuditLog.action == "order.created")
            )
            == 1
        )


def test_order_requires_locked_version_and_idempotency_key(api) -> None:
    draft_version = _make_product_version(api, key="ord4", lock=False)
    draft = _create_order(api, draft_version["product_version_id"], key="o4-draft")
    assert draft.status_code == 422
    assert draft.json()["error"]["code"] == "validation_failed"

    missing_version = _create_order(api, str(uuid.uuid4()), key="o4-missing")
    assert missing_version.status_code == 404
    assert missing_version.json()["error"]["code"] == "not_found"

    locked = _make_product_version(api, key="ord4b")
    no_key = api.client.post(
        "/api/v1/test/orders",
        headers=OPERATOR,
        json={"product_version_id": locked["product_version_id"], "buyer_id": "buyer-004"},
    )
    assert no_key.status_code == 422
    assert no_key.json()["error"]["code"] == "idempotency_key_required"

    extra = api.client.post(
        "/api/v1/test/orders",
        headers={**OPERATOR, "Idempotency-Key": "o4-extra"},
        json={
            "product_version_id": locked["product_version_id"],
            "buyer_id": "buyer-004",
            "amount_fen": 1,
        },
    )
    assert extra.status_code == 422
    assert extra.json()["error"]["code"] == "validation_failed"


def test_cross_workspace_order_is_not_found(api) -> None:
    version = _make_product_version(api, key="ord5")
    order_id = _create_order(api, version["product_version_id"], key="o5").json()["order_id"]
    other = _create_other_workspace(api)

    assert api.client.get(f"/api/v1/orders/{order_id}", headers=other["support"]).status_code == 404

    other_order_id = uuid.uuid4()
    with api.session_factory() as session:
        session.add(
            Order(
                id=other_order_id,
                workspace_id=other["workspace_id"],
                channel="xiaohongshu",
                merchant_id="mock-shop",
                external_order_id="other-ext",
                buyer_id="other-buyer",
                product_version_id=uuid.uuid4(),
                amount_fen=1990,
                currency="CNY",
                status="pending",
                delivery_status="pending",
            )
        )
        session.commit()
    response = api.client.get(f"/api/v1/orders/{other_order_id}", headers=SUPPORT)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"

    deliver = api.client.post(
        f"/api/v1/orders/{order_id}/deliveries",
        headers={**other["support"], "Idempotency-Key": "cross-deliver"},
    )
    assert deliver.status_code == 404
    refund = api.client.post(
        f"/api/v1/orders/{order_id}/refund",
        headers={**other["finance"], "Idempotency-Key": "cross-refund"},
        json={"reason": "越权退款"},
    )
    assert refund.status_code == 404


def test_delivery_endpoint_permissions_and_pending_order(api) -> None:
    version = _make_product_version(api, key="ord6")
    order_id = _create_order(api, version["product_version_id"], key="o6").json()["order_id"]
    url = f"/api/v1/orders/{order_id}/deliveries"

    missing_key = api.client.post(url, headers=OPERATOR)
    assert missing_key.status_code == 422
    assert missing_key.json()["error"]["code"] == "idempotency_key_required"

    for headers, key in ((REVIEWER, "d6-reviewer"), (FINANCE, "d6-finance"), (ADMIN, "d6-admin")):
        response = api.client.post(url, headers={**headers, "Idempotency-Key": key})
        assert response.status_code == 403, response.text

    not_paid = api.client.post(url, headers={**OPERATOR, "Idempotency-Key": "d6-operator"})
    assert not_paid.status_code == 409
    assert not_paid.json()["error"]["code"] == "order_not_paid"

    not_paid_support = api.client.post(url, headers={**SUPPORT, "Idempotency-Key": "d6-support"})
    assert not_paid_support.status_code == 409
    assert not_paid_support.json()["error"]["code"] == "order_not_paid"

    with api.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Delivery)) == 0


def test_finance_refund_revokes_entitlement_and_audits(api) -> None:
    version = _make_product_version(api, key="ord7")
    order_id = _create_order(api, version["product_version_id"], key="o7").json()["order_id"]
    paid = _post_payment(api, key="p7", event_id="evt-o7", order_id=order_id, amount_fen=1990)
    assert paid.status_code == 200, paid.text
    entitlement_id = paid.json()["entitlement_id"]
    url = f"/api/v1/orders/{order_id}/refund"

    for headers, key in ((OPERATOR, "r7-operator"), (SUPPORT, "r7-support"), (ADMIN, "r7-admin")):
        forbidden_response = api.client.post(
            url, headers={**headers, "Idempotency-Key": key}, json={"reason": "无权限"}
        )
        assert forbidden_response.status_code == 403, forbidden_response.text

    missing_key = api.client.post(url, headers=FINANCE, json={"reason": "缺幂等键"})
    assert missing_key.status_code == 422
    assert missing_key.json()["error"]["code"] == "idempotency_key_required"

    response = api.client.post(
        url,
        headers={**FINANCE, "Idempotency-Key": "r7-finance"},
        json={"reason": "用户申请全额退款"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "refunded"
    assert body["already_refunded"] is False
    assert body["revoked_entitlement_ids"] == [entitlement_id]

    detail = api.client.get(f"/api/v1/orders/{order_id}", headers=SUPPORT).json()
    assert detail["status"] == "refunded"
    assert [item["status"] for item in detail["entitlements"]] == ["revoked"]
    assert detail["entitlements"][0]["entitlement_id"] == entitlement_id
    assert detail["entitlements"][0]["revoked_at"] is not None

    replay = api.client.post(
        url,
        headers={**FINANCE, "Idempotency-Key": "r7-finance-2"},
        json={"reason": "用户申请全额退款"},
    )
    assert replay.status_code == 200
    assert replay.json()["already_refunded"] is True

    with api.session_factory() as session:
        order = session.get(Order, uuid.UUID(order_id))
        assert order.status == "refunded"
        assert order.amount_fen == 1990
        entitlement = session.get(Entitlement, uuid.UUID(entitlement_id))
        assert entitlement.status == "revoked"
        assert entitlement.revoked_at is not None
        logs = session.scalars(select(AuditLog).where(AuditLog.action == "order.refunded")).all()
        assert len(logs) == 1
        assert logs[0].after_state["reason"] == "用户申请全额退款"
        assert logs[0].after_state["revoked_entitlement_ids"] == [entitlement_id]
        assert (
            session.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(AuditLog.action == "entitlement.revoked")
            )
            == 1
        )
