"""发布包用例：导出前复查授权、生成 ZIP（manifest + 文案 + 4 张 PNG 卡片）、回填与待核对。

- 需要 DRAFT_EDIT（operator）；草稿必须已通过当前修订审核。
- 唯一键 (workspace, channel, account_alias, draft_id, draft_revision)：重复导出复用已有记录，不重复打包。
- T06：提交结果未知（timeout）时置 unknown，不自动重试；unknown 只能由人工核对显式确认（manual_verified=true）。
"""

from __future__ import annotations

import hashlib
import io
import json
import uuid
import zipfile

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from siyu_adapters.cards import RENDERER, render_card
from siyu_domain.errors import AppError, ErrorCode, forbidden, not_found, version_conflict
from siyu_domain.roles import Permission
from siyu_domain.rights import Rights, evaluate_sales_rights
from siyu_persistence.models import (
    Asset,
    Draft,
    ProductAsset,
    ProductVersion,
    Publication,
    Review,
)
from siyu_persistence.repositories import AuditRepository, utcnow

from .idempotency import execute_idempotent
from .identity import Principal

SLIDE_INDICES = (1, 2, 3, 4)
PACKAGE_TEXT_FILES = ("title.txt", "body.txt", "tags.txt")
ZIP_ENTRY_DATE = (1980, 1, 1, 0, 0, 0)
CONFIRM_OUTCOMES = (None, "submitted", "timeout")


def _publication_payload(publication: Publication) -> dict:
    return {
        "publication_id": str(publication.id),
        "status": publication.status,
        "draft_id": str(publication.draft_id),
        "draft_revision": publication.draft_revision,
        "product_version_id": str(publication.product_version_id),
        "channel": publication.channel,
        "account_alias": publication.account_alias,
        "package_key": publication.package_key,
        "package_sha256": publication.package_sha256,
        "manifest": publication.manifest,
        "artifact_url": publication.artifact_url,
        "receipt": publication.receipt,
        "submitted_at": (
            publication.submitted_at.isoformat() if publication.submitted_at else None
        ),
        "confirmed_at": (
            publication.confirmed_at.isoformat() if publication.confirmed_at else None
        ),
        "version": publication.version,
        "created_at": publication.created_at.isoformat() if publication.created_at else None,
    }


def _write_zip_entry(archive: zipfile.ZipFile, name: str, data: bytes) -> None:
    info = zipfile.ZipInfo(name, date_time=ZIP_ENTRY_DATE)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o600 << 16
    archive.writestr(info, data)


def _build_package(
    session: Session,
    *,
    draft: Draft,
    version: ProductVersion,
    channel: str,
    account_alias: str,
) -> tuple[bytes, dict]:
    """在内存中生成发布包 ZIP 与 manifest；manifest 不包含授权凭证、密钥或用户信息。"""
    content = draft.content or {}
    slides: dict[int, dict] = {}
    for slide in content.get("slides") or []:
        if isinstance(slide, dict):
            idx = slide.get("index")
            if isinstance(idx, int) and idx in SLIDE_INDICES:
                slides[idx] = slide

    titles = [str(t) for t in (content.get("titles") or [])]
    body = str(content.get("body") or "")
    tags = [str(t) for t in (content.get("tags") or [])]

    files_bytes: dict[str, bytes] = {
        "title.txt": "\n".join(titles).encode("utf-8"),
        "body.txt": body.encode("utf-8"),
        "tags.txt": "\n".join(tags).encode("utf-8"),
    }
    for index in SLIDE_INDICES:
        slide = slides.get(index, {})
        files_bytes[f"{index:02d}.png"] = render_card(
            index, str(slide.get("heading") or ""), str(slide.get("text") or "")
        )

    files_hashes = {
        name: hashlib.sha256(data).hexdigest() for name, data in files_bytes.items()
    }

    review = session.scalar(
        select(Review)
        .where(
            Review.draft_id == draft.id,
            Review.revision == draft.revision,
            Review.decision == "approve",
        )
        .order_by(Review.created_at.desc())
        .limit(1)
    )
    approved_at = review.created_at if review is not None else draft.created_at

    manifest = {
        "product_version_id": str(version.id),
        "product_id": str(version.product_id),
        "draft_id": str(draft.id),
        "draft_revision": draft.revision,
        "channel": channel,
        "account_alias": account_alias,
        "approved_at": approved_at.isoformat() if approved_at else None,
        "renderer": RENDERER,
        "files": files_hashes,
    }
    manifest_bytes = json.dumps(
        manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        _write_zip_entry(archive, "manifest.json", manifest_bytes)
        for name in PACKAGE_TEXT_FILES:
            _write_zip_entry(archive, name, files_bytes[name])
        for index in SLIDE_INDICES:
            name = f"{index:02d}.png"
            _write_zip_entry(archive, name, files_bytes[name])
    return buffer.getvalue(), manifest


def _check_sales_rights(session: Session, principal: Principal, version: ProductVersion) -> None:
    asset_ids = session.scalars(
        select(ProductAsset.asset_id).where(
            ProductAsset.product_version_id == version.id,
            ProductAsset.workspace_id == principal.workspace_id,
        )
    ).all()
    assets = (
        session.scalars(
            select(Asset).where(
                Asset.id.in_(asset_ids), Asset.workspace_id == principal.workspace_id
            )
        ).all()
        if asset_ids
        else []
    )
    now = utcnow()
    blocked: list[dict] = []
    for asset in assets:
        decision = evaluate_sales_rights(
            rights=Rights(asset.rights),
            expires_at=asset.expires_at,
            evidence_key=asset.evidence_key,
            now=now,
        )
        if not decision.allowed:
            blocked.append(
                {"asset_id": str(asset.id), "issues": [issue.value for issue in decision.issues]}
            )
    if blocked:
        raise AppError(
            409,
            "sales_rights_blocked",
            "存在无销售授权、授权到期或缺少授权证据的资料，禁止导出发布包",
            details={"blocked_assets": blocked},
        )


def prepare_publication(
    session: Session,
    storage,
    principal: Principal,
    *,
    draft_id: uuid.UUID,
    product_version_id: uuid.UUID,
    channel: str,
    account_alias: str,
    idempotency_key: str | None,
    request_hash: str,
    trace_id: str,
    route: str,
) -> tuple[int, dict]:
    principal.require(Permission.DRAFT_EDIT)
    channel = (channel or "").strip()
    account_alias = (account_alias or "").strip()
    if not channel or len(channel) > 60:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "渠道不能为空且不超过 60 字符")
    if not account_alias or len(account_alias) > 80:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "账号别名不能为空且不超过 80 字符")

    def operation() -> tuple[int, dict]:
        draft = session.scalar(
            select(Draft).where(
                Draft.id == draft_id, Draft.workspace_id == principal.workspace_id
            )
        )
        if draft is None:
            raise not_found("草稿不存在或不在当前工作空间")
        if draft.status != "approved" or draft.approved_revision != draft.revision:
            raise AppError(409, "draft_not_approved", "草稿未通过当前修订的审核，不能导出发布包")

        version = session.scalar(
            select(ProductVersion).where(
                ProductVersion.id == product_version_id,
                ProductVersion.workspace_id == principal.workspace_id,
            )
        )
        if version is None:
            raise not_found("商品版本不存在或不在当前工作空间")
        if draft.product_version_id != version.id:
            raise AppError(409, "draft_version_mismatch", "草稿不属于该商品版本")

        # 导出前复查授权：任一来源资料授权缺失/到期/无证据即拦截，不生成任何包。
        _check_sales_rights(session, principal, version)

        existing = session.scalar(
            select(Publication).where(
                Publication.workspace_id == principal.workspace_id,
                Publication.channel == channel,
                Publication.account_alias == account_alias,
                Publication.draft_id == draft.id,
                Publication.draft_revision == draft.revision,
            )
        )
        if existing is not None:
            return 200, {**_publication_payload(existing), "reused": True}

        package_bytes, manifest = _build_package(
            session, draft=draft, version=version, channel=channel, account_alias=account_alias
        )
        publication_id = uuid.uuid4()
        package_key = f"publications/{principal.workspace_id}/{publication_id}.zip"
        stored = storage.put_bytes(package_key, package_bytes)
        publication = Publication(
            id=publication_id,
            workspace_id=principal.workspace_id,
            draft_id=draft.id,
            draft_revision=draft.revision,
            product_version_id=version.id,
            channel=channel,
            account_alias=account_alias,
            status="prepared",
            package_key=stored["object_key"],
            package_sha256=stored["sha256"],
            manifest=manifest,
            created_by=principal.user_id,
            version=1,
        )
        session.add(publication)
        session.flush()
        AuditRepository(session).add(
            workspace_id=principal.workspace_id,
            actor_id=principal.user_id,
            action="publication.prepared",
            object_type="publication",
            object_id=str(publication.id),
            before_state={},
            after_state={
                "draft_id": str(draft.id),
                "draft_revision": draft.revision,
                "product_version_id": str(version.id),
                "channel": channel,
                "account_alias": account_alias,
                "package_sha256": publication.package_sha256,
                "status": publication.status,
            },
            trace_id=trace_id,
        )
        session.flush()
        return 201, {**_publication_payload(publication), "reused": False}

    return execute_idempotent(
        session,
        workspace_id=principal.workspace_id,
        route=route,
        key=idempotency_key,
        request_hash=request_hash,
        operation=operation,
    )


def confirm_publication(
    session: Session,
    principal: Principal,
    *,
    publication_id: uuid.UUID,
    artifact_url: str | None,
    receipt: str | None,
    outcome: str | None,
    manual_verified: bool = False,
    version: int | None = None,
    idempotency_key: str | None,
    request_hash: str,
    trace_id: str,
    route: str,
) -> tuple[int, dict]:
    principal.require(Permission.DRAFT_EDIT)
    if outcome not in CONFIRM_OUTCOMES:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "outcome 只能是 submitted 或 timeout")
    artifact = (artifact_url or "").strip() or None
    receipt_value = (receipt or "").strip() or None
    if artifact is not None and len(artifact) > 500:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "artifact_url 不能超过 500 字符")
    publication = session.scalar(
        select(Publication).where(
            Publication.id == publication_id,
            Publication.workspace_id == principal.workspace_id,
        )
    )
    if publication is None:
        raise not_found("发布记录不存在或不在当前工作空间")

    def operation() -> tuple[int, dict]:
        session.refresh(publication)
        if publication.status == "confirmed":
            raise AppError(409, "publication_already_confirmed", "发布已确认，不能再次修改")
        if version is not None and version != publication.version:
            raise version_conflict("发布记录版本不一致，请刷新后重试")

        now = utcnow()
        expected_version = publication.version
        before = {
            "status": publication.status,
            "artifact_url": publication.artifact_url,
            "receipt": publication.receipt,
            "version": publication.version,
        }

        if outcome == "timeout":
            # T06：结果未知置 unknown，不自动重试、不改回 prepared。
            new_status = "unknown"
            new_artifact = publication.artifact_url
            new_receipt = publication.receipt
            submitted_at = publication.submitted_at or now
            confirmed_at = publication.confirmed_at
            action = "publication.unknown"
        elif publication.status == "unknown":
            # 未知状态只能通过人工核对显式确认（manual_verified=true）才转 confirmed。
            if not manual_verified:
                raise AppError(
                    409,
                    "manual_verification_required",
                    "发布结果未知，需人工核对并显式传 manual_verified=true 后才能确认",
                )
            if not artifact or not receipt_value:
                raise AppError(
                    422,
                    ErrorCode.VALIDATION_FAILED,
                    "人工确认必须同时提供 artifact_url 与 receipt",
                )
            new_status = "confirmed"
            new_artifact = artifact
            new_receipt = receipt_value
            submitted_at = publication.submitted_at or now
            confirmed_at = now
            action = "publication.confirmed"
        else:
            if artifact and receipt_value:
                new_status = "confirmed"
                new_artifact = artifact
                new_receipt = receipt_value
                submitted_at = publication.submitted_at or now
                confirmed_at = now
                action = "publication.confirmed"
            else:
                new_status = "pending_verification"
                new_artifact = artifact or publication.artifact_url
                new_receipt = receipt_value or publication.receipt
                submitted_at = publication.submitted_at or now
                confirmed_at = publication.confirmed_at
                action = "publication.pending_verification"

        result = session.execute(
            update(Publication)
            .where(
                Publication.id == publication.id,
                Publication.workspace_id == principal.workspace_id,
                Publication.status != "confirmed",
                Publication.version == expected_version,
            )
            .values(
                status=new_status,
                artifact_url=new_artifact,
                receipt=new_receipt,
                submitted_at=submitted_at,
                confirmed_at=confirmed_at,
                version=expected_version + 1,
            )
            .execution_options(synchronize_session=False)
        )
        if (result.rowcount or 0) == 0:
            session.refresh(publication)
            if publication.status == "confirmed":
                raise AppError(409, "publication_already_confirmed", "发布已确认，不能再次修改")
            raise version_conflict("发布记录已变更，请刷新后重试")
        session.refresh(publication)
        AuditRepository(session).add(
            workspace_id=principal.workspace_id,
            actor_id=principal.user_id,
            action=action,
            object_type="publication",
            object_id=str(publication.id),
            before_state=before,
            after_state={
                "status": publication.status,
                "artifact_url": publication.artifact_url,
                "receipt": publication.receipt,
                "version": publication.version,
                "outcome": outcome,
                "manual_verified": manual_verified,
            },
            trace_id=trace_id,
        )
        return 200, _publication_payload(publication)

    return execute_idempotent(
        session,
        workspace_id=principal.workspace_id,
        route=route,
        key=idempotency_key,
        request_hash=request_hash,
        operation=operation,
    )


def get_publication(session: Session, principal: Principal, publication_id: uuid.UUID) -> dict:
    principal.require(Permission.DRAFT_EDIT)
    publication = session.scalar(
        select(Publication).where(
            Publication.id == publication_id,
            Publication.workspace_id == principal.workspace_id,
        )
    )
    if publication is None:
        raise not_found("发布记录不存在或不在当前工作空间")
    return _publication_payload(publication)


def _require_publication_read(principal: Principal) -> None:
    if not (
        principal.can(Permission.DRAFT_EDIT)
        or principal.can(Permission.PUBLICATION_EXPORT)
        or principal.can(Permission.REVIEW_APPROVE)
    ):
        raise forbidden("当前角色无权查看或下载发布包")


def list_publications(
    session: Session,
    principal: Principal,
    *,
    draft_id: uuid.UUID | None = None,
    status: str | None = None,
    limit: int = 50,
) -> list[dict]:
    """发布记录列表：按创建时间倒序，支持按草稿与状态筛选。"""
    _require_publication_read(principal)
    stmt = select(Publication).where(Publication.workspace_id == principal.workspace_id)
    if draft_id is not None:
        stmt = stmt.where(Publication.draft_id == draft_id)
    if status:
        stmt = stmt.where(Publication.status == status.strip())
    stmt = stmt.order_by(Publication.created_at.desc(), Publication.id).limit(
        max(1, min(limit, 200))
    )
    return [_publication_payload(pub) for pub in session.scalars(stmt).all()]


def read_publication_package(
    session: Session,
    storage,
    principal: Principal,
    publication_id: uuid.UUID,
) -> tuple[bytes, str]:
    """读取已导出发布包 ZIP 字节。"""
    _require_publication_read(principal)
    publication = session.scalar(
        select(Publication).where(
            Publication.id == publication_id,
            Publication.workspace_id == principal.workspace_id,
        )
    )
    if publication is None or not publication.package_key:
        raise not_found("发布包不存在或不在当前工作空间")
    try:
        data = storage.read_bytes(publication.package_key)
    except FileNotFoundError as exc:
        raise not_found("发布包文件缺失") from exc
    except OSError as exc:
        raise AppError(503, ErrorCode.DEPENDENCY_UNAVAILABLE, "私有存储暂时不可用", retryable=True) from exc
    filename = f"publication-{str(publication.id)[:8]}.zip"
    return data, filename


def read_publication_card(
    session: Session,
    storage,
    principal: Principal,
    publication_id: uuid.UUID,
    index: int,
) -> bytes:
    """从已导出发布包 ZIP 中提取第 1..4 页 PNG 图卡字节。"""
    if index not in SLIDE_INDICES:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "图卡页码只允许 1 到 4")
    package_bytes, _ = read_publication_package(session, storage, principal, publication_id)
    entry_name = f"{index:02d}.png"
    try:
        with zipfile.ZipFile(io.BytesIO(package_bytes), "r") as archive:
            return archive.read(entry_name)
    except (zipfile.BadZipFile, KeyError) as exc:
        raise not_found(f"发布包中缺少 {entry_name}") from exc
