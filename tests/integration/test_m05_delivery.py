"""M05 交付与下载集成测试：T09 越权下载、T12 交付恢复、T13 版本固定。"""

from __future__ import annotations

import hashlib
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
SUPPORT = auth(DEMO_TOKENS["support"])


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
    version_id = version.json()["product_version_id"]
    locked = api.client.post(
        f"/api/v1/products/{product_id}/versions/{version_id}/lock",
        headers={**OPERATOR, "Idempotency-Key": f"{key}-lock"},
    )
    assert locked.status_code == 200, locked.text
    return {
        "product_id": product_id,
        "product_version_id": version_id,
        "delivery_bytes": delivery_bytes or sample_a_pdf(),
    }


def _create_order(
    api,
    version_id: str,
    *,
    key: str,
    buyer_id: str = "buyer-demo-001",
    headers: dict | None = None,
):
    return api.client.post(
        "/api/v1/test/orders",
        headers={**(headers or OPERATOR), "Idempotency-Key": key},
        json={"product_version_id": version_id, "buyer_id": buyer_id},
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
):
    return api.client.post(
        "/api/v1/test/payments",
        headers={**OPERATOR, "Idempotency-Key": key},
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
        session.add(
            User(
                id=uuid.uuid4(),
                workspace_id=other_workspace,
                email="support@other.local",
                display_name="其他空间客服",
                role="support",
                status="active",
                token_hash=hash_token("other-support-token"),
                version=1,
            )
        )
        session.commit()
    return {"workspace_id": other_workspace, "support": auth("other-support-token")}


def test_t09_download_checks_entitlement_paid_order_and_buyer(api) -> None:
    delivery_bytes = b"T09-DELIVERY-BYTES-UNIQUE"
    version = _make_product_version(api, key="dlv1", delivery_bytes=delivery_bytes)
    order_id = _create_order(
        api, version["product_version_id"], key="do1", buyer_id="buyer-demo-001"
    ).json()["order_id"]
    paid = _post_payment(api, key="dp1", event_id="evt-d1", order_id=order_id, amount_fen=1990)
    assert paid.status_code == 200, paid.text
    entitlement_id = paid.json()["entitlement_id"]
    url = f"/api/v1/entitlements/{entitlement_id}/download"

    # 正确买家（query）：返回文件字节并写审计
    ok = api.client.get(url, headers=OPERATOR, params={"buyer_id": "buyer-demo-001"})
    assert ok.status_code == 200, ok.text
    assert ok.content == delivery_bytes
    assert ok.headers["content-type"] == "application/octet-stream"
    assert ok.headers.get("x-trace-id")

    with api.session_factory() as session:
        logs = session.scalars(
            select(AuditLog).where(AuditLog.action == "entitlement.downloaded")
        ).all()
        assert len(logs) == 1
        state = logs[0].after_state
        assert state["result"] == "allowed"
        assert state["buyer_id"] == "buye***"
        assert state["order_id"] == order_id
        assert state["downloaded_at"]
        assert state["sha256"] == hashlib.sha256(delivery_bytes).hexdigest()
        assert "buyer-demo-001" not in str(state)

    # 正确买家（header）
    via_header = api.client.get(url, headers={**OPERATOR, "X-Buyer-Id": "buyer-demo-001"})
    assert via_header.status_code == 200
    assert via_header.content == delivery_bytes

    # 另一买家：403，无文件字节，响应与审计不含完整买家标识
    wrong = api.client.get(url, headers=OPERATOR, params={"buyer_id": "buyer-intruder"})
    assert wrong.status_code == 403
    assert wrong.json()["error"]["code"] == "forbidden"
    assert delivery_bytes not in wrong.content
    assert b"T09-DELIVERY" not in wrong.content
    assert "buyer-intruder" not in wrong.text
    assert "buyer-demo-001" not in wrong.text

    with api.session_factory() as session:
        denied = session.scalars(
            select(AuditLog).where(AuditLog.action == "entitlement.download_denied")
        ).all()
        assert len(denied) == 1
        assert denied[0].after_state["reason"] == "buyer_mismatch"
        assert denied[0].after_state["buyer_id"] == "buye***"
        assert "buyer-intruder" not in str(denied[0].after_state)

    # 缺少买家身份：403，无文件字节
    missing = api.client.get(url, headers=OPERATOR)
    assert missing.status_code == 403
    assert delivery_bytes not in missing.content

    # 跨空间：404，无文件字节
    other = _create_other_workspace(api)
    cross = api.client.get(
        url, headers=other["support"], params={"buyer_id": "buyer-demo-001"}
    )
    assert cross.status_code == 404
    assert delivery_bytes not in cross.content

    # 不存在的权益：404，无文件字节
    unknown = api.client.get(
        f"/api/v1/entitlements/{uuid.uuid4()}/download",
        headers=OPERATOR,
        params={"buyer_id": "buyer-demo-001"},
    )
    assert unknown.status_code == 404
    assert delivery_bytes not in unknown.content

    # 未登录：401
    assert api.client.get(url, params={"buyer_id": "buyer-demo-001"}).status_code == 401


def test_download_denied_for_unpaid_order_even_with_active_entitlement(api) -> None:
    delivery_bytes = b"UNPAID-FILE-BYTES"
    version = _make_product_version(api, key="dlv2", delivery_bytes=delivery_bytes)
    order_id = _create_order(
        api, version["product_version_id"], key="do2", buyer_id="buyer-unpaid-001"
    ).json()["order_id"]
    with api.session_factory() as session:
        order = session.get(Order, uuid.UUID(order_id))
        item = session.scalar(select(OrderItem).where(OrderItem.order_id == order.id))
        entitlement_id = uuid.uuid4()
        session.add(
            Entitlement(
                id=entitlement_id,
                workspace_id=order.workspace_id,
                order_id=order.id,
                order_item_id=item.id,
                product_version_id=item.product_version_id,
                buyer_id=order.buyer_id,
                type="download",
                status="active",
            )
        )
        session.commit()

    response = api.client.get(
        f"/api/v1/entitlements/{entitlement_id}/download",
        headers=OPERATOR,
        params={"buyer_id": "buyer-unpaid-001"},
    )
    assert response.status_code == 403
    assert delivery_bytes not in response.content
    assert "buyer-unpaid-001" not in response.text
    with api.session_factory() as session:
        log = session.scalar(
            select(AuditLog).where(AuditLog.action == "entitlement.download_denied")
        )
        assert log.after_state["reason"] == "order_not_paid"
        assert log.after_state["buyer_id"] == "buye***"


def test_t12_delivery_failure_keeps_order_paid_and_retry_reuses_entitlement(api, monkeypatch) -> None:
    delivery_bytes = b"T12-RECOVERED-DELIVERY"
    version = _make_product_version(api, key="dlv12", delivery_bytes=delivery_bytes)
    order_id = _create_order(api, version["product_version_id"], key="do12").json()["order_id"]

    storage = api.app.state.storage
    original_read = type(storage).read_bytes
    fail = {"on": True}

    def flaky_read(self, object_key):
        if fail["on"]:
            raise OSError("storage unavailable")
        return original_read(self, object_key)

    monkeypatch.setattr(type(storage), "read_bytes", flaky_read)

    paid = _post_payment(api, key="dp12", event_id="evt-d12", order_id=order_id, amount_fen=1990)
    assert paid.status_code == 200, paid.text
    body = paid.json()
    assert body["status"] == "paid"
    assert body["delivery_status"] == "failed"
    entitlement_id = body["entitlement_id"]
    assert entitlement_id
    first_delivery_id = body["delivery_id"]
    assert first_delivery_id

    with api.session_factory() as session:
        order = session.get(Order, uuid.UUID(order_id))
        assert order.status == "paid"
        assert order.delivery_status == "failed"
        assert order.amount_fen == 1990
        deliveries = session.scalars(select(Delivery).where(Delivery.order_id == order.id)).all()
        assert len(deliveries) == 1
        assert deliveries[0].status == "failed"
        assert deliveries[0].attempt == 1
        assert deliveries[0].error and "storage_read_failed" in deliveries[0].error
        assert session.scalar(select(func.count()).select_from(Entitlement)) == 1
        assert session.scalar(select(func.count()).select_from(Order)) == 1
        logs = session.scalars(select(AuditLog).where(AuditLog.action == "delivery.failed")).all()
        assert len(logs) == 1

    fail["on"] = False
    retry = api.client.post(
        f"/api/v1/orders/{order_id}/deliveries",
        headers={**OPERATOR, "Idempotency-Key": "do12-retry"},
    )
    assert retry.status_code == 200, retry.text
    retry_body = retry.json()
    assert retry_body["delivery_status"] == "delivered"
    assert retry_body["entitlement_id"] == entitlement_id
    assert retry_body["attempt"] == 2
    assert retry_body["delivery_id"] != first_delivery_id

    with api.session_factory() as session:
        order = session.get(Order, uuid.UUID(order_id))
        assert order.status == "paid"
        assert order.delivery_status == "delivered"
        assert order.amount_fen == 1990
        assert session.scalar(select(func.count()).select_from(Entitlement)) == 1
        assert session.scalar(select(func.count()).select_from(Order)) == 1
        deliveries = session.scalars(
            select(Delivery).where(Delivery.order_id == order.id).order_by(Delivery.attempt)
        ).all()
        assert [(d.status, d.attempt) for d in deliveries] == [("failed", 1), ("succeeded", 2)]
        assert deliveries[1].sha256 == hashlib.sha256(delivery_bytes).hexdigest()
        assert deliveries[1].entitlement_id == uuid.UUID(entitlement_id)
        succeeded_logs = session.scalars(
            select(AuditLog).where(AuditLog.action == "delivery.succeeded")
        ).all()
        assert len(succeeded_logs) == 1

    # 再次触发交付：复用已成功交付，不新增行、不再次计款
    again = api.client.post(
        f"/api/v1/orders/{order_id}/deliveries",
        headers={**OPERATOR, "Idempotency-Key": "do12-again"},
    )
    assert again.status_code == 200
    assert again.json()["delivery_status"] == "delivered"
    assert again.json()["already_delivered"] is True
    with api.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Delivery)) == 2
        assert session.scalar(select(func.count()).select_from(Order)) == 1

    download = api.client.get(
        f"/api/v1/entitlements/{entitlement_id}/download",
        headers=OPERATOR,
        params={"buyer_id": "buyer-demo-001"},
    )
    assert download.status_code == 200
    assert download.content == delivery_bytes


def test_t13_download_remains_on_purchased_version_after_new_version(api) -> None:
    v1_bytes = b"VERSION-1-DELIVERY-CONTENT"
    v2_bytes = b"VERSION-2-DELIVERY-CONTENT"
    v1 = _make_product_version(api, key="dlv13", delivery_bytes=v1_bytes)
    product_id = v1["product_id"]
    order_id = _create_order(api, v1["product_version_id"], key="do13").json()["order_id"]
    paid = _post_payment(api, key="dp13", event_id="evt-d13", order_id=order_id, amount_fen=1990)
    assert paid.status_code == 200, paid.text
    entitlement_id = paid.json()["entitlement_id"]
    url = f"/api/v1/entitlements/{entitlement_id}/download"
    first = api.client.get(url, headers=OPERATOR, params={"buyer_id": "buyer-demo-001"})
    assert first.status_code == 200
    assert first.content == v1_bytes

    asset = api.client.post(
        "/api/v1/assets",
        headers={**OPERATOR, "Idempotency-Key": "dlv13-asset2"},
        files={"file": ("sample.pdf", sample_a_pdf(), "application/pdf")},
        data={
            "rights": "display_and_sales",
            "evidence": "contract-a-2026",
            "expires_at": "2099-01-01T00:00:00Z",
        },
    )
    assert asset.status_code in (200, 201), asset.text
    v2 = api.client.post(
        f"/api/v1/products/{product_id}/versions",
        headers={**OPERATOR, "Idempotency-Key": "dlv13-version2"},
        data={"asset_ids": [asset.json()["asset_id"]], "price_fen": 2990, "currency": "CNY"},
        files={"delivery_file": ("delivery.bin", v2_bytes, "application/octet-stream")},
    )
    assert v2.status_code == 201, v2.text
    assert v2.json()["revision"] == 2
    locked_v2 = api.client.post(
        f"/api/v1/products/{product_id}/versions/{v2.json()['product_version_id']}/lock",
        headers={**OPERATOR, "Idempotency-Key": "dlv13-lock2"},
    )
    assert locked_v2.status_code == 200, locked_v2.text

    second = api.client.get(url, headers=OPERATOR, params={"buyer_id": "buyer-demo-001"})
    assert second.status_code == 200
    assert second.content == v1_bytes
    assert second.content != v2_bytes

    detail = api.client.get(f"/api/v1/orders/{order_id}", headers=SUPPORT).json()
    assert detail["product_version_id"] == v1["product_version_id"]
    assert detail["entitlements"][0]["product_version_id"] == v1["product_version_id"]
    with api.session_factory() as session:
        order = session.get(Order, uuid.UUID(order_id))
        item = session.scalar(select(OrderItem).where(OrderItem.order_id == order.id))
        assert str(item.product_version_id) == v1["product_version_id"]


def test_delivery_on_refunded_order_is_rejected(api) -> None:
    version = _make_product_version(api, key="dlv14")
    order_id = _create_order(api, version["product_version_id"], key="do14").json()["order_id"]
    paid = _post_payment(api, key="dp14", event_id="evt-d14", order_id=order_id, amount_fen=1990)
    assert paid.status_code == 200
    refunded = _post_payment(
        api,
        key="dp14-refund",
        event_id="evt-d14-refund",
        order_id=order_id,
        amount_fen=1990,
        event_type="refunded",
    )
    assert refunded.status_code == 200, refunded.text
    response = api.client.post(
        f"/api/v1/orders/{order_id}/deliveries",
        headers={**OPERATOR, "Idempotency-Key": "do14-deliver"},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "order_not_paid"
    with api.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Delivery)) == 1
