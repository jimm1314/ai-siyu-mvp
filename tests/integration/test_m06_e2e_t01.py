"""M06 T01 正常链路完整串行回归与服务重启持久性验证（飞书 04 / 09）。"""

from __future__ import annotations

import hashlib
import io
import json
import struct
import uuid
import zipfile
import zlib

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.main import create_app
from siyu_adapters.cards import CARD_HEIGHT, CARD_WIDTH, PNG_SIGNATURE
from siyu_adapters.model import MODEL_NAME, PROMPT_VERSION, ROLE_COST_FEN, MockModelProvider
from siyu_application.pipeline import claim_job, execute_run
from siyu_application.settings import DEMO_TOKENS
from siyu_persistence.models import Delivery, Entitlement, Order

from ..conftest import auth
from ..pdf_samples import sample_a_pdf

OPERATOR = auth(DEMO_TOKENS["operator"])
REVIEWER = auth(DEMO_TOKENS["reviewer"])
SUPPORT = auth(DEMO_TOKENS["support"])
FINANCE = auth(DEMO_TOKENS["finance"])
ADMIN = auth(DEMO_TOKENS["admin"])

BUYER_ID = "buyer-t01-sample-a"
DELIVERY_MARKER = b"T01-SAMPLE-A-DELIVERY-V1-MARKER"
EXPECTED_PACKAGE_FILES = {
    "manifest.json",
    "title.txt",
    "body.txt",
    "tags.txt",
    "01.png",
    "02.png",
    "03.png",
    "04.png",
}
EXPECTED_CONTENT_FILES = EXPECTED_PACKAGE_FILES - {"manifest.json"}
REQUIRED_AUDIT_ACTIONS = {
    "asset.uploaded",
    "product_version.locked",
    "draft.approved",
    "publication.prepared",
    "publication.confirmed",
    "order.created",
    "order.refunded",
    "entitlement.downloaded",
    "entitlement.download_denied",
}


def _verify_png_1080x1440(data: bytes) -> tuple[int, int]:
    assert data[:8] == PNG_SIGNATURE
    pos = 8
    width = height = 0
    idat = b""
    seen_iend = False
    while pos < len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        kind = data[pos + 4 : pos + 8]
        payload = data[pos + 8 : pos + 8 + length]
        crc = struct.unpack(">I", data[pos + 8 + length : pos + 12 + length])[0]
        assert crc == (zlib.crc32(kind + payload) & 0xFFFFFFFF)
        if kind == b"IHDR":
            width, height, bit_depth, color_type, comp, filt, interlace = struct.unpack(
                ">IIBBBBB", payload
            )
            assert (bit_depth, color_type, comp, filt, interlace) == (8, 2, 0, 0, 0)
        elif kind == b"IDAT":
            idat += payload
        elif kind == b"IEND":
            seen_iend = True
        pos += 12 + length
    assert seen_iend
    raw = zlib.decompress(idat)
    assert len(raw) == height * (1 + width * 3)
    assert (width, height) == (CARD_WIDTH, CARD_HEIGHT) == (1080, 1440)
    return width, height


def _run_t01_full_lifecycle(api) -> dict:
    """从空业务表按 T01 正常链路跑完上传、版本锁定、生成、审核、导出回填、指标、交易交付、退款与审计。"""
    # 1. 上传样本 A（display_and_sales、有效凭证、未过期）
    asset_resp = api.client.post(
        "/api/v1/assets",
        headers={**OPERATOR, "Idempotency-Key": "t01-asset-upload"},
        files={"file": ("sample_a.pdf", sample_a_pdf(), "application/pdf")},
        data={
            "rights": "display_and_sales",
            "evidence": "contract-t01-sample-a",
            "expires_at": "2099-01-01T00:00:00Z",
        },
    )
    assert asset_resp.status_code == 201, asset_resp.text
    asset_body = asset_resp.json()
    asset_id = asset_body["asset_id"]
    assert asset_body["page_count"] >= 1
    assert asset_body["page_count"] == 3
    assert asset_body["parse_status"] == "parsed"
    assert asset_body["missing_pages"] == []
    assert asset_body["rights"] == "display_and_sales"
    assert asset_body["evidence_key"] == "contract-t01-sample-a"

    # 2. 创建商品 -> 版本 v1（1990 分 + 交付文件） -> 锁定 -> 预览来源页
    product_resp = api.client.post(
        "/api/v1/products",
        headers={**OPERATOR, "Idempotency-Key": "t01-product-create"},
        json={"title": "T01 原创三日复习计划"},
    )
    assert product_resp.status_code == 201, product_resp.text
    product_id = product_resp.json()["product_id"]

    delivery_bytes = sample_a_pdf() + b"\n%" + DELIVERY_MARKER + b"\n"
    delivery_sha256 = hashlib.sha256(delivery_bytes).hexdigest()

    version_resp = api.client.post(
        f"/api/v1/products/{product_id}/versions",
        headers={**OPERATOR, "Idempotency-Key": "t01-version-v1"},
        data={"asset_ids": [asset_id], "price_fen": 1990, "currency": "CNY"},
        files={"delivery_file": ("sample_a_v1_delivery.pdf", delivery_bytes, "application/pdf")},
    )
    assert version_resp.status_code == 201, version_resp.text
    version_body = version_resp.json()
    version_id = version_body["product_version_id"]
    assert version_body["revision"] == 1
    assert version_body["price_fen"] == 1990
    assert version_body["currency"] == "CNY"
    assert version_body["delivery_sha256"] == delivery_sha256

    lock_resp = api.client.post(
        f"/api/v1/products/{product_id}/versions/{version_id}/lock",
        headers={**OPERATOR, "Idempotency-Key": "t01-version-v1-lock"},
    )
    assert lock_resp.status_code == 200, lock_resp.text
    assert lock_resp.json()["status"] == "locked"
    assert lock_resp.json()["already_locked"] is False

    preview_resp = api.client.get(
        f"/api/v1/products/{product_id}/versions/{version_id}/preview",
        headers=OPERATOR,
    )
    assert preview_resp.status_code == 200, preview_resp.text
    preview_body = preview_resp.json()
    assert len(preview_body["sources"]) == 1
    assert preview_body["sources"][0]["asset_id"] == asset_id
    pages = preview_body["sources"][0]["pages"]
    assert [p["page_no"] for p in pages] == [1, 2, 3]
    assert all((not p["is_missing"]) and p["text"].strip() for p in pages)
    assert "10 分钟复查" in pages[0]["text"]
    assert preview_body["missing_pages"] == []

    # 3. 提交生成任务（202 queued） -> worker 执行 -> 校验步骤与费用
    run_resp = api.client.post(
        "/api/v1/runs",
        headers={**OPERATOR, "Idempotency-Key": "t01-run-create"},
        json={
            "product_version_id": version_id,
            "audience": "在职备考",
            "channel": "xiaohongshu",
            "mode": "dry_run",
        },
    )
    assert run_resp.status_code == 202, run_resp.text
    run_body = run_resp.json()
    assert run_body["status"] == "queued"
    run_id = run_body["run_id"]

    with api.session_factory() as session:
        lease = claim_job(session, "worker-m06-t01")
    assert lease is not None
    assert str(lease.run_id) == run_id

    outcome = execute_run(
        api.session_factory,
        MockModelProvider(),
        job_id=lease.job_id,
        lease_version=lease.lease_version,
    )
    assert outcome == "succeeded"

    run_detail_resp = api.client.get(f"/api/v1/runs/{run_id}", headers=OPERATOR)
    assert run_detail_resp.status_code == 200, run_detail_resp.text
    run_detail = run_detail_resp.json()
    assert run_detail["status"] == "succeeded"
    assert run_detail["current_step"] == "review"
    assert run_detail["draft_id"]
    steps = run_detail["steps"]
    assert [s["name"] for s in steps] == ["research", "content", "review"]
    assert all(s["status"] == "succeeded" for s in steps)
    assert all(s["prompt_version"] == PROMPT_VERSION == "p0-mock" for s in steps)
    assert all(s["model"] == MODEL_NAME for s in steps)
    assert [s["cost_fen"] for s in steps] == [
        ROLE_COST_FEN["research"],
        ROLE_COST_FEN["content"],
        ROLE_COST_FEN["review"],
    ] == [20, 60, 20]
    assert run_detail["cost_fen"] == 100
    draft_id = run_detail["draft_id"]

    # 4. 待审队列可见 -> 草稿详情含 4 页 slides -> reviewer 批准修订 1
    drafts_resp = api.client.get("/api/v1/drafts", headers=REVIEWER)
    assert drafts_resp.status_code == 200, drafts_resp.text
    draft_items = drafts_resp.json()["items"]
    matched_drafts = [item for item in draft_items if item["draft_id"] == draft_id]
    assert len(matched_drafts) == 1
    assert matched_drafts[0]["status"] == "draft"
    assert matched_drafts[0]["revision"] == 1
    assert matched_drafts[0]["approved_revision"] is None

    draft_detail_resp = api.client.get(f"/api/v1/drafts/{draft_id}", headers=REVIEWER)
    assert draft_detail_resp.status_code == 200, draft_detail_resp.text
    draft_detail = draft_detail_resp.json()
    slides = draft_detail["content"]["slides"]
    assert len(slides) == 4
    assert [s["index"] for s in slides] == [1, 2, 3, 4]

    approve_resp = api.client.post(
        f"/api/v1/drafts/{draft_id}/review",
        headers={**REVIEWER, "Idempotency-Key": "t01-draft-approve"},
        json={"revision": 1, "decision": "approve", "reason": "T01 正常链路审核通过"},
    )
    assert approve_resp.status_code == 200, approve_resp.text
    approve_body = approve_resp.json()
    assert approve_body["status"] == "approved"
    assert approve_body["approved_revision"] == 1

    # 5. 导出发布包 -> 校验 ZIP 8 文件、4 张 1080x1440 PNG、manifest 摘要与脱敏 -> 回填 confirmed
    prepare_resp = api.client.post(
        "/api/v1/publications/prepare",
        headers={**OPERATOR, "Idempotency-Key": "t01-pub-prepare"},
        json={
            "draft_id": draft_id,
            "product_version_id": version_id,
            "channel": "xiaohongshu",
            "account_alias": "t01-main-account",
        },
    )
    assert prepare_resp.status_code == 201, prepare_resp.text
    prepare_body = prepare_resp.json()
    publication_id = prepare_body["publication_id"]
    package_key = prepare_body["package_key"]
    package_sha256 = prepare_body["package_sha256"]
    assert prepare_body["status"] == "prepared"
    assert prepare_body["reused"] is False

    zip_bytes = api.app.state.storage.read_bytes(package_key)
    assert hashlib.sha256(zip_bytes).hexdigest() == package_sha256
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
        names = archive.namelist()
        assert len(names) == 8
        assert set(names) == EXPECTED_PACKAGE_FILES
        manifest_raw = archive.read("manifest.json").decode("utf-8")
        zip_manifest = json.loads(manifest_raw)
        assert zip_manifest == prepare_body["manifest"]
        assert set(zip_manifest["files"].keys()) == EXPECTED_CONTENT_FILES
        for filename, expected_hash in zip_manifest["files"].items():
            assert hashlib.sha256(archive.read(filename)).hexdigest() == expected_hash
        for forbidden_token in (
            "evidence_key",
            "contract-t01-sample-a",
            "reviewer",
            "审核老周",
            "@demo.local",
            "operator@demo.local",
            "reviewer@demo.local",
        ):
            assert forbidden_token not in manifest_raw

        png_hashes = set()
        for idx in range(1, 5):
            png_bytes = archive.read(f"{idx:02d}.png")
            _verify_png_1080x1440(png_bytes)
            png_hashes.add(hashlib.sha256(png_bytes).hexdigest())
        assert len(png_hashes) == 4

    artifact_url = "https://example.invalid/xhs/t01-sample-a"
    receipt = "rcpt-t01-sample-a-001"
    confirm_resp = api.client.post(
        f"/api/v1/publications/{publication_id}/confirm",
        headers={**OPERATOR, "Idempotency-Key": "t01-pub-confirm"},
        json={"artifact_url": artifact_url, "receipt": receipt},
    )
    assert confirm_resp.status_code == 200, confirm_resp.text
    confirm_body = confirm_resp.json()
    assert confirm_body["status"] == "confirmed"
    assert confirm_body["artifact_url"] == artifact_url
    assert confirm_body["receipt"] == receipt
    assert confirm_body["confirmed_at"] is not None

    # 6. 导入 24h 真实指标 + source=test 指标 -> 汇总排除测试行
    work_id = "work-t01-sample-a"
    real_metric = api.client.post(
        "/api/v1/metrics",
        headers={**OPERATOR, "Idempotency-Key": "t01-metric-real"},
        json={
            "work_id": work_id,
            "window": "24h",
            "visitors": 120,
            "orders": 6,
            "source": "channel",
        },
    )
    assert real_metric.status_code == 201, real_metric.text

    test_metric = api.client.post(
        "/api/v1/metrics",
        headers={**OPERATOR, "Idempotency-Key": "t01-metric-test"},
        json={
            "work_id": work_id,
            "window": "24h",
            "visitors": 999,
            "orders": 88,
            "source": "test",
        },
    )
    assert test_metric.status_code == 201, test_metric.text

    summary_resp = api.client.get(
        "/api/v1/metrics/summary",
        headers=OPERATOR,
        params={"work_id": work_id},
    )
    assert summary_resp.status_code == 200, summary_resp.text
    summary_window = summary_resp.json()["by_window"]["24h"]
    assert summary_window["visitors"] == 120
    assert summary_window["orders"] == 6
    assert summary_window["only_test_data"] is False
    assert summary_window["real_sources"] == ["channel"]
    assert summary_window["test_rows_excluded"] == 1

    # 7. 创建测试订单（pending, 1990 分） -> 模拟付款（paid） -> 唯一 1 份 active 权益 + 1 条 succeeded 交付
    order_resp = api.client.post(
        "/api/v1/test/orders",
        headers={**OPERATOR, "Idempotency-Key": "t01-order-create"},
        json={
            "product_version_id": version_id,
            "buyer_id": BUYER_ID,
            "external_order_id": "ext-t01-sample-a",
        },
    )
    assert order_resp.status_code == 201, order_resp.text
    order_body = order_resp.json()
    assert order_body["status"] == "pending"
    assert order_body["amount_fen"] == 1990
    assert order_body["currency"] == "CNY"
    order_id = order_body["order_id"]

    pay_resp = api.client.post(
        "/api/v1/test/payments",
        headers={**OPERATOR, "Idempotency-Key": "t01-payment-paid"},
        json={
            "event_id": "evt-t01-paid-001",
            "order_id": order_id,
            "amount_fen": 1990,
            "currency": "CNY",
            "type": "paid",
        },
    )
    assert pay_resp.status_code == 200, pay_resp.text
    pay_body = pay_resp.json()
    assert pay_body["status"] == "paid"
    assert pay_body["delivery_status"] == "delivered"
    entitlement_id = pay_body["entitlement_id"]
    delivery_id = pay_body["delivery_id"]
    assert entitlement_id
    assert delivery_id

    with api.session_factory() as session:
        order_uuid = uuid.UUID(order_id)
        entitlements = session.scalars(
            select(Entitlement).where(Entitlement.order_id == order_uuid)
        ).all()
        assert len(entitlements) == 1
        assert entitlements[0].status == "active"
        assert str(entitlements[0].id) == entitlement_id
        deliveries = session.scalars(
            select(Delivery).where(Delivery.order_id == order_uuid)
        ).all()
        assert len(deliveries) == 1
        assert deliveries[0].status == "succeeded"
        assert str(deliveries[0].id) == delivery_id
        assert deliveries[0].sha256 == delivery_sha256
        assert session.scalar(select(func.count()).select_from(Order)) == 1

    # 8. 合法买家下载 -> 200，字节与 sha256 与下单版本 v1 完全一致
    download_resp = api.client.get(
        f"/api/v1/entitlements/{entitlement_id}/download",
        headers=OPERATOR,
        params={"buyer_id": BUYER_ID},
    )
    assert download_resp.status_code == 200, download_resp.text
    assert download_resp.content == delivery_bytes
    assert hashlib.sha256(download_resp.content).hexdigest() == delivery_sha256

    # 9. 财务退款 -> 200 refunded -> 再次下载 403 且不含文件字节
    refund_resp = api.client.post(
        f"/api/v1/orders/{order_id}/refund",
        headers={**FINANCE, "Idempotency-Key": "t01-order-refund"},
        json={"reason": "T01 全流程退款验收"},
    )
    assert refund_resp.status_code == 200, refund_resp.text
    refund_body = refund_resp.json()
    assert refund_body["status"] == "refunded"
    assert refund_body["revoked_entitlement_ids"] == [entitlement_id]

    denied_resp = api.client.get(
        f"/api/v1/entitlements/{entitlement_id}/download",
        headers=OPERATOR,
        params={"buyer_id": BUYER_ID},
    )
    assert denied_resp.status_code == 403
    assert delivery_bytes not in denied_resp.content
    assert DELIVERY_MARKER not in denied_resp.content
    assert b"%PDF-1.4" not in denied_resp.content
    assert BUYER_ID not in denied_resp.text

    # 10. admin 核查审计日志：关键动作齐全、均带 trace_id、不含完整 buyer 明文
    audit_resp = api.client.get(
        "/api/v1/audit-logs",
        headers=ADMIN,
        params={"limit": 200},
    )
    assert audit_resp.status_code == 200, audit_resp.text
    audit_body = audit_resp.json()
    audit_items = audit_body["items"]
    recorded_actions = {item["action"] for item in audit_items}
    missing_actions = REQUIRED_AUDIT_ACTIONS - recorded_actions
    assert not missing_actions, f"缺少关键审计动作：{sorted(missing_actions)}"
    assert all(isinstance(item.get("trace_id"), str) and item["trace_id"] for item in audit_items)
    serialized_audit = json.dumps(audit_body, ensure_ascii=False)
    assert BUYER_ID not in serialized_audit

    return {
        "asset_id": asset_id,
        "product_id": product_id,
        "version_id": version_id,
        "delivery_bytes": delivery_bytes,
        "delivery_sha256": delivery_sha256,
        "run_id": run_id,
        "draft_id": draft_id,
        "publication_id": publication_id,
        "package_key": package_key,
        "package_sha256": package_sha256,
        "artifact_url": artifact_url,
        "receipt": receipt,
        "work_id": work_id,
        "order_id": order_id,
        "entitlement_id": entitlement_id,
    }


def test_t01_full_lifecycle_sample_a(api) -> None:
    _run_t01_full_lifecycle(api)


def test_t01_restart_persistence_simulation(api) -> None:
    ctx = _run_t01_full_lifecycle(api)

    # 模拟旧服务进程停止并重建全新 FastAPI 实例，连接同一数据库与私有存储目录
    api.app.state.engine.dispose()
    restarted_app = create_app(api.settings)
    try:
        client = TestClient(restarted_app, raise_server_exceptions=False)

        versions_resp = client.get(
            f"/api/v1/products/{ctx['product_id']}/versions",
            headers=OPERATOR,
        )
        assert versions_resp.status_code == 200, versions_resp.text
        versions = versions_resp.json()["items"]
        assert len(versions) == 1
        assert versions[0]["product_version_id"] == ctx["version_id"]
        assert versions[0]["status"] == "locked"
        assert versions[0]["delivery_sha256"] == ctx["delivery_sha256"]

        preview_resp = client.get(
            f"/api/v1/products/{ctx['product_id']}/versions/{ctx['version_id']}/preview",
            headers=OPERATOR,
        )
        assert preview_resp.status_code == 200, preview_resp.text
        assert len(preview_resp.json()["sources"][0]["pages"]) == 3

        pub_resp = client.get(
            f"/api/v1/publications/{ctx['publication_id']}",
            headers=OPERATOR,
        )
        assert pub_resp.status_code == 200, pub_resp.text
        pub_body = pub_resp.json()
        assert pub_body["status"] == "confirmed"
        assert pub_body["artifact_url"] == ctx["artifact_url"]
        assert pub_body["receipt"] == ctx["receipt"]
        assert pub_body["package_sha256"] == ctx["package_sha256"]

        zip_bytes = restarted_app.state.storage.read_bytes(ctx["package_key"])
        assert hashlib.sha256(zip_bytes).hexdigest() == ctx["package_sha256"]
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
            assert set(archive.namelist()) == EXPECTED_PACKAGE_FILES

        order_resp = client.get(f"/api/v1/orders/{ctx['order_id']}", headers=SUPPORT)
        assert order_resp.status_code == 200, order_resp.text
        order_body = order_resp.json()
        assert order_body["status"] == "refunded"
        assert order_body["buyer_id"] == "buye***"
        assert BUYER_ID not in order_resp.text
        assert [e["status"] for e in order_body["entitlements"]] == ["revoked"]
        assert [d["status"] for d in order_body["deliveries"]] == ["succeeded"]

        denied_after_restart = client.get(
            f"/api/v1/entitlements/{ctx['entitlement_id']}/download",
            headers=OPERATOR,
            params={"buyer_id": BUYER_ID},
        )
        assert denied_after_restart.status_code == 403
        assert DELIVERY_MARKER not in denied_after_restart.content

        audit_resp = client.get(
            "/api/v1/audit-logs",
            headers=ADMIN,
            params={"limit": 200},
        )
        assert audit_resp.status_code == 200, audit_resp.text
        audit_body = audit_resp.json()
        recorded_actions = {item["action"] for item in audit_body["items"]}
        assert REQUIRED_AUDIT_ACTIONS.issubset(recorded_actions)
        assert BUYER_ID not in json.dumps(audit_body, ensure_ascii=False)
    finally:
        restarted_app.state.engine.dispose()
