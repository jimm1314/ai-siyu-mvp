"""M04 发布包集成测试：未审拦截、ZIP/PNG/manifest、授权复查、复用、T06 超时待核对。"""

from __future__ import annotations

import hashlib
import io
import struct
import uuid
import zipfile
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from app.main import create_app
from app.routers.publications import router as publications_router
from app.routers.review import router as review_router
from app.seed_demo import seed_demo
from siyu_adapters.cards import CARD_HEIGHT, CARD_WIDTH, PNG_SIGNATURE, render_card
from siyu_adapters.model import MockModelProvider
from siyu_application.pipeline import claim_job, execute_run
from siyu_application.settings import DEMO_TOKENS, load_settings
from siyu_persistence.models import (
    Asset,
    AuditLog,
    Draft,
    Publication,
    User,
    Workspace,
)
from siyu_persistence.repositories import hash_token

from ..conftest import auth
from ..pdf_samples import sample_a_pdf

REPO_ROOT = Path(__file__).resolve().parents[2]
OPERATOR = auth(DEMO_TOKENS["operator"])
REVIEWER = auth(DEMO_TOKENS["reviewer"])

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
    app.include_router(publications_router)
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
        return {
            "draft_id": str(draft.id),
            "version_id": version_id,
            "product_id": product.json()["product_id"],
            "asset_id": asset.json()["asset_id"],
        }


def _approve(api, draft_id: str, *, key: str = "approve-1", revision: int = 1) -> None:
    response = api.client.post(
        f"/api/v1/drafts/{draft_id}/review",
        headers={**REVIEWER, "Idempotency-Key": key},
        json={"revision": revision, "decision": "approve", "reason": "通过"},
    )
    assert response.status_code == 200, response.text


def _approved_draft(api) -> dict:
    draft = _create_draft(api)
    _approve(api, draft["draft_id"])
    return draft


def _prepare(
    api,
    draft: dict,
    *,
    key: str = "prep-1",
    channel: str = "xiaohongshu",
    account_alias: str = "main-account",
):
    return api.client.post(
        "/api/v1/publications/prepare",
        headers={**OPERATOR, "Idempotency-Key": key},
        json={
            "draft_id": draft["draft_id"],
            "product_version_id": draft["version_id"],
            "channel": channel,
            "account_alias": account_alias,
        },
    )


def _confirm(api, publication_id: str, body: dict, *, key: str):
    return api.client.post(
        f"/api/v1/publications/{publication_id}/confirm",
        headers={**OPERATOR, "Idempotency-Key": key},
        json=body,
    )


def _png_size(data: bytes) -> tuple[int, int]:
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
    return width, height


def test_prepare_requires_approved_draft(api4) -> None:
    draft = _create_draft(api4)
    response = _prepare(api4, draft)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "draft_not_approved"
    with api4.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Publication)) == 0

    rejected = api4.client.post(
        f"/api/v1/drafts/{draft['draft_id']}/review",
        headers={**REVIEWER, "Idempotency-Key": "rej-1"},
        json={"revision": 1, "decision": "reject", "reason": "需修改"},
    )
    assert rejected.status_code == 200
    after_reject = _prepare(api4, draft, key="prep-after-reject")
    assert after_reject.status_code == 409
    assert after_reject.json()["error"]["code"] == "draft_not_approved"
    with api4.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Publication)) == 0


def test_prepare_builds_zip_manifest_and_pngs(api4) -> None:
    draft = _approved_draft(api4)
    draft_detail = api4.client.get(
        f"/api/v1/drafts/{draft['draft_id']}", headers=OPERATOR
    ).json()
    content = draft_detail["content"]

    response = _prepare(api4, draft)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "prepared"
    assert body["reused"] is False
    assert len(body["package_sha256"]) == 64
    assert body["package_key"].startswith("publications/")

    manifest = body["manifest"]
    assert manifest["product_version_id"] == draft["version_id"]
    assert manifest["product_id"] == draft["product_id"]
    assert manifest["draft_id"] == draft["draft_id"]
    assert manifest["draft_revision"] == 1
    assert manifest["channel"] == "xiaohongshu"
    assert manifest["account_alias"] == "main-account"
    assert manifest["renderer"] == "template-block-v1"
    assert datetime.fromisoformat(manifest["approved_at"]).tzinfo is not None
    assert set(manifest["files"].keys()) == EXPECTED_CONTENT_FILES

    manifest_text = str(manifest)
    assert "evidence_key" not in manifest_text
    assert "contract-a-2026" not in manifest_text
    assert "operator@demo.local" not in manifest_text

    package_bytes = api4.app.state.storage.read_bytes(body["package_key"])
    assert hashlib.sha256(package_bytes).hexdigest() == body["package_sha256"]
    with zipfile.ZipFile(io.BytesIO(package_bytes)) as archive:
        names = set(archive.namelist())
        assert names == EXPECTED_PACKAGE_FILES
        zip_manifest = archive.read("manifest.json")
        assert b"evidence_key" not in zip_manifest
        assert b"contract-a-2026" not in zip_manifest
        assert archive.read("title.txt").decode("utf-8") == "\n".join(content["titles"])
        assert archive.read("body.txt").decode("utf-8") == content["body"]
        assert archive.read("tags.txt").decode("utf-8") == "\n".join(content["tags"])
        for name, expected_hash in manifest["files"].items():
            data = archive.read(name)
            assert hashlib.sha256(data).hexdigest() == expected_hash
        png_hashes = set()
        for index in range(1, 5):
            png = archive.read(f"{index:02d}.png")
            assert png[:8] == PNG_SIGNATURE
            width, height = _png_size(png)
            assert (width, height) == (CARD_WIDTH, CARD_HEIGHT) == (1080, 1440)
            png_hashes.add(hashlib.sha256(png).hexdigest())
        assert len(png_hashes) == 4  # 四页按 index 渲染为不同卡片

    with api4.session_factory() as session:
        publication = session.scalar(select(Publication))
        assert publication is not None
        assert publication.status == "prepared"
        assert publication.package_sha256 == body["package_sha256"]
        assert publication.manifest == manifest
        logs = session.scalars(
            select(AuditLog).where(AuditLog.action == "publication.prepared")
        ).all()
        assert len(logs) == 1
        assert logs[0].object_id == body["publication_id"]
        assert logs[0].trace_id == body["trace_id"]

    fetched = api4.client.get(f"/api/v1/publications/{body['publication_id']}", headers=OPERATOR)
    assert fetched.status_code == 200
    fetched_body = fetched.json()
    assert fetched_body["status"] == "prepared"
    assert fetched_body["manifest"] == manifest
    assert fetched_body["package_sha256"] == body["package_sha256"]
    assert fetched_body["artifact_url"] is None
    assert fetched_body["receipt"] is None


def test_repeat_prepare_reuses_existing_publication(api4) -> None:
    draft = _approved_draft(api4)
    first = _prepare(api4, draft, key="prep-1")
    assert first.status_code == 201
    second = _prepare(api4, draft, key="prep-2")
    assert second.status_code == 200, second.text
    assert second.json()["publication_id"] == first.json()["publication_id"]
    assert second.json()["package_sha256"] == first.json()["package_sha256"]
    assert second.json()["package_key"] == first.json()["package_key"]
    assert second.json()["manifest"] == first.json()["manifest"]
    assert second.json()["reused"] is True
    with api4.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Publication)) == 1

    # 同键同体重放返回原结果（201），不重复打包
    replay = _prepare(api4, draft, key="prep-1")
    assert replay.status_code == 201
    assert replay.json()["publication_id"] == first.json()["publication_id"]

    # 不同账号别名属于不同唯一键范围
    other = _prepare(api4, draft, key="prep-other", account_alias="second-account")
    assert other.status_code == 201
    assert other.json()["publication_id"] != first.json()["publication_id"]
    with api4.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Publication)) == 2


def test_sales_rights_blocked_on_prepare_after_revocation(api4) -> None:
    draft = _approved_draft(api4)
    storage_root = api4.settings.storage_dir

    with api4.session_factory() as session:
        asset = session.get(Asset, uuid.UUID(draft["asset_id"]))
        asset.expires_at = datetime.now(timezone.utc) - timedelta(days=1)
        session.commit()

    expired = _prepare(api4, draft, key="prep-expired")
    assert expired.status_code == 409
    error = expired.json()["error"]
    assert error["code"] == "sales_rights_blocked"
    assert error["details"]["blocked_assets"] == [
        {"asset_id": draft["asset_id"], "issues": ["rights_expired"]}
    ]
    with api4.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Publication)) == 0
    publication_dir = storage_root / "publications"
    assert not publication_dir.exists() or not list(publication_dir.rglob("*.zip"))

    with api4.session_factory() as session:
        asset = session.get(Asset, uuid.UUID(draft["asset_id"]))
        asset.expires_at = datetime(2099, 1, 1, tzinfo=timezone.utc)
        asset.rights = "display_only"
        session.commit()
    no_sales = _prepare(api4, draft, key="prep-no-sales")
    assert no_sales.status_code == 409
    assert no_sales.json()["error"]["details"]["blocked_assets"][0]["issues"] == [
        "sales_not_granted"
    ]

    with api4.session_factory() as session:
        asset = session.get(Asset, uuid.UUID(draft["asset_id"]))
        asset.rights = "display_and_sales"
        asset.evidence_key = None
        session.commit()
    no_evidence = _prepare(api4, draft, key="prep-no-evidence")
    assert no_evidence.status_code == 409
    assert no_evidence.json()["error"]["details"]["blocked_assets"][0]["issues"] == [
        "evidence_missing"
    ]
    with api4.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Publication)) == 0


def test_t06_timeout_marks_unknown_and_requires_manual_verification(api4) -> None:
    draft = _approved_draft(api4)
    prepared = _prepare(api4, draft)
    assert prepared.status_code == 201
    publication_id = prepared.json()["publication_id"]

    timed_out = _confirm(api4, publication_id, {"outcome": "timeout"}, key="confirm-timeout")
    assert timed_out.status_code == 200, timed_out.text
    body = timed_out.json()
    assert body["status"] == "unknown"
    assert body["submitted_at"] is not None
    assert body["confirmed_at"] is None
    version_after_timeout = body["version"]
    with api4.session_factory() as session:
        publication = session.scalar(select(Publication))
        assert publication.status == "unknown"
        assert publication.submitted_at is not None
        assert publication.confirmed_at is None
        unknown_logs = session.scalars(
            select(AuditLog).where(AuditLog.action == "publication.unknown")
        ).all()
        assert len(unknown_logs) == 1

    # 再次 confirm 带 artifact_url+receipt 但未人工核对：不得自动转 confirmed
    blocked = _confirm(
        api4,
        publication_id,
        {"artifact_url": "https://example.invalid/post/1", "receipt": "rcpt-1"},
        key="confirm-auto",
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "manual_verification_required"
    current = api4.client.get(f"/api/v1/publications/{publication_id}", headers=OPERATOR).json()
    assert current["status"] == "unknown"
    assert current["confirmed_at"] is None
    assert current["version"] == version_after_timeout
    with api4.session_factory() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(AuditLog.action == "publication.confirmed")
            )
            == 0
        )

    # 重复 prepare 不得把 unknown 改回 prepared
    re_prepare = _prepare(api4, draft, key="prep-after-unknown")
    assert re_prepare.status_code == 200
    assert re_prepare.json()["status"] == "unknown"

    # manual_verified=true 但缺 receipt：422，仍为 unknown
    missing_receipt = _confirm(
        api4,
        publication_id,
        {
            "artifact_url": "https://example.invalid/post/1",
            "manual_verified": True,
        },
        key="confirm-manual-missing",
    )
    assert missing_receipt.status_code == 422
    still = api4.client.get(f"/api/v1/publications/{publication_id}", headers=OPERATOR).json()
    assert still["status"] == "unknown"

    # 人工核对显式确认才转 confirmed
    verified = _confirm(
        api4,
        publication_id,
        {
            "artifact_url": "https://example.invalid/post/1",
            "receipt": "rcpt-1",
            "manual_verified": True,
        },
        key="confirm-manual",
    )
    assert verified.status_code == 200, verified.text
    verified_body = verified.json()
    assert verified_body["status"] == "confirmed"
    assert verified_body["artifact_url"] == "https://example.invalid/post/1"
    assert verified_body["receipt"] == "rcpt-1"
    assert verified_body["confirmed_at"] is not None
    assert verified_body["submitted_at"] is not None

    # confirmed 不可再改
    again = _confirm(
        api4,
        publication_id,
        {"artifact_url": "https://example.invalid/post/2", "receipt": "rcpt-2"},
        key="confirm-again",
    )
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "publication_already_confirmed"
    with api4.session_factory() as session:
        confirmed_logs = session.scalars(
            select(AuditLog).where(AuditLog.action == "publication.confirmed")
        ).all()
        assert len(confirmed_logs) == 1


def test_confirm_pending_verification_then_confirmed(api4) -> None:
    draft = _approved_draft(api4)
    prepared = _prepare(api4, draft)
    publication_id = prepared.json()["publication_id"]

    submitted = _confirm(api4, publication_id, {"outcome": "submitted"}, key="c-1")
    assert submitted.status_code == 200
    assert submitted.json()["status"] == "pending_verification"
    assert submitted.json()["confirmed_at"] is None

    partial = _confirm(
        api4, publication_id, {"artifact_url": "https://example.invalid/p/1"}, key="c-2"
    )
    assert partial.status_code == 200
    assert partial.json()["status"] == "pending_verification"
    assert partial.json()["artifact_url"] == "https://example.invalid/p/1"
    assert partial.json()["receipt"] is None

    confirmed = _confirm(
        api4,
        publication_id,
        {"artifact_url": "https://example.invalid/p/1", "receipt": "rcpt-001"},
        key="c-3",
    )
    assert confirmed.status_code == 200, confirmed.text
    body = confirmed.json()
    assert body["status"] == "confirmed"
    assert body["receipt"] == "rcpt-001"
    assert body["confirmed_at"] is not None
    assert body["submitted_at"] is not None

    again = _confirm(
        api4, publication_id, {"receipt": "rcpt-002"}, key="c-4"
    )
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "publication_already_confirmed"

    with api4.session_factory() as session:
        actions = [
            log.action
            for log in session.scalars(
                select(AuditLog).where(AuditLog.object_type == "publication")
            ).all()
        ]
        assert "publication.prepared" in actions
        assert "publication.pending_verification" in actions
        assert "publication.confirmed" in actions


def test_confirm_permissions_idempotency_and_version(api4) -> None:
    draft = _approved_draft(api4)
    publication_id = _prepare(api4, draft).json()["publication_id"]

    reviewer_denied = api4.client.post(
        f"/api/v1/publications/{publication_id}/confirm",
        headers={**REVIEWER, "Idempotency-Key": "c-rev"},
        json={"outcome": "submitted"},
    )
    assert reviewer_denied.status_code == 403

    missing_key = api4.client.post(
        f"/api/v1/publications/{publication_id}/confirm",
        headers=OPERATOR,
        json={"outcome": "submitted"},
    )
    assert missing_key.status_code == 422
    assert missing_key.json()["error"]["code"] == "idempotency_key_required"

    stale_version = _confirm(
        api4, publication_id, {"outcome": "submitted", "version": 99}, key="c-ver-stale"
    )
    assert stale_version.status_code == 409
    assert stale_version.json()["error"]["code"] == "version_conflict"

    ok = _confirm(
        api4, publication_id, {"outcome": "submitted", "version": 1}, key="c-ver-ok"
    )
    assert ok.status_code == 200
    assert ok.json()["version"] == 2


def test_publication_is_workspace_scoped(api4) -> None:
    draft = _approved_draft(api4)
    prepared = _prepare(api4, draft)
    publication_id = prepared.json()["publication_id"]

    token = "other-workspace-operator-token"
    with api4.session_factory() as session:
        workspace = Workspace(id=uuid.uuid4(), name="其他工作空间")
        session.add(workspace)
        session.flush()
        session.add(
            User(
                id=uuid.uuid4(),
                workspace_id=workspace.id,
                email="operator@other.local",
                display_name="其他运营",
                role="operator",
                status="active",
                token_hash=hash_token(token),
                version=1,
            )
        )
        session.commit()
    other = auth(token)

    assert (
        api4.client.get(f"/api/v1/publications/{publication_id}", headers=other).status_code
        == 404
    )
    other_confirm = api4.client.post(
        f"/api/v1/publications/{publication_id}/confirm",
        headers={**other, "Idempotency-Key": "other-confirm"},
        json={"outcome": "submitted"},
    )
    assert other_confirm.status_code == 404
    other_prepare_cross = api4.client.post(
        "/api/v1/publications/prepare",
        headers={**other, "Idempotency-Key": "cross-prepare"},
        json={
            "draft_id": draft["draft_id"],
            "product_version_id": draft["version_id"],
            "channel": "xiaohongshu",
            "account_alias": "cross",
        },
    )
    assert other_prepare_cross.status_code == 404


def test_render_card_png_contract() -> None:
    seen = set()
    for index in range(1, 5):
        data = render_card(index, "问题", f"第 {index} 页正文")
        assert data[:8] == PNG_SIGNATURE
        assert _png_size(data) == (CARD_WIDTH, CARD_HEIGHT) == (1080, 1440)
        seen.add(hashlib.sha256(data).hexdigest())
    assert len(seen) == 4
    assert render_card(1, "问题", "正文") == render_card(1, "问题", "正文")
    assert render_card(1, "问题", "正文") != render_card(1, "问题", "不同正文")
    for bad in (0, 10, -1):
        with pytest.raises(ValueError):
            render_card(bad, "x", "y")
