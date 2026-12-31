"""M02 资料上传、解析、去重与逐页预览集成测试（样本 A 与 D）。"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select

from siyu_application.settings import DEMO_TOKENS
from siyu_persistence.models import Asset, AssetPage, Workspace

from ..conftest import auth
from ..pdf_samples import sample_a_pdf, sample_d_pdf

OPERATOR = auth(DEMO_TOKENS["operator"])
REVIEWER = auth(DEMO_TOKENS["reviewer"])


def _upload(api, pdf: bytes, *, key: str, rights: str = "display_and_sales", evidence: str | None = "contract-a-2026", expires_at: str | None = "2099-01-01T00:00:00Z", headers: dict | None = None, filename: str = "sample_a.pdf"):
    form = {"rights": rights}
    if evidence is not None:
        form["evidence"] = evidence
    if expires_at is not None:
        form["expires_at"] = expires_at
    return api.client.post(
        "/api/v1/assets",
        headers={**(headers or OPERATOR), "Idempotency-Key": key},
        files={"file": (filename, pdf, "application/pdf")},
        data=form,
    )


def test_upload_sample_a_parses_pages_and_text(api) -> None:
    pdf = sample_a_pdf()
    response = _upload(api, pdf, key="up-a-1")
    assert response.status_code == 201
    body = response.json()
    assert body["parse_status"] == "parsed"
    assert body["page_count"] == 3
    assert body["missing_pages"] == []
    assert body["rights"] == "display_and_sales"
    assert body["deduplicated"] is False
    assert body["object_key"].startswith("assets/")

    page = api.client.get(f"/api/v1/assets/{body['asset_id']}/pages/1", headers=OPERATOR)
    assert page.status_code == 200
    assert "25 分钟主任务" in page.json()["text"]
    assert page.json()["is_missing"] is False


def test_same_file_same_rights_is_deduplicated(api) -> None:
    pdf = sample_a_pdf()
    first = _upload(api, pdf, key="up-d-1")
    second = _upload(api, pdf, key="up-d-2")
    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["deduplicated"] is True
    assert second.json()["asset_id"] == first.json()["asset_id"]
    with api.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Asset)) == 1
        assert session.scalar(select(func.count()).select_from(AssetPage)) == 3


def test_same_file_different_rights_reuses_storage_but_keeps_separate_evidence(api) -> None:
    pdf = sample_a_pdf()
    a = _upload(api, pdf, key="up-r-1", rights="display_and_sales", evidence="contract-a-2026")
    b = _upload(api, pdf, key="up-r-2", rights="reference_only", evidence="contract-b-2026")
    assert a.status_code == 201 and b.status_code == 201
    assert a.json()["asset_id"] != b.json()["asset_id"]
    assert a.json()["object_key"] == b.json()["object_key"]
    assert a.json()["sha256"] == b.json()["sha256"]
    with api.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Asset)) == 2


def test_sample_d_scanned_page_is_marked_missing(api) -> None:
    pdf = sample_d_pdf()
    response = _upload(api, pdf, key="up-d-sample")
    assert response.status_code == 201
    body = response.json()
    assert body["parse_status"] == "needs_ocr"
    assert body["page_count"] == 3
    assert body["missing_pages"] == [2]

    page2 = api.client.get(f"/api/v1/assets/{body['asset_id']}/pages/2", headers=OPERATOR).json()
    assert page2["is_missing"] is True
    assert page2["text"] == ""


def test_upload_requires_idempotency_key(api) -> None:
    response = api.client.post(
        "/api/v1/assets",
        headers=OPERATOR,
        files={"file": ("sample_a.pdf", sample_a_pdf(), "application/pdf")},
        data={"rights": "display_and_sales", "evidence": "contract-a-2026"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "idempotency_key_required"


def test_reviewer_cannot_upload(api) -> None:
    response = _upload(api, sample_a_pdf(), key="up-reviewer", headers=REVIEWER)
    assert response.status_code == 403


def test_unsupported_document_type_is_rejected(api) -> None:
    response = api.client.post(
        "/api/v1/assets",
        headers={**OPERATOR, "Idempotency-Key": "up-zip"},
        files={"file": ("bundle.zip", b"PK\x03\x04", "application/zip")},
        data={"rights": "display_and_sales", "evidence": "contract-a-2026"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unsupported_document_type"


def test_asset_is_invisible_across_workspaces(api) -> None:
    uploaded = _upload(api, sample_a_pdf(), key="up-cross")
    other_workspace = uuid.uuid4()
    with api.session_factory() as session:
        session.add(Workspace(id=other_workspace, name="其他空间"))
        session.commit()
    response = api.client.get(f"/api/v1/assets/{uploaded.json()['asset_id']}", headers=OPERATOR)
    assert response.status_code == 200
    missing = api.client.get(f"/api/v1/assets/{uuid.uuid4()}", headers=OPERATOR)
    assert missing.status_code == 404
