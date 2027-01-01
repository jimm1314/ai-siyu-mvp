"""M06 T15 备份恢复专项端到端测试：隔离库还原并抽查样本 A。

严格对应飞书分册 04「T15 备份恢复」口径：
在隔离库还原备份并抽查 A → 文件摘要、订单数、权益数及退款状态一致。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import uuid
from pathlib import Path

import psycopg
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.main import create_app
from app.seed_demo import seed_demo
from siyu_application.settings import DEMO_TOKENS, load_settings

from ..conftest import auth
from ..pdf_samples import sample_a_pdf
from .test_ops_scripts import (
    BACKUP_SCRIPT,
    PG_DUMP_MAJOR,
    PG_RESTORE_MAJOR,
    PSQL_MAJOR,
    RESTORE_SCRIPT,
    requires_pg_tools,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
TRUNCATE_SQL = (
    "TRUNCATE audit_logs, idempotency_keys, worker_heartbeats, deliveries, entitlements, "
    "payment_events, order_items, orders, metrics, publications, reviews, drafts, "
    "steps, jobs, runs, product_assets, product_versions, products, asset_pages, "
    "assets, users, workspaces, seed_markers"
)

OPERATOR = auth(DEMO_TOKENS["operator"])
SUPPORT = auth(DEMO_TOKENS["support"])
FINANCE = auth(DEMO_TOKENS["finance"])


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _run(args: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    full_env = os.environ.copy()
    if env:
        full_env.update(env)
    return subprocess.run(
        args,
        cwd=str(REPO_ROOT),
        env=full_env,
        capture_output=True,
        text=True,
        check=False,
    )


def _db_dsn(url: str, *, dbname: str | None = None) -> str:
    parsed = make_url(url)
    target_name = dbname or parsed.database or "ai_siyu_test"
    return (
        f"host={parsed.host} port={parsed.port or 5432} user={parsed.username} "
        f"password={parsed.password} dbname={target_name}"
    )


def _drop_database(admin_dsn: str, dbname: str) -> None:
    with psycopg.connect(admin_dsn, autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)')


def _snapshot_database(dsn: str) -> dict:
    """采集用于 T15 前后一致性比对的核心表快照。"""
    with psycopg.connect(dsn) as conn:
        orders = [
            (str(r[0]), r[1], r[2], r[3], r[4], r[5], str(r[6]))
            for r in conn.execute(
                "SELECT id, status, delivery_status, amount_fen, currency, buyer_id, product_version_id "
                "FROM orders ORDER BY id"
            ).fetchall()
        ]
        entitlements = [
            (str(r[0]), str(r[1]), str(r[2]), r[3], r[4], r[5], bool(r[6]))
            for r in conn.execute(
                "SELECT id, order_id, product_version_id, buyer_id, type, status, "
                "(revoked_at IS NOT NULL) AS has_revoked_at "
                "FROM entitlements ORDER BY id"
            ).fetchall()
        ]
        deliveries = [
            (str(r[0]), str(r[1]), str(r[2]), r[3], r[4], r[5], r[6], r[7], r[8])
            for r in conn.execute(
                "SELECT id, order_id, entitlement_id, status, attempt, object_key, sha256, receipt, error "
                "FROM deliveries ORDER BY id"
            ).fetchall()
        ]
        payment_events = [
            (str(r[0]), str(r[1]), r[2], r[3], r[4], r[5], r[6], r[7], r[8])
            for r in conn.execute(
                "SELECT id, order_id, channel, merchant_id, event_id, type, amount_fen, currency, result "
                "FROM payment_events ORDER BY id"
            ).fetchall()
        ]
        product_versions = [
            (str(r[0]), str(r[1]), r[2], r[3], r[4], r[5], r[6], r[7], r[8])
            for r in conn.execute(
                "SELECT id, product_id, revision, price_fen, currency, file_hash, "
                "delivery_object_key, delivery_sha256, status "
                "FROM product_versions ORDER BY id"
            ).fetchall()
        ]
        alembic_version = [
            str(r[0])
            for r in conn.execute(
                "SELECT version_num FROM alembic_version ORDER BY version_num"
            ).fetchall()
        ]
    return {
        "orders": orders,
        "entitlements": entitlements,
        "deliveries": deliveries,
        "payment_events": payment_events,
        "product_versions": product_versions,
        "alembic_version": alembic_version,
    }


@requires_pg_tools
def test_t15_backup_restore_sample_a_consistency(tmp_path: Path, migrated_database: str) -> None:
    assert PG_DUMP_MAJOR is not None and PG_DUMP_MAJOR >= 16
    assert PG_RESTORE_MAJOR is not None and PG_RESTORE_MAJOR >= 16
    assert PSQL_MAJOR is not None and PSQL_MAJOR >= 16

    src_storage = tmp_path / "src_storage"
    source_settings = load_settings(
        app_env="test",
        database_url=migrated_database,
        storage_dir=src_storage,
        alembic_ini=REPO_ROOT / "alembic.ini",
        worker_heartbeat_stale_seconds=30,
    )
    source_app = create_app(source_settings)
    isolated_app = None
    parsed_source = make_url(migrated_database)
    source_db_name = parsed_source.database or "ai_siyu_test"
    isolated_db = f"{source_db_name[:45]}_t15_{uuid.uuid4().hex[:8]}"
    admin_dsn = _db_dsn(migrated_database, dbname="postgres")

    try:
        with source_app.state.session_factory() as session:
            session.execute(text(TRUNCATE_SQL))
            session.commit()
            seed_demo(session)

        client = TestClient(source_app, raise_server_exceptions=False)

        # 1. 上传样本 A（展示和销售授权有效）
        sample_pdf_bytes = sample_a_pdf()
        asset_resp = client.post(
            "/api/v1/assets",
            headers={**OPERATOR, "Idempotency-Key": "t15-asset-a"},
            files={"file": ("sample_a.pdf", sample_pdf_bytes, "application/pdf")},
            data={
                "rights": "display_and_sales",
                "evidence": "contract-sample-a-t15-2026",
                "expires_at": "2099-01-01T00:00:00Z",
            },
        )
        assert asset_resp.status_code in (200, 201), asset_resp.text
        asset_id = asset_resp.json()["asset_id"]

        # 2. 创建商品、版本 v1（价格 1990 分，附带样本 A 交付文件）并锁定
        product_resp = client.post(
            "/api/v1/products",
            headers={**OPERATOR, "Idempotency-Key": "t15-product-a"},
            json={"title": "样本 A 原创三日复习计划（T15）"},
        )
        assert product_resp.status_code == 201, product_resp.text
        product_id = product_resp.json()["product_id"]

        delivery_bytes = sample_pdf_bytes
        expected_sha256 = _sha256(delivery_bytes)
        expected_size = len(delivery_bytes)

        version_resp = client.post(
            f"/api/v1/products/{product_id}/versions",
            headers={**OPERATOR, "Idempotency-Key": "t15-version-v1"},
            data={"asset_ids": [asset_id], "price_fen": 1990, "currency": "CNY"},
            files={"delivery_file": ("sample_a_v1.pdf", delivery_bytes, "application/pdf")},
        )
        assert version_resp.status_code == 201, version_resp.text
        version_body = version_resp.json()
        version_id = version_body["product_version_id"]
        delivery_object_key = version_body["delivery_object_key"]
        assert delivery_object_key
        assert version_body["revision"] == 1
        assert version_body["price_fen"] == 1990
        assert version_body["delivery_sha256"] == expected_sha256

        lock_resp = client.post(
            f"/api/v1/products/{product_id}/versions/{version_id}/lock",
            headers={**OPERATOR, "Idempotency-Key": "t15-lock-v1"},
        )
        assert lock_resp.status_code == 200, lock_resp.text
        assert lock_resp.json()["status"] == "locked"

        # 3. 订单 1（已付款）：下单 -> 模拟付款 -> 校验 paid / active / succeeded
        order1_resp = client.post(
            "/api/v1/test/orders",
            headers={**OPERATOR, "Idempotency-Key": "t15-order-1"},
            json={
                "product_version_id": version_id,
                "buyer_id": "buyer-t15-paid",
                "external_order_id": "ext-t15-paid-001",
            },
        )
        assert order1_resp.status_code == 201, order1_resp.text
        paid_order_id = order1_resp.json()["order_id"]

        pay1_resp = client.post(
            "/api/v1/test/payments",
            headers={**OPERATOR, "Idempotency-Key": "t15-pay-1"},
            json={
                "event_id": "evt-t15-paid-001",
                "order_id": paid_order_id,
                "amount_fen": 1990,
                "currency": "CNY",
                "type": "paid",
            },
        )
        assert pay1_resp.status_code == 200, pay1_resp.text
        pay1_body = pay1_resp.json()
        assert pay1_body["status"] == "paid"
        assert pay1_body["delivery_status"] == "delivered"
        paid_entitlement_id = pay1_body["entitlement_id"]
        assert paid_entitlement_id
        assert pay1_body["delivery_id"]

        order1_detail = client.get(f"/api/v1/orders/{paid_order_id}", headers=SUPPORT)
        assert order1_detail.status_code == 200, order1_detail.text
        order1_payload = order1_detail.json()
        assert order1_payload["status"] == "paid"
        assert [item["status"] for item in order1_payload["entitlements"]] == ["active"]
        assert [item["status"] for item in order1_payload["deliveries"]] == ["succeeded"]

        # 4. 订单 2（已退款）：下单 -> 模拟付款 -> 财务退款 -> 校验 refunded / revoked
        order2_resp = client.post(
            "/api/v1/test/orders",
            headers={**OPERATOR, "Idempotency-Key": "t15-order-2"},
            json={
                "product_version_id": version_id,
                "buyer_id": "buyer-t15-refund",
                "external_order_id": "ext-t15-refund-001",
            },
        )
        assert order2_resp.status_code == 201, order2_resp.text
        refunded_order_id = order2_resp.json()["order_id"]

        pay2_resp = client.post(
            "/api/v1/test/payments",
            headers={**OPERATOR, "Idempotency-Key": "t15-pay-2"},
            json={
                "event_id": "evt-t15-refund-paid-001",
                "order_id": refunded_order_id,
                "amount_fen": 1990,
                "currency": "CNY",
                "type": "paid",
            },
        )
        assert pay2_resp.status_code == 200, pay2_resp.text
        refunded_entitlement_id = pay2_resp.json()["entitlement_id"]
        assert refunded_entitlement_id

        refund_resp = client.post(
            f"/api/v1/orders/{refunded_order_id}/refund",
            headers={**FINANCE, "Idempotency-Key": "t15-refund-2"},
            json={"reason": "T15 备份恢复演练退款样本"},
        )
        assert refund_resp.status_code == 200, refund_resp.text
        refund_body = refund_resp.json()
        assert refund_body["status"] == "refunded"
        assert refund_body["revoked_entitlement_ids"] == [refunded_entitlement_id]

        order2_detail = client.get(f"/api/v1/orders/{refunded_order_id}", headers=SUPPORT)
        assert order2_detail.status_code == 200, order2_detail.text
        order2_payload = order2_detail.json()
        assert order2_payload["status"] == "refunded"
        assert [item["status"] for item in order2_payload["entitlements"]] == ["revoked"]
        assert order2_payload["entitlements"][0]["revoked_at"] is not None

        # 5. 从源库与源存储采集基准事实
        src_snapshot = _snapshot_database(_db_dsn(migrated_database))
        assert len(src_snapshot["orders"]) == 2
        assert len(src_snapshot["entitlements"]) == 2
        assert len(src_snapshot["deliveries"]) == 2
        assert len(src_snapshot["payment_events"]) == 2
        assert len(src_snapshot["product_versions"]) == 1
        assert len(src_snapshot["alembic_version"]) == 1

        src_orders_by_id = {row[0]: (row[0], row[1], row[3]) for row in src_snapshot["orders"]}
        assert src_orders_by_id == {
            paid_order_id: (paid_order_id, "paid", 1990),
            refunded_order_id: (refunded_order_id, "refunded", 1990),
        }

        src_entitlements_by_id = {
            row[0]: (row[0], row[5], row[6]) for row in src_snapshot["entitlements"]
        }
        assert src_entitlements_by_id == {
            paid_entitlement_id: (paid_entitlement_id, "active", False),
            refunded_entitlement_id: (refunded_entitlement_id, "revoked", True),
        }

        src_delivery_file = src_storage / delivery_object_key
        assert src_delivery_file.is_file()
        src_file_bytes = src_delivery_file.read_bytes()
        assert len(src_file_bytes) == expected_size
        assert _sha256(src_file_bytes) == expected_sha256

        # 6. 执行真实备份（ops/backup.sh）并核验 manifest.json / sha256 / 字节大小
        backup_dir = tmp_path / "backups"
        backup_env = {
            "DATABASE_URL": migrated_database,
            "STORAGE_DIR": str(src_storage),
        }
        backup_proc = _run(
            ["bash", str(BACKUP_SCRIPT), "--out", str(backup_dir)],
            env=backup_env,
        )
        assert backup_proc.returncode == 0, backup_proc.stderr
        if parsed_source.password:
            assert parsed_source.password not in (backup_proc.stdout + backup_proc.stderr)

        batch_dirs = [
            path
            for path in backup_dir.iterdir()
            if path.is_dir() and re.fullmatch(r"\d{8}", path.name)
        ]
        assert len(batch_dirs) == 1
        batch_dir = batch_dirs[0]

        manifest_path = batch_dir / "manifest.json"
        assert manifest_path.is_file()
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

        db_dump_bytes = (batch_dir / "db.dump").read_bytes()
        storage_tar_bytes = (batch_dir / "storage.tar.gz").read_bytes()
        assert db_dump_bytes.startswith(b"PGDMP")
        assert manifest["database_file"] == "db.dump"
        assert manifest["database_sha256"] == _sha256(db_dump_bytes)
        assert manifest["database_bytes"] == len(db_dump_bytes)
        assert manifest["storage_file"] == "storage.tar.gz"
        assert manifest["storage_sha256"] == _sha256(storage_tar_bytes)
        assert manifest["storage_bytes"] == len(storage_tar_bytes)

        # 7. 执行隔离还原（ops/restore.sh）到隔离库与隔离存储目录
        restored_storage = tmp_path / "restored_storage"
        _drop_database(admin_dsn, isolated_db)
        try:
            restore_proc = _run(
                [
                    "bash",
                    str(RESTORE_SCRIPT),
                    "--from",
                    str(batch_dir),
                    "--target-db",
                    isolated_db,
                    "--target-storage",
                    str(restored_storage),
                ],
                env={"DATABASE_URL": migrated_database},
            )
            assert restore_proc.returncode == 0, restore_proc.stderr
            if parsed_source.password:
                assert parsed_source.password not in (restore_proc.stdout + restore_proc.stderr)
            assert "校验通过" in restore_proc.stdout
            assert "SELECT count(*) FROM orders; -> 2" in restore_proc.stdout
            assert "SELECT count(*) FROM entitlements; -> 2" in restore_proc.stdout

            # 8. 逐条核对 T15 数据库一致性断言
            dst_snapshot = _snapshot_database(_db_dsn(migrated_database, dbname=isolated_db))

            # 8.1 orders 行数 == 2，订单 1 paid，订单 2 refunded，金额均为 1990
            assert len(dst_snapshot["orders"]) == 2
            dst_orders_by_id = {row[0]: (row[0], row[1], row[3]) for row in dst_snapshot["orders"]}
            assert dst_orders_by_id == {
                paid_order_id: (paid_order_id, "paid", 1990),
                refunded_order_id: (refunded_order_id, "refunded", 1990),
            }
            assert dst_snapshot["orders"] == src_snapshot["orders"]

            # 8.2 entitlements 行数 == 2，1 active (revoked_at IS NULL) + 1 revoked (revoked_at IS NOT NULL)
            assert len(dst_snapshot["entitlements"]) == 2
            dst_entitlements_by_id = {
                row[0]: (row[0], row[5], row[6]) for row in dst_snapshot["entitlements"]
            }
            assert dst_entitlements_by_id == {
                paid_entitlement_id: (paid_entitlement_id, "active", False),
                refunded_entitlement_id: (refunded_entitlement_id, "revoked", True),
            }
            assert dst_snapshot["entitlements"] == src_snapshot["entitlements"]

            # 8.3 deliveries / payment_events / product_versions / alembic_version 全量一致
            assert dst_snapshot["deliveries"] == src_snapshot["deliveries"]
            assert dst_snapshot["payment_events"] == src_snapshot["payment_events"]
            assert dst_snapshot["product_versions"] == src_snapshot["product_versions"]
            assert dst_snapshot["alembic_version"] == src_snapshot["alembic_version"]

            # 8.4 隔离存储目录样本 A 交付文件存在，大小与 sha256 100% 一致
            restored_delivery_file = restored_storage / delivery_object_key
            assert restored_delivery_file.is_file()
            restored_file_bytes = restored_delivery_file.read_bytes()
            assert len(restored_file_bytes) == expected_size
            assert _sha256(restored_file_bytes) == expected_sha256
            assert restored_file_bytes == delivery_bytes

            # 8.5 用 create_app 挂载隔离库 + 隔离存储，验证下载权限与退款拦截
            isolated_db_url = parsed_source.set(database=isolated_db).render_as_string(
                hide_password=False
            )
            isolated_settings = load_settings(
                app_env="test",
                database_url=isolated_db_url,
                storage_dir=restored_storage,
                alembic_ini=REPO_ROOT / "alembic.ini",
                worker_heartbeat_stale_seconds=30,
            )
            isolated_app = create_app(isolated_settings)
            isolated_client = TestClient(isolated_app, raise_server_exceptions=False)

            paid_download = isolated_client.get(
                f"/api/v1/entitlements/{paid_entitlement_id}/download",
                headers=OPERATOR,
                params={"buyer_id": "buyer-t15-paid"},
            )
            assert paid_download.status_code == 200, paid_download.text
            assert len(paid_download.content) == expected_size
            assert _sha256(paid_download.content) == expected_sha256
            assert paid_download.content == delivery_bytes

            refunded_download = isolated_client.get(
                f"/api/v1/entitlements/{refunded_entitlement_id}/download",
                headers=OPERATOR,
                params={"buyer_id": "buyer-t15-refund"},
            )
            assert refunded_download.status_code == 403, refunded_download.text
            assert refunded_download.json()["error"]["code"] == "forbidden"
            assert delivery_bytes not in refunded_download.content
            assert b"%PDF-" not in refunded_download.content
            assert "buyer-t15-refund" not in refunded_download.text
        finally:
            if isolated_app is not None:
                isolated_app.state.engine.dispose()
            _drop_database(admin_dsn, isolated_db)
    finally:
        source_app.state.engine.dispose()
