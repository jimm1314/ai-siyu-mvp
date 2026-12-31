"""资料用例：上传、去重、解析、来源页证据与预览。

同一文件可复用存储（object_key 由 sha256 派生），授权证据分开管理；禁止自动提升授权。
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from siyu_adapters.parser import (
    ALLOWED_SUFFIXES,
    DocumentParseError,
    UnsupportedDocument,
    parse_document,
)
from siyu_domain.errors import AppError, ErrorCode, not_found
from siyu_domain.roles import Permission
from siyu_domain.rights import Rights
from siyu_persistence.models import Asset, AssetPage
from siyu_persistence.repositories import AuditRepository

from .identity import Principal

MAX_ASSET_BYTES = 20 * 1024 * 1024
PREVIEW_CHARS = 800


def _dedupe_hash(
    sha256: str, rights: Rights, expires_at: datetime | None, evidence_key: str | None
) -> str:
    raw = "|".join(
        [
            sha256,
            rights.value,
            expires_at.astimezone(timezone.utc).isoformat() if expires_at else "",
            (evidence_key or "").strip(),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _asset_summary(asset: Asset, missing_pages: list[int]) -> dict:
    return {
        "asset_id": str(asset.id),
        "filename": asset.filename,
        "sha256": asset.sha256,
        "object_key": asset.object_key,
        "size_bytes": asset.size_bytes,
        "rights": asset.rights,
        "expires_at": asset.expires_at.isoformat() if asset.expires_at else None,
        "evidence_key": asset.evidence_key,
        "parse_status": asset.parse_status,
        "page_count": asset.page_count,
        "missing_pages": missing_pages,
        "version": asset.version,
    }


def _missing_pages(session: Session, asset_id: uuid.UUID) -> list[int]:
    rows = session.scalars(
        select(AssetPage.page_no).where(
            AssetPage.asset_id == asset_id, AssetPage.is_missing.is_(True)
        )
    ).all()
    return sorted(rows)


def upload_asset(
    session: Session,
    storage,
    principal: Principal,
    *,
    filename: str,
    content_type: str,
    data: bytes,
    rights: Rights,
    evidence_key: str | None,
    expires_at: datetime | None,
    trace_id: str,
) -> tuple[int, dict]:
    principal.require(Permission.DRAFT_EDIT)
    if not data:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "文件为空")
    if len(data) > MAX_ASSET_BYTES:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "文件超过 20MB 上限")
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise AppError(422, "unsupported_document_type", f"不支持的文件类型：{suffix or '无扩展名'}")

    sha256 = hashlib.sha256(data).hexdigest()
    dedupe = _dedupe_hash(sha256, rights, expires_at, evidence_key)
    existing = session.scalar(
        select(Asset).where(
            Asset.workspace_id == principal.workspace_id, Asset.dedupe_hash == dedupe
        )
    )
    if existing is not None:
        return 200, {
            "asset_id": str(existing.id),
            "deduplicated": True,
            **_asset_summary(existing, _missing_pages(session, existing.id)),
        }

    try:
        parsed = parse_document(filename, data)
    except UnsupportedDocument as exc:
        raise AppError(422, "unsupported_document_type", str(exc)) from exc
    except DocumentParseError as exc:
        raise AppError(422, "document_parse_failed", f"文档解析失败：{exc}") from exc

    object_key = f"assets/{sha256[:2]}/{sha256}{suffix}"
    storage.put_bytes(object_key, data)

    asset = Asset(
        id=uuid.uuid4(),
        workspace_id=principal.workspace_id,
        filename=filename,
        content_type=content_type or "application/octet-stream",
        size_bytes=len(data),
        sha256=sha256,
        dedupe_hash=dedupe,
        object_key=object_key,
        rights=rights.value,
        expires_at=expires_at,
        evidence_key=(evidence_key or "").strip() or None,
        parse_status=parsed.status,
        page_count=parsed.page_count,
        uploaded_by=principal.user_id,
        version=1,
    )
    session.add(asset)
    session.flush()
    for page in parsed.pages:
        session.add(
            AssetPage(
                id=uuid.uuid4(),
                workspace_id=principal.workspace_id,
                asset_id=asset.id,
                page_no=page.page_no,
                text=page.text,
                char_count=len(page.text),
                is_missing=page.is_missing,
            )
        )
    AuditRepository(session).add(
        workspace_id=principal.workspace_id,
        actor_id=principal.user_id,
        action="asset.uploaded",
        object_type="asset",
        object_id=str(asset.id),
        before_state={},
        after_state={
            "rights": asset.rights,
            "expires_at": asset.expires_at.isoformat() if asset.expires_at else None,
            "evidence_key": asset.evidence_key,
            "parse_status": asset.parse_status,
        },
        trace_id=trace_id,
    )
    session.flush()
    return 201, {
        "asset_id": str(asset.id),
        "deduplicated": False,
        **_asset_summary(asset, parsed.missing_pages),
    }


def list_assets(session: Session, principal: Principal, rights: Rights | None = None) -> list[dict]:
    principal.require(Permission.DRAFT_EDIT)
    query = select(Asset).where(Asset.workspace_id == principal.workspace_id)
    if rights is not None:
        query = query.where(Asset.rights == rights.value)
    assets = session.scalars(query.order_by(Asset.created_at)).all()
    return [_asset_summary(a, _missing_pages(session, a.id)) for a in assets]


def get_asset(session: Session, principal: Principal, asset_id: uuid.UUID) -> dict:
    principal.require(Permission.DRAFT_EDIT)
    asset = session.scalar(
        select(Asset).where(Asset.id == asset_id, Asset.workspace_id == principal.workspace_id)
    )
    if asset is None:
        raise not_found("资料不存在")
    return _asset_summary(asset, _missing_pages(session, asset.id))


def preview_page(session: Session, principal: Principal, asset_id: uuid.UUID, page_no: int) -> dict:
    principal.require(Permission.DRAFT_EDIT)
    asset = session.scalar(
        select(Asset).where(Asset.id == asset_id, Asset.workspace_id == principal.workspace_id)
    )
    if asset is None:
        raise not_found("资料不存在")
    page = session.scalar(
        select(AssetPage).where(AssetPage.asset_id == asset.id, AssetPage.page_no == page_no)
    )
    if page is None:
        raise not_found("页不存在")
    return {
        "asset_id": str(asset.id),
        "page_no": page.page_no,
        "is_missing": page.is_missing,
        "char_count": page.char_count,
        "text": page.text[:PREVIEW_CHARS],
    }
