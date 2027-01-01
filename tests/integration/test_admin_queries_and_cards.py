"""后台查询/下载接口与 Pillow 中文图卡渲染集成测试。"""

from __future__ import annotations

import io
import struct
import uuid
import zipfile

import pytest
from PIL import Image

from siyu_adapters.cards import CARD_HEIGHT, CARD_WIDTH, PNG_SIGNATURE, RENDERER, render_card
from siyu_adapters.model import MockModelProvider
from siyu_application.pipeline import claim_job, execute_run
from siyu_application.settings import DEMO_TOKENS
from siyu_persistence.models import User, Workspace
from siyu_persistence.repositories import hash_token

from ..conftest import auth
from ..pdf_samples import sample_a_pdf

OPERATOR = auth(DEMO_TOKENS["operator"])
REVIEWER = auth(DEMO_TOKENS["reviewer"])
SUPPORT = auth(DEMO_TOKENS["support"])
FINANCE = auth(DEMO_TOKENS["finance"])
ADMIN = auth(DEMO_TOKENS["admin"])


def _png_size(data: bytes) -> tuple[int, int]:
    assert data.startswith(PNG_SIGNATURE)
    w, h = struct.unpack(">II", data[16:24])
    return w, h


def _seed_other_workspace_operator(api) -> dict[str, str]:
    token = f"other-op-{uuid.uuid4().hex}"
    with api.session_factory() as session:
        ws = Workspace(id=uuid.uuid4(), name="另一空间")
        session.add(ws)
        session.flush()
        session.add(
            User(
                id=uuid.uuid4(),
                workspace_id=ws.id,
                email=f"op-{uuid.uuid4().hex[:6]}@other.local",
                display_name="他空间运营",
                role="operator",
                status="active",
                token_hash=hash_token(token),
                version=1,
            )
        )
        session.commit()
    return auth(token)


def _prepare_full_chain(api) -> dict[str, str]:
    asset = api.client.post(
        "/api/v1/assets",
        headers={**OPERATOR, "Idempotency-Key": "adm-asset-1"},
        files={"file": ("sample_a.pdf", sample_a_pdf(), "application/pdf")},
        data={
            "rights": "display_and_sales",
            "evidence": "contract-admin-2026",
            "expires_at": "2099-01-01T00:00:00Z",
        },
    )
    assert asset.status_code in (200, 201), asset.text

    product = api.client.post(
        "/api/v1/products",
        headers={**OPERATOR, "Idempotency-Key": "adm-prod-1"},
        json={"title": "三日复习计划（中文图卡版）"},
    )
    assert product.status_code == 201, product.text
    product_id = product.json()["product_id"]

    version = api.client.post(
        f"/api/v1/products/{product_id}/versions",
        headers={**OPERATOR, "Idempotency-Key": "adm-ver-1"},
        data={"asset_ids": [asset.json()["asset_id"]], "price_fen": 1990, "currency": "CNY"},
        files={"delivery_file": ("delivery.pdf", sample_a_pdf(), "application/pdf")},
    )
    assert version.status_code == 201, version.text
    version_id = version.json()["product_version_id"]

    lock = api.client.post(
        f"/api/v1/products/{product_id}/versions/{version_id}/lock",
        headers={**OPERATOR, "Idempotency-Key": "adm-lock-1"},
    )
    assert lock.status_code == 200, lock.text

    run = api.client.post(
        "/api/v1/runs",
        headers={**OPERATOR, "Idempotency-Key": "adm-run-1"},
        json={
            "product_version_id": version_id,
            "audience": "在职备考",
            "channel": "xiaohongshu",
            "mode": "dry_run",
        },
    )
    assert run.status_code == 202, run.text
    run_id = run.json()["run_id"]

    with api.session_factory() as session:
        lease = claim_job(session, "worker-admin-test")
    assert lease is not None
    assert (
        execute_run(
            api.session_factory,
            MockModelProvider(),
            job_id=lease.job_id,
            lease_version=lease.lease_version,
        )
        == "succeeded"
    )

    draft = api.client.get(f"/api/v1/runs/{run_id}/draft", headers=OPERATOR)
    assert draft.status_code == 200, draft.text
    draft_id = draft.json()["draft_id"]

    approve = api.client.post(
        f"/api/v1/drafts/{draft_id}/review",
        headers={**REVIEWER, "Idempotency-Key": "adm-approve-1"},
        json={"revision": 1, "decision": "approve", "reason": "图卡内容完整"},
    )
    assert approve.status_code == 200, approve.text

    pub = api.client.post(
        "/api/v1/publications/prepare",
        headers={**OPERATOR, "Idempotency-Key": "adm-pub-1"},
        json={
            "draft_id": draft_id,
            "product_version_id": version_id,
            "channel": "xiaohongshu",
            "account_alias": "main-account",
        },
    )
    assert pub.status_code == 201, pub.text
    pub_id = pub.json()["publication_id"]

    order = api.client.post(
        "/api/v1/test/orders",
        headers={**OPERATOR, "Idempotency-Key": "adm-ord-1"},
        json={
            "product_version_id": version_id,
            "buyer_id": "buyer-secret-full-9988",
            "external_order_id": "EXT-ADMIN-001",
            "channel": "mock_store",
            "merchant_id": "merchant-demo",
        },
    )
    assert order.status_code == 201, order.text
    order_id = order.json()["order_id"]

    pay = api.client.post(
        "/api/v1/test/payments",
        headers={**OPERATOR, "Idempotency-Key": "adm-pay-1"},
        json={
            "order_id": order_id,
            "event_id": "evt-adm-001",
            "type": "paid",
            "amount_fen": 1990,
            "currency": "CNY",
        },
    )
    assert pay.status_code == 200, pay.text
    return {
        "product_id": product_id,
        "version_id": version_id,
        "run_id": run_id,
        "draft_id": draft_id,
        "publication_id": pub_id,
        "order_id": order_id,
    }


def test_cjk_card_renderer_produces_deterministic_1080x1440_png() -> None:
    assert RENDERER == "pillow-cjk-v2"
    long_text = (
        "每天只需 45 分钟完成三段式闭环复习：前 10 分钟快速复查错题本，"
        "中间 25 分钟集中攻克高频考点与核心模板，最后 10 分钟限时自测并登记薄弱点。"
        "坚持三日即可搭建清晰复习节奏，避免盲目刷题浪费时间。"
    )
    card1 = render_card(1, "在职备考 45 分钟三段式复习法（Day 1）", long_text)
    card1_again = render_card(1, "在职备考 45 分钟三段式复习法（Day 1）", long_text)
    card1_diff = render_card(1, "完全不同的标题", "换一段内容验证像素差异")
    card4 = render_card(4, "行动清单与复盘模板", "1. 核对来源页码\n2. 完成当日练习\n3. 记录薄弱题型")

    assert _png_size(card1) == (CARD_WIDTH, CARD_HEIGHT)
    assert _png_size(card4) == (CARD_WIDTH, CARD_HEIGHT)
    assert card1 == card1_again
    assert card1 != card1_diff
    assert card1 != card4

    # 使用 Pillow 解码并验证颜色丰富度（真实文本抗锯齿渲染会产生多种灰度/色值）
    img = Image.open(io.BytesIO(card1))
    assert img.size == (CARD_WIDTH, CARD_HEIGHT)
    assert img.mode == "RGB"
    colors = img.getcolors(maxcolors=4096)
    assert colors is None or len(colors) > 40
    for bad in (0, 10, -1):
        with pytest.raises(ValueError):
            render_card(bad, "标题", "正文")


def test_list_runs_publications_and_download_package_and_cards(api) -> None:
    ids = _prepare_full_chain(api)
    other_op = _seed_other_workspace_operator(api)

    # 1. GET /api/v1/runs
    runs_resp = api.client.get("/api/v1/runs", headers=OPERATOR)
    assert runs_resp.status_code == 200, runs_resp.text
    items = runs_resp.json()["items"]
    assert len(items) == 1
    assert items[0]["run_id"] == ids["run_id"]
    assert items[0]["status"] == "succeeded"
    assert items[0]["cost_fen"] == 100
    assert items[0]["created_at"]
    assert api.client.get("/api/v1/runs?status=failed", headers=OPERATOR).json()["items"] == []
    assert api.client.get("/api/v1/runs", headers=SUPPORT).status_code == 403
    assert api.client.get("/api/v1/runs", headers=other_op).json()["items"] == []

    # 2. GET /api/v1/publications
    pubs_resp = api.client.get(f"/api/v1/publications?draft_id={ids['draft_id']}", headers=REVIEWER)
    assert pubs_resp.status_code == 200, pubs_resp.text
    pubs = pubs_resp.json()["items"]
    assert len(pubs) == 1
    assert pubs[0]["publication_id"] == ids["publication_id"]
    assert pubs[0]["manifest"]["renderer"] == RENDERER
    assert api.client.get("/api/v1/publications", headers=SUPPORT).status_code == 403
    assert api.client.get("/api/v1/publications", headers=other_op).json()["items"] == []

    # 3. GET /api/v1/publications/{id}/package
    pkg = api.client.get(f"/api/v1/publications/{ids['publication_id']}/package", headers=OPERATOR)
    assert pkg.status_code == 200, pkg.text
    assert "application/zip" in pkg.headers["content-type"]
    with zipfile.ZipFile(io.BytesIO(pkg.content), "r") as zf:
        assert set(zf.namelist()) == {
            "manifest.json",
            "title.txt",
            "body.txt",
            "tags.txt",
            "01.png",
            "02.png",
            "03.png",
            "04.png",
        }
    assert api.client.get(
        f"/api/v1/publications/{ids['publication_id']}/package", headers=other_op
    ).status_code == 404
    assert api.client.get(
        f"/api/v1/publications/{ids['publication_id']}/package", headers=FINANCE
    ).status_code == 403

    # 4. GET /api/v1/publications/{id}/cards/{1..4}
    for idx in (1, 2, 3, 4):
        card_resp = api.client.get(
            f"/api/v1/publications/{ids['publication_id']}/cards/{idx}", headers=REVIEWER
        )
        assert card_resp.status_code == 200, card_resp.text
        assert card_resp.headers["content-type"] == "image/png"
        assert _png_size(card_resp.content) == (CARD_WIDTH, CARD_HEIGHT)

    bad_idx = api.client.get(
        f"/api/v1/publications/{ids['publication_id']}/cards/5", headers=OPERATOR
    )
    assert bad_idx.status_code == 422
    assert api.client.get(
        f"/api/v1/publications/{ids['publication_id']}/cards/1", headers=other_op
    ).status_code == 404


def test_list_orders_masked_and_role_and_workspace_isolated(api) -> None:
    ids = _prepare_full_chain(api)
    other_op = _seed_other_workspace_operator(api)

    for headers in (OPERATOR, SUPPORT, FINANCE, ADMIN):
        resp = api.client.get("/api/v1/orders", headers=headers)
        assert resp.status_code == 200, resp.text
        rows = resp.json()["items"]
        assert len(rows) == 1
        row = rows[0]
        assert row["order_id"] == ids["order_id"]
        assert row["external_order_id"] == "EXT-ADMIN-001"
        assert row["status"] == "paid"
        assert row["delivery_status"] == "delivered"
        assert row["buyer_id"] == "buye***"
        assert row["entitlement_count"] == 1
        assert row["active_entitlement_count"] == 1
        assert "buyer-secret-full-9988" not in resp.text

    # 支持按外部订单号搜索，但不允许用 buyer 明文反查
    by_ext = api.client.get("/api/v1/orders?q=EXT-ADMIN", headers=FINANCE)
    assert len(by_ext.json()["items"]) == 1
    by_buyer = api.client.get("/api/v1/orders?q=9988", headers=FINANCE)
    assert by_buyer.json()["items"] == []

    # 权限与跨空间隔离
    assert api.client.get("/api/v1/orders", headers=REVIEWER).status_code == 403
    assert api.client.get("/api/v1/orders", headers=other_op).json()["items"] == []
