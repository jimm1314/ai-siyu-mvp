"""M05 支付事件集成测试：T07 重复通知并发去重、T08 金额错误、T10 退款乱序。"""

from __future__ import annotations

import hashlib
import uuid
from concurrent.futures import ThreadPoolExecutor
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
    PaymentEvent,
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


def test_paid_event_creates_entitlement_and_delivery_without_double_charge(api) -> None:
    delivery_bytes = b"PAID-DELIVERY-V1"
    version = _make_product_version(api, key="pay1", delivery_bytes=delivery_bytes)
    order_id = _create_order(api, version["product_version_id"], key="po1").json()["order_id"]
    response = _post_payment(api, key="pp1", event_id="evt-paid-1", order_id=order_id, amount_fen=1990)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "paid"
    assert body["delivery_status"] == "delivered"
    assert body["entitlement_id"]
    assert body["delivery_id"]
    assert body["deduplicated"] is False
    assert body["trace_id"] == response.headers["X-Trace-Id"]

    with api.session_factory() as session:
        order = session.get(Order, uuid.UUID(order_id))
        assert order.status == "paid"
        assert order.delivery_status == "delivered"
        assert order.amount_fen == 1990
        events = session.scalars(select(PaymentEvent).where(PaymentEvent.order_id == order.id)).all()
        assert len(events) == 1
        assert events[0].result == "paid"
        assert events[0].channel == "xiaohongshu"
        assert events[0].merchant_id == "mock-shop"
        entitlements = session.scalars(select(Entitlement).where(Entitlement.order_id == order.id)).all()
        assert len(entitlements) == 1
        assert entitlements[0].status == "active"
        deliveries = session.scalars(select(Delivery).where(Delivery.order_id == order.id)).all()
        assert len(deliveries) == 1
        assert deliveries[0].status == "succeeded"
        assert deliveries[0].attempt == 1
        assert deliveries[0].sha256 == hashlib.sha256(delivery_bytes).hexdigest()
        logs = session.scalars(select(AuditLog).where(AuditLog.action == "order.paid")).all()
        assert len(logs) == 1
        assert logs[0].after_state["entitlement_id"] == body["entitlement_id"]


def test_t07_concurrent_duplicate_events_create_single_entitlement_and_delivery(api) -> None:
    version = _make_product_version(api, key="pay7")
    order_id = _create_order(api, version["product_version_id"], key="po7").json()["order_id"]

    def deliver_once(index: int) -> dict:
        response = _post_payment(
            api,
            key=f"pp7-{index}",
            event_id="evt-t07-dup",
            order_id=order_id,
            amount_fen=1990,
        )
        assert response.status_code == 200, response.text
        return response.json()

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(deliver_once, range(10)))

    assert len(results) == 10
    assert sum(1 for item in results if item["deduplicated"] is False) == 1
    assert sum(1 for item in results if item["deduplicated"] is True) == 9
    assert {item["status"] for item in results} == {"paid"}
    entitlement_ids = {item["entitlement_id"] for item in results}
    delivery_ids = {item["delivery_id"] for item in results}
    assert len(entitlement_ids) == 1
    assert len(delivery_ids) == 1

    with api.session_factory() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(PaymentEvent)
                .where(PaymentEvent.event_id == "evt-t07-dup")
            )
            == 1
        )
        assert session.scalar(select(func.count()).select_from(Entitlement)) == 1
        assert session.scalar(select(func.count()).select_from(Delivery)) == 1
        assert (
            session.scalar(
                select(func.count()).select_from(Delivery).where(Delivery.status == "succeeded")
            )
            == 1
        )
        order = session.get(Order, uuid.UUID(order_id))
        assert order.status == "paid"
        assert order.delivery_status == "delivered"

    # 不同 event_id 的同订单 paid：仍只有 1 份权益，返回 already_paid
    second = _post_payment(
        api, key="pp7-second", event_id="evt-t07-second", order_id=order_id, amount_fen=1990
    )
    assert second.status_code == 200, second.text
    assert second.json()["already_paid"] is True
    assert second.json()["deduplicated"] is False
    assert second.json()["entitlement_id"] in entitlement_ids
    with api.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(PaymentEvent)) == 2
        assert session.scalar(select(func.count()).select_from(Entitlement)) == 1
        assert session.scalar(select(func.count()).select_from(Delivery)) == 1

    # 原事件重放：返回已有结果，不再产生权益/交付
    replay = _post_payment(
        api, key="pp7-replay", event_id="evt-t07-dup", order_id=order_id, amount_fen=1990
    )
    assert replay.status_code == 200
    assert replay.json()["deduplicated"] is True
    assert replay.json()["result"] == "paid"
    assert replay.json()["entitlement_id"] in entitlement_ids
    with api.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(PaymentEvent)) == 2
        assert session.scalar(select(func.count()).select_from(Entitlement)) == 1
        assert session.scalar(select(func.count()).select_from(Delivery)) == 1


def test_t08_amount_mismatch_requires_reconciliation_without_entitlement(api) -> None:
    version = _make_product_version(api, key="pay8")
    order_id = _create_order(api, version["product_version_id"], key="po8").json()["order_id"]
    response = _post_payment(
        api, key="pp8", event_id="evt-t08-short", order_id=order_id, amount_fen=1
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["reconciliation_required"] is True
    assert body["status"] == "reconciliation_required"
    assert "entitlement_id" not in body
    assert body["deduplicated"] is False

    with api.session_factory() as session:
        order = session.get(Order, uuid.UUID(order_id))
        assert order.status == "reconciliation_required"
        assert order.amount_fen == 1990
        assert session.scalar(select(func.count()).select_from(Entitlement)) == 0
        assert session.scalar(select(func.count()).select_from(Delivery)) == 0
        event = session.scalar(select(PaymentEvent).where(PaymentEvent.event_id == "evt-t08-short"))
        assert event.result == "amount_mismatch"
        assert event.amount_fen == 1
        logs = session.scalars(
            select(AuditLog).where(AuditLog.action == "order.reconciliation_required")
        ).all()
        assert len(logs) == 1

    replay = _post_payment(
        api, key="pp8-replay", event_id="evt-t08-short", order_id=order_id, amount_fen=1
    )
    assert replay.status_code == 200
    assert replay.json()["deduplicated"] is True
    assert replay.json()["reconciliation_required"] is True

    # 禁止自动补差：对账中的订单即使收到正确金额的新事件也不自动发权益
    corrected = _post_payment(
        api, key="pp8-corrected", event_id="evt-t08-corrected", order_id=order_id, amount_fen=1990
    )
    assert corrected.status_code == 200
    assert corrected.json()["reconciliation_required"] is True
    assert corrected.json()["status"] == "reconciliation_required"
    with api.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Entitlement)) == 0
        assert session.get(Order, uuid.UUID(order_id)).status == "reconciliation_required"


def test_currency_mismatch_requires_reconciliation(api) -> None:
    version = _make_product_version(api, key="pay8c")
    order_id = _create_order(api, version["product_version_id"], key="po8c").json()["order_id"]
    response = _post_payment(
        api,
        key="pp8c",
        event_id="evt-t08-currency",
        order_id=order_id,
        amount_fen=1990,
        currency="USD",
    )
    assert response.status_code == 200, response.text
    assert response.json()["reconciliation_required"] is True
    with api.session_factory() as session:
        assert session.get(Order, uuid.UUID(order_id)).status == "reconciliation_required"
        assert session.scalar(select(func.count()).select_from(Entitlement)) == 0
        event = session.scalar(
            select(PaymentEvent).where(PaymentEvent.event_id == "evt-t08-currency")
        )
        assert event.result == "amount_mismatch"


def test_t10_refund_then_replayed_paid_stays_refunded_and_blocks_download(api) -> None:
    delivery_bytes = b"T10-SECRET-DELIVERY"
    version = _make_product_version(api, key="pay10", delivery_bytes=delivery_bytes)
    order_id = _create_order(api, version["product_version_id"], key="po10").json()["order_id"]
    paid = _post_payment(
        api, key="pp10-paid", event_id="evt-t10-paid", order_id=order_id, amount_fen=1990
    )
    assert paid.status_code == 200, paid.text
    entitlement_id = paid.json()["entitlement_id"]
    assert paid.json()["delivery_id"]

    refunded = _post_payment(
        api,
        key="pp10-refund",
        event_id="evt-t10-refund",
        order_id=order_id,
        amount_fen=1990,
        event_type="refunded",
    )
    assert refunded.status_code == 200, refunded.text
    body = refunded.json()
    assert body["status"] == "refunded"
    assert body["refunded"] is True
    assert body["entitlement_status"] == "revoked"

    with api.session_factory() as session:
        order = session.get(Order, uuid.UUID(order_id))
        assert order.status == "refunded"
        entitlement = session.get(Entitlement, uuid.UUID(entitlement_id))
        assert entitlement.status == "revoked"
        assert entitlement.revoked_at is not None
        assert (
            session.scalar(
                select(func.count())
                .select_from(Delivery)
                .where(Delivery.order_id == order.id, Delivery.status == "pending")
            )
            == 0
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(Delivery)
                .where(Delivery.order_id == order.id, Delivery.status == "succeeded")
            )
            == 1
        )

    second_refund = _post_payment(
        api,
        key="pp10-refund-2",
        event_id="evt-t10-refund-2",
        order_id=order_id,
        amount_fen=1990,
        event_type="refunded",
    )
    assert second_refund.status_code == 200
    assert second_refund.json()["result"] == "already_refunded"

    replay = _post_payment(
        api,
        key="pp10-replay",
        event_id="evt-t10-paid-replay",
        order_id=order_id,
        amount_fen=1990,
    )
    assert replay.status_code == 200, replay.text
    assert replay.json()["status"] == "refunded"
    assert replay.json()["result"] == "ignored_refunded"
    with api.session_factory() as session:
        order = session.get(Order, uuid.UUID(order_id))
        assert order.status == "refunded"
        assert order.amount_fen == 1990
        entitlement = session.get(Entitlement, uuid.UUID(entitlement_id))
        assert entitlement.status == "revoked"
        assert session.scalar(select(func.count()).select_from(Entitlement)) == 1
        assert session.scalar(select(func.count()).select_from(Delivery)) == 1
        assert session.scalar(select(func.count()).select_from(PaymentEvent)) == 4

    download = api.client.get(
        f"/api/v1/entitlements/{entitlement_id}/download",
        headers=OPERATOR,
        params={"buyer_id": "buyer-demo-001"},
    )
    assert download.status_code in (403, 404)
    assert delivery_bytes not in download.content
    assert b"T10-SECRET-DELIVERY" not in download.content
    assert "buyer-demo-001" not in download.text


def test_partial_refund_marks_reconciliation_required(api) -> None:
    version = _make_product_version(api, key="pay11")
    order_id = _create_order(api, version["product_version_id"], key="po11").json()["order_id"]
    paid = _post_payment(
        api, key="pp11-paid", event_id="evt-t11-paid", order_id=order_id, amount_fen=1990
    )
    assert paid.status_code == 200
    partial = _post_payment(
        api,
        key="pp11-refund",
        event_id="evt-t11-partial",
        order_id=order_id,
        amount_fen=1000,
        event_type="refunded",
    )
    assert partial.status_code == 200, partial.text
    assert partial.json()["reconciliation_required"] is True
    with api.session_factory() as session:
        assert session.get(Order, uuid.UUID(order_id)).status == "reconciliation_required"
        event = session.scalar(select(PaymentEvent).where(PaymentEvent.event_id == "evt-t11-partial"))
        assert event.result == "amount_mismatch"
        assert session.get(Order, uuid.UUID(order_id)).amount_fen == 1990


def test_same_event_id_on_another_order_is_deduplicated(api) -> None:
    version = _make_product_version(api, key="pay12")
    first_order = _create_order(
        api, version["product_version_id"], key="po12-a", external_order_id="ext-12-a"
    ).json()["order_id"]
    second_order = _create_order(
        api, version["product_version_id"], key="po12-b", external_order_id="ext-12-b"
    ).json()["order_id"]

    first = _post_payment(
        api, key="pp12-a", event_id="evt-shared", order_id=first_order, amount_fen=1990
    )
    assert first.status_code == 200, first.text
    second = _post_payment(
        api, key="pp12-b", event_id="evt-shared", order_id=second_order, amount_fen=1990
    )
    assert second.status_code == 200, second.text
    assert second.json()["deduplicated"] is True
    assert second.json()["order_id"] == first_order
    with api.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(PaymentEvent)) == 1
        assert session.get(Order, uuid.UUID(second_order)).status == "pending"
        assert session.scalar(select(func.count()).select_from(Entitlement)) == 1


def test_payment_event_validation_idempotency_and_workspace_scope(api) -> None:
    version = _make_product_version(api, key="pay13")
    order_id = _create_order(api, version["product_version_id"], key="po13").json()["order_id"]
    payload = {
        "event_id": "evt-13",
        "order_id": order_id,
        "amount_fen": 1990,
        "currency": "CNY",
        "type": "paid",
    }

    missing_key = api.client.post("/api/v1/test/payments", headers=OPERATOR, json=payload)
    assert missing_key.status_code == 422
    assert missing_key.json()["error"]["code"] == "idempotency_key_required"

    extra = api.client.post(
        "/api/v1/test/payments",
        headers={**OPERATOR, "Idempotency-Key": "pp13-extra"},
        json={**payload, "merchant_id": "hack"},
    )
    assert extra.status_code == 422
    assert extra.json()["error"]["code"] == "validation_failed"

    bad_type = api.client.post(
        "/api/v1/test/payments",
        headers={**OPERATOR, "Idempotency-Key": "pp13-type"},
        json={**payload, "type": "chargeback"},
    )
    assert bad_type.status_code == 422
    assert bad_type.json()["error"]["code"] == "validation_failed"

    unknown_order = _post_payment(
        api, key="pp13-unknown", event_id="evt-13-x", order_id=str(uuid.uuid4()), amount_fen=1990
    )
    assert unknown_order.status_code == 404
    assert unknown_order.json()["error"]["code"] == "not_found"

    other = _create_other_workspace(api)
    cross = _post_payment(
        api,
        key="pp13-cross",
        event_id="evt-13-cross",
        order_id=order_id,
        amount_fen=1990,
        headers=other["support"],
    )
    assert cross.status_code == 404
    assert cross.json()["error"]["code"] == "not_found"

    first = _post_payment(api, key="pp13-same", event_id="evt-13", order_id=order_id, amount_fen=1990)
    replay = _post_payment(
        api, key="pp13-same", event_id="evt-13", order_id=order_id, amount_fen=1990
    )
    assert first.status_code == 200, first.text
    assert replay.status_code == 200, replay.text
    assert replay.json()["entitlement_id"] == first.json()["entitlement_id"]
    with api.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(PaymentEvent)) == 1
        assert session.scalar(select(func.count()).select_from(Entitlement)) == 1
