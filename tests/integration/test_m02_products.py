"""M02 商品版本与授权拦截集成测试（T02：样本 B / C 拦截，A 放行）。"""

from __future__ import annotations

from sqlalchemy import func, select

from siyu_application.settings import DEMO_TOKENS
from siyu_persistence.models import ProductVersion

from ..conftest import auth
from ..pdf_samples import sample_a_pdf

OPERATOR = auth(DEMO_TOKENS["operator"])


def _upload(api, pdf: bytes, *, key: str, rights: str, evidence: str | None, expires_at: str | None) -> dict:
    form = {"rights": rights}
    if evidence is not None:
        form["evidence"] = evidence
    if expires_at is not None:
        form["expires_at"] = expires_at
    response = api.client.post(
        "/api/v1/assets",
        headers={**OPERATOR, "Idempotency-Key": key},
        files={"file": ("sample.pdf", pdf, "application/pdf")},
        data=form,
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


def _create_product(api, *, key: str, title: str = "原创三日复习计划") -> str:
    response = api.client.post(
        "/api/v1/products",
        headers={**OPERATOR, "Idempotency-Key": key},
        json={"title": title},
    )
    assert response.status_code == 201, response.text
    return response.json()["product_id"]


def _create_version(api, product_id: str, *, key: str, asset_ids: list[str], extra_form: dict | None = None):
    form: dict = {"asset_ids": asset_ids, "price_fen": 1990, "currency": "CNY"}
    if extra_form:
        form.update(extra_form)
    return api.client.post(
        f"/api/v1/products/{product_id}/versions",
        headers={**OPERATOR, "Idempotency-Key": key},
        data=form,
        files={"delivery_file": ("delivery.pdf", sample_a_pdf(), "application/pdf")},
    )


def _version_count(api) -> int:
    with api.session_factory() as session:
        return session.scalar(select(func.count()).select_from(ProductVersion))


def test_sample_a_creates_sale_version_with_delivery_file(api) -> None:
    asset = _upload(
        api, sample_a_pdf(), key="a-up", rights="display_and_sales", evidence="contract-a-2026", expires_at="2099-01-01T00:00:00Z"
    )
    product_id = _create_product(api, key="prod-1")
    response = _create_version(api, product_id, key="ver-1", asset_ids=[asset["asset_id"]])
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["revision"] == 1
    assert body["status"] == "draft"
    assert body["price_fen"] == 1990
    assert body["currency"] == "CNY"
    assert body["delivery_object_key"].startswith("deliveries/")
    assert body["delivery_sha256"] == asset["sha256"]
    assert len(body["file_hash"]) == 64


def test_t02_sample_b_reference_only_blocks_sales_version(api) -> None:
    asset = _upload(
        api, sample_a_pdf(), key="b-up", rights="reference_only", evidence="contract-b-2026", expires_at="2099-01-01T00:00:00Z"
    )
    product_id = _create_product(api, key="prod-b")
    response = _create_version(api, product_id, key="ver-b", asset_ids=[asset["asset_id"]])
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "sales_rights_blocked"
    assert error["details"]["blocked_assets"] == [
        {"asset_id": asset["asset_id"], "issues": ["sales_not_granted"]}
    ]
    assert _version_count(api) == 0


def test_t02_sample_c_expired_rights_blocks_sales_version(api) -> None:
    asset = _upload(
        api, sample_a_pdf(), key="c-up", rights="display_and_sales", evidence="contract-c-2025", expires_at="2020-01-01T00:00:00Z"
    )
    product_id = _create_product(api, key="prod-c")
    response = _create_version(api, product_id, key="ver-c", asset_ids=[asset["asset_id"]])
    assert response.status_code == 409
    assert response.json()["error"]["details"]["blocked_assets"][0]["issues"] == ["rights_expired"]
    assert _version_count(api) == 0


def test_missing_evidence_blocks_sales_version(api) -> None:
    asset = _upload(
        api, sample_a_pdf(), key="e-up", rights="display_and_sales", evidence=None, expires_at="2099-01-01T00:00:00Z"
    )
    product_id = _create_product(api, key="prod-e")
    response = _create_version(api, product_id, key="ver-e", asset_ids=[asset["asset_id"]])
    assert response.status_code == 409
    assert response.json()["error"]["details"]["blocked_assets"][0]["issues"] == ["evidence_missing"]
    assert _version_count(api) == 0


def test_uploader_declaration_cannot_grant_sales_rights(api) -> None:
    asset = _upload(
        api, sample_a_pdf(), key="decl-up", rights="reference_only", evidence="contract-b-2026", expires_at="2099-01-01T00:00:00Z"
    )
    product_id = _create_product(api, key="prod-decl")
    response = _create_version(
        api,
        product_id,
        key="ver-decl",
        asset_ids=[asset["asset_id"]],
        extra_form={"sales_authorized": "true", "rights": "display_and_sales"},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "sales_rights_blocked"
    assert _version_count(api) == 0


def test_second_version_increments_revision_and_lock_is_idempotent(api) -> None:
    asset = _upload(
        api, sample_a_pdf(), key="rev-up", rights="display_and_sales", evidence="contract-a-2026", expires_at="2099-01-01T00:00:00Z"
    )
    product_id = _create_product(api, key="prod-rev")
    first = _create_version(api, product_id, key="ver-rev-1", asset_ids=[asset["asset_id"]])
    second = _create_version(api, product_id, key="ver-rev-2", asset_ids=[asset["asset_id"]])
    assert first.json()["revision"] == 1
    assert second.json()["revision"] == 2

    version_id = first.json()["product_version_id"]
    lock_url = f"/api/v1/products/{product_id}/versions/{version_id}/lock"
    locked = api.client.post(
        lock_url, headers={**OPERATOR, "Idempotency-Key": "lock-1"}, params={"revision": 1}
    )
    assert locked.status_code == 200
    assert locked.json()["status"] == "locked"
    assert locked.json()["already_locked"] is False

    again = api.client.post(
        lock_url, headers={**OPERATOR, "Idempotency-Key": "lock-2"}, params={"revision": 1}
    )
    assert again.status_code == 200
    assert again.json()["already_locked"] is True


def test_lock_with_wrong_revision_returns_409(api) -> None:
    asset = _upload(
        api, sample_a_pdf(), key="lr-up", rights="display_and_sales", evidence="contract-a-2026", expires_at="2099-01-01T00:00:00Z"
    )
    product_id = _create_product(api, key="prod-lr")
    version_id = _create_version(api, product_id, key="ver-lr", asset_ids=[asset["asset_id"]]).json()["product_version_id"]
    response = api.client.post(
        f"/api/v1/products/{product_id}/versions/{version_id}/lock",
        headers={**OPERATOR, "Idempotency-Key": "lock-lr"},
        params={"revision": 99},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "version_conflict"


def test_version_preview_returns_source_pages(api) -> None:
    asset = _upload(
        api, sample_a_pdf(), key="pv-up", rights="display_and_sales", evidence="contract-a-2026", expires_at="2099-01-01T00:00:00Z"
    )
    product_id = _create_product(api, key="prod-pv")
    version_id = _create_version(api, product_id, key="ver-pv", asset_ids=[asset["asset_id"]]).json()["product_version_id"]
    response = api.client.get(
        f"/api/v1/products/{product_id}/versions/{version_id}/preview", headers=OPERATOR
    )
    assert response.status_code == 200
    body = response.json()
    assert body["product"]["title"] == "原创三日复习计划"
    assert body["version"]["revision"] == 1
    assert len(body["sources"]) == 1
    pages = body["sources"][0]["pages"]
    assert [p["page_no"] for p in pages] == [1, 2, 3]
    assert "10 分钟复查" in pages[0]["text"]
    assert body["missing_pages"] == []
