"""M06 T16 环境隔离专项验证（飞书 04 / 05.1）。

覆盖：
- prod / staging 不注册任何 /api/v1/test/* 路由，直接请求返回 404
- prod（demo_tokens_enabled=False）下存在演示种子用户时，验证 DEMO_TOKENS 是否被拒绝
- test_payments.router 即使被误挂到非 local app，路由内 _ensure_local 守卫仍拦截返回 404
- 启动自检拒绝所有 prod / staging 危险配置组合（直接抛 RuntimeError）
"""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from app.main import create_app
from app.routers import test_payments as test_payments_router
from app.seed_demo import WORKSPACE_ID, seed_demo
from siyu_application.settings import DEMO_TOKENS, load_settings
from siyu_persistence.models import (
    Delivery,
    Entitlement,
    Order,
    OrderItem,
    PaymentEvent,
    Product,
    ProductVersion,
    User,
    Workspace,
)
from siyu_persistence.repositories import hash_token

from ..conftest import auth

REPO_ROOT = Path(__file__).resolve().parents[2]
TRUNCATE_SQL = (
    "TRUNCATE audit_logs, idempotency_keys, worker_heartbeats, deliveries, entitlements, "
    "payment_events, order_items, orders, metrics, publications, reviews, drafts, "
    "steps, jobs, runs, product_assets, product_versions, products, asset_pages, "
    "assets, users, workspaces, seed_markers"
)


def _prod_settings(database_url: str, storage_dir: Path):
    return load_settings(
        app_env="prod",
        payment_provider="alipay",
        model_provider="real",
        demo_tokens_enabled=False,
        allow_external_send=False,
        database_url=database_url,
        storage_dir=storage_dir,
        alembic_ini=REPO_ROOT / "alembic.ini",
    )


def _staging_settings(database_url: str, storage_dir: Path):
    return load_settings(
        app_env="staging",
        payment_provider="alipay",
        model_provider="mock",
        demo_tokens_enabled=False,
        allow_external_send=False,
        database_url=database_url,
        storage_dir=storage_dir,
        alembic_ini=REPO_ROOT / "alembic.ini",
    )


def _assert_no_test_routes_and_404(app) -> None:
    route_paths = [getattr(route, "path", "") for route in app.routes]
    openapi_paths = list(app.openapi()["paths"].keys())

    assert not any(p.startswith("/api/v1/test/") for p in route_paths), route_paths
    assert not any(p.startswith("/api/v1/test/") for p in openapi_paths), openapi_paths
    assert "/api/v1/test/orders" not in openapi_paths
    assert "/api/v1/test/payments" not in openapi_paths

    client = TestClient(app, raise_server_exceptions=False)
    order_resp = client.post(
        "/api/v1/test/orders",
        headers={"Idempotency-Key": "t16-no-test-order"},
        json={"product_version_id": str(uuid.uuid4()), "buyer_id": "buyer-t16"},
    )
    assert order_resp.status_code == 404, order_resp.text

    pay_resp = client.post(
        "/api/v1/test/payments",
        headers={"Idempotency-Key": "t16-no-test-payment"},
        json={
            "event_id": "evt-t16-none",
            "order_id": str(uuid.uuid4()),
            "amount_fen": 1990,
            "currency": "CNY",
            "type": "paid",
        },
    )
    assert pay_resp.status_code == 404, pay_resp.text


def test_t16_prod_routes_exclude_test_payment_endpoints(
    migrated_database: str, tmp_path: Path
) -> None:
    settings = _prod_settings(migrated_database, tmp_path / "prod-private")
    assert settings.app_env == "prod"
    assert settings.is_local is False
    assert settings.demo_tokens_enabled is False

    app = create_app(settings)
    try:
        _assert_no_test_routes_and_404(app)
    finally:
        app.state.engine.dispose()


def test_t16_staging_routes_exclude_test_payment_endpoints(
    migrated_database: str, tmp_path: Path
) -> None:
    settings = _staging_settings(migrated_database, tmp_path / "staging-private")
    assert settings.app_env == "staging"
    assert settings.is_local is False
    assert settings.demo_tokens_enabled is False

    app = create_app(settings)
    try:
        _assert_no_test_routes_and_404(app)
    finally:
        app.state.engine.dispose()


def test_t16_prod_rejects_demo_tokens_for_orders_and_delivery(
    migrated_database: str, tmp_path: Path
) -> None:
    storage_dir = tmp_path / "prod-demo-check"
    settings = _prod_settings(migrated_database, storage_dir)
    app = create_app(settings)
    delivery_bytes = b"PROD-SECRET-DELIVERY-BYTES-T16"
    buyer_id = "buyer-prod-real-001"
    real_prod_token = "prod-non-demo-operator-token-9f8e7d"

    try:
        # 前置条件：数据库中已存在演示种子用户（不绕过此前提），同时存在一条真实已支付生产订单与权益
        with app.state.session_factory() as session:
            session.execute(text(TRUNCATE_SQL))
            session.commit()
            seed_demo(session)

            real_user_id = uuid.uuid4()
            session.add(
                User(
                    id=real_user_id,
                    workspace_id=WORKSPACE_ID,
                    email="prod-op@company.example",
                    display_name="生产运营",
                    role="operator",
                    status="active",
                    token_hash=hash_token(real_prod_token),
                    version=1,
                )
            )
            product_id = uuid.uuid4()
            version_id = uuid.uuid4()
            delivery_key = f"deliveries/{product_id}/{version_id}/prod.bin"
            delivery_sha = hashlib.sha256(delivery_bytes).hexdigest()
            app.state.storage.put_bytes(delivery_key, delivery_bytes)

            session.add(
                Product(
                    id=product_id,
                    workspace_id=WORKSPACE_ID,
                    title="生产商品",
                    status="draft",
                    created_by=real_user_id,
                    version=1,
                )
            )
            session.flush()
            session.add(
                ProductVersion(
                    id=version_id,
                    workspace_id=WORKSPACE_ID,
                    product_id=product_id,
                    revision=1,
                    price_fen=1990,
                    currency="CNY",
                    file_hash=delivery_sha,
                    delivery_object_key=delivery_key,
                    delivery_sha256=delivery_sha,
                    status="locked",
                    created_by=real_user_id,
                )
            )
            session.flush()

            order_id = uuid.uuid4()
            order_item_id = uuid.uuid4()
            entitlement_id = uuid.uuid4()
            session.add(
                Order(
                    id=order_id,
                    workspace_id=WORKSPACE_ID,
                    channel="xiaohongshu",
                    merchant_id="prod-shop",
                    external_order_id="prod-ext-001",
                    buyer_id=buyer_id,
                    product_version_id=version_id,
                    amount_fen=1990,
                    currency="CNY",
                    status="paid",
                    delivery_status="pending",
                )
            )
            session.flush()
            session.add(
                OrderItem(
                    id=order_item_id,
                    workspace_id=WORKSPACE_ID,
                    order_id=order_id,
                    product_version_id=version_id,
                    price_fen=1990,
                )
            )
            session.flush()
            session.add(
                Entitlement(
                    id=entitlement_id,
                    workspace_id=WORKSPACE_ID,
                    order_id=order_id,
                    order_item_id=order_item_id,
                    product_version_id=version_id,
                    buyer_id=buyer_id,
                    type="download",
                    status="active",
                )
            )
            session.commit()

        client = TestClient(app, raise_server_exceptions=False)

        # 非演示真实令牌在 prod 正常鉴权
        real_me = client.get("/api/v1/me", headers=auth(real_prod_token))
        assert real_me.status_code == 200, real_me.text

        # prod + demo_tokens_enabled=False 下，全部 5 个 DEMO_TOKENS 必须被 401 拒绝，绝不触发生产交付或泄露文件
        for role, demo_token in DEMO_TOKENS.items():
            headers = auth(demo_token)

            me_resp = client.get("/api/v1/me", headers=headers)
            assert me_resp.status_code == 401, f"DEMO_TOKENS[{role}] 访问 /me 未返回 401：{me_resp.status_code}"
            assert me_resp.json()["error"]["code"] == "unauthenticated"

            deliver_resp = client.post(
                f"/api/v1/orders/{order_id}/deliveries",
                headers={**headers, "Idempotency-Key": f"t16-demo-deliver-{role}"},
            )
            assert (
                deliver_resp.status_code == 401
            ), f"DEMO_TOKENS[{role}] 触发交付未返回 401：{deliver_resp.status_code}"

            dl_resp = client.get(
                f"/api/v1/entitlements/{entitlement_id}/download",
                headers=headers,
                params={"buyer_id": buyer_id},
            )
            assert (
                dl_resp.status_code == 401
            ), f"DEMO_TOKENS[{role}] 下载权益未返回 401：{dl_resp.status_code}"
            assert delivery_bytes not in dl_resp.content

        with app.state.session_factory() as session:
            assert session.scalar(select(func.count()).select_from(Delivery)) == 0
    finally:
        app.state.engine.dispose()


def test_t16_test_router_inner_guard_refuses_non_local(
    migrated_database: str, tmp_path: Path
) -> None:
    settings = _prod_settings(migrated_database, tmp_path / "prod-inner-guard")
    app = create_app(settings)
    # 模拟误操作：在非 local 应用上手工挂载 test_payments.router
    app.include_router(test_payments_router.router)
    non_demo_token = "prod-inner-guard-operator-token"

    try:
        with app.state.session_factory() as session:
            session.execute(text(TRUNCATE_SQL))
            session.commit()
            ws_id = uuid.uuid4()
            session.add(Workspace(id=ws_id, name="生产工作空间"))
            session.flush()
            session.add(
                User(
                    id=uuid.uuid4(),
                    workspace_id=ws_id,
                    email="prod-guard@company.example",
                    display_name="生产运营",
                    role="operator",
                    status="active",
                    token_hash=hash_token(non_demo_token),
                    version=1,
                )
            )
            session.commit()

        client = TestClient(app, raise_server_exceptions=False)
        headers = auth(non_demo_token)

        order_resp = client.post(
            "/api/v1/test/orders",
            headers={**headers, "Idempotency-Key": "t16-inner-order"},
            json={"product_version_id": str(uuid.uuid4()), "buyer_id": "buyer-inner"},
        )
        assert order_resp.status_code == 404, order_resp.text
        assert order_resp.json()["error"]["code"] == "not_found"

        pay_resp = client.post(
            "/api/v1/test/payments",
            headers={**headers, "Idempotency-Key": "t16-inner-payment"},
            json={
                "event_id": "evt-inner-guard",
                "order_id": str(uuid.uuid4()),
                "amount_fen": 1990,
                "currency": "CNY",
                "type": "paid",
            },
        )
        assert pay_resp.status_code == 404, pay_resp.text
        assert pay_resp.json()["error"]["code"] == "not_found"

        with app.state.session_factory() as session:
            assert session.scalar(select(func.count()).select_from(Order)) == 0
            assert session.scalar(select(func.count()).select_from(PaymentEvent)) == 0
    finally:
        app.state.engine.dispose()


@pytest.mark.parametrize(
    ("overrides", "expected_fragment"),
    [
        pytest.param(
            {
                "app_env": "prod",
                "payment_provider": "mock",
                "model_provider": "real",
                "demo_tokens_enabled": False,
                "allow_external_send": False,
            },
            "payment_provider=mock",
            id="prod-mock-payment",
        ),
        pytest.param(
            {
                "app_env": "prod",
                "payment_provider": "alipay",
                "model_provider": "mock",
                "demo_tokens_enabled": False,
                "allow_external_send": False,
            },
            "model_provider=mock",
            id="prod-mock-model",
        ),
        pytest.param(
            {
                "app_env": "prod",
                "payment_provider": "alipay",
                "model_provider": "real",
                "demo_tokens_enabled": True,
                "allow_external_send": False,
            },
            "demo_tokens_enabled=true",
            id="prod-demo-tokens",
        ),
        pytest.param(
            {
                "app_env": "prod",
                "payment_provider": "alipay",
                "model_provider": "real",
                "demo_tokens_enabled": False,
                "allow_external_send": True,
            },
            "allow_external_send=true",
            id="prod-external-send",
        ),
        pytest.param(
            {
                "app_env": "staging",
                "payment_provider": "mock",
                "model_provider": "mock",
                "demo_tokens_enabled": False,
                "allow_external_send": False,
            },
            "payment_provider=mock",
            id="staging-mock-payment",
        ),
        pytest.param(
            {
                "app_env": "staging",
                "payment_provider": "alipay",
                "model_provider": "mock",
                "demo_tokens_enabled": True,
                "allow_external_send": False,
            },
            "demo_tokens_enabled=true",
            id="staging-demo-tokens",
        ),
        pytest.param(
            {
                "app_env": "staging",
                "payment_provider": "alipay",
                "model_provider": "mock",
                "demo_tokens_enabled": False,
                "allow_external_send": True,
            },
            "allow_external_send=true",
            id="staging-external-send",
        ),
    ],
)
def test_t16_startup_guard_blocks_unsafe_prod_and_staging_configs(
    migrated_database: str,
    tmp_path: Path,
    overrides: dict[str, object],
    expected_fragment: str,
) -> None:
    settings = load_settings(
        database_url=migrated_database,
        storage_dir=tmp_path / "blocked",
        alembic_ini=REPO_ROOT / "alembic.ini",
        **overrides,
    )
    with pytest.raises(RuntimeError) as excinfo:
        create_app(settings)
    assert expected_fragment in str(excinfo.value)
