"""商品与商品版本用例：授权拦截、版本递增、版本锁定与预览。"""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from siyu_domain.errors import AppError, ErrorCode, not_found, version_conflict
from siyu_domain.roles import Permission
from siyu_domain.rights import Rights, evaluate_sales_rights
from siyu_persistence.models import Asset, AssetPage, Product, ProductAsset, ProductVersion
from siyu_persistence.repositories import AuditRepository

from .identity import Principal

PREVIEW_PAGE_CHARS = 500


def _safe_name(filename: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", filename)[:80] or "delivery.bin"


def _version_dict(version: ProductVersion) -> dict:
    return {
        "product_version_id": str(version.id),
        "product_id": str(version.product_id),
        "revision": version.revision,
        "price_fen": version.price_fen,
        "currency": version.currency,
        "file_hash": version.file_hash,
        "status": version.status,
        "delivery_object_key": version.delivery_object_key,
        "delivery_sha256": version.delivery_sha256,
        "created_at": version.created_at.isoformat(),
    }


def create_product(session: Session, principal: Principal, *, title: str, trace_id: str) -> tuple[int, dict]:
    principal.require(Permission.DRAFT_EDIT)
    title = title.strip()
    if not title:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "商品标题不能为空")
    product = Product(
        id=uuid.uuid4(),
        workspace_id=principal.workspace_id,
        title=title,
        status="draft",
        created_by=principal.user_id,
        version=1,
    )
    session.add(product)
    session.flush()
    AuditRepository(session).add(
        workspace_id=principal.workspace_id,
        actor_id=principal.user_id,
        action="product.created",
        object_type="product",
        object_id=str(product.id),
        before_state={},
        after_state={"title": product.title, "status": product.status},
        trace_id=trace_id,
    )
    return 201, {"product_id": str(product.id), "title": product.title, "status": product.status, "version": product.version}


def list_products(session: Session, principal: Principal) -> list[dict]:
    principal.require(Permission.DRAFT_EDIT)
    products = session.scalars(
        select(Product).where(Product.workspace_id == principal.workspace_id).order_by(Product.created_at)
    ).all()
    return [
        {"product_id": str(p.id), "title": p.title, "status": p.status, "version": p.version}
        for p in products
    ]


def _load_product(session: Session, principal: Principal, product_id: uuid.UUID) -> Product:
    product = session.scalar(
        select(Product).where(Product.id == product_id, Product.workspace_id == principal.workspace_id)
    )
    if product is None:
        raise not_found("商品不存在")
    return product


def create_product_version(
    session: Session,
    storage,
    principal: Principal,
    *,
    product_id: uuid.UUID,
    asset_ids: list[uuid.UUID],
    price_fen: int,
    currency: str,
    delivery_filename: str | None,
    delivery_bytes: bytes | None,
    trace_id: str,
) -> tuple[int, dict]:
    principal.require(Permission.DRAFT_EDIT)
    product = _load_product(session, principal, product_id)

    unique_ids = list(dict.fromkeys(asset_ids))
    if not unique_ids:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "至少需要一个来源资料")
    if price_fen < 0:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "价格不能为负")
    currency = (currency or "CNY").upper()
    if len(currency) != 3:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "币种必须是 3 位代码")

    assets = session.scalars(
        select(Asset).where(Asset.id.in_(unique_ids), Asset.workspace_id == principal.workspace_id)
    ).all()
    if len(assets) != len(unique_ids):
        raise not_found("来源资料不存在或不在当前工作空间")

    now = datetime.now(timezone.utc)
    blocked: list[dict] = []
    for asset in assets:
        decision = evaluate_sales_rights(
            rights=Rights(asset.rights),
            expires_at=asset.expires_at,
            evidence_key=asset.evidence_key,
            now=now,
        )
        if not decision.allowed:
            blocked.append({"asset_id": str(asset.id), "issues": [i.value for i in decision.issues]})
    if blocked:
        # 授权缺失/到期/无证据：拦截销售版本，公开产物数为零（不创建任何版本行）。
        raise AppError(
            409,
            "sales_rights_blocked",
            "存在无销售授权、授权到期或缺少授权证据的资料，禁止创建销售版本",
            details={"blocked_assets": blocked},
        )

    max_revision = session.scalar(
        select(func.coalesce(func.max(ProductVersion.revision), 0)).where(
            ProductVersion.product_id == product.id
        )
    )
    revision = int(max_revision or 0) + 1
    version_id = uuid.uuid4()

    delivery_key = None
    delivery_sha = None
    if delivery_bytes:
        delivery_sha = hashlib.sha256(delivery_bytes).hexdigest()
        delivery_key = f"deliveries/{product.id}/{version_id}/{_safe_name(delivery_filename or 'delivery.bin')}"
        storage.put_bytes(delivery_key, delivery_bytes)

    digest_source = "|".join(
        [f"{a.sha256}:{a.id}" for a in sorted(assets, key=lambda a: str(a.id))]
        + [delivery_sha or ""]
    )
    file_hash = hashlib.sha256(digest_source.encode("utf-8")).hexdigest()

    version = ProductVersion(
        id=version_id,
        workspace_id=principal.workspace_id,
        product_id=product.id,
        revision=revision,
        price_fen=price_fen,
        currency=currency,
        file_hash=file_hash,
        delivery_object_key=delivery_key,
        delivery_sha256=delivery_sha,
        status="draft",
        created_by=principal.user_id,
    )
    session.add(version)
    session.flush()
    for asset in assets:
        session.add(
            ProductAsset(
                id=uuid.uuid4(),
                workspace_id=principal.workspace_id,
                product_version_id=version.id,
                asset_id=asset.id,
            )
        )
    AuditRepository(session).add(
        workspace_id=principal.workspace_id,
        actor_id=principal.user_id,
        action="product_version.created",
        object_type="product_version",
        object_id=str(version.id),
        before_state={},
        after_state={
            "revision": revision,
            "price_fen": price_fen,
            "currency": currency,
            "asset_ids": sorted(str(a.id) for a in assets),
        },
        trace_id=trace_id,
    )
    session.flush()
    return 201, {**_version_dict(version), "asset_count": len(assets)}


def _load_version(
    session: Session, principal: Principal, product_id: uuid.UUID, version_id: uuid.UUID
) -> ProductVersion:
    version = session.scalar(
        select(ProductVersion).where(
            ProductVersion.id == version_id,
            ProductVersion.product_id == product_id,
            ProductVersion.workspace_id == principal.workspace_id,
        )
    )
    if version is None:
        raise not_found("商品版本不存在")
    return version


def list_versions(session: Session, principal: Principal, product_id: uuid.UUID) -> list[dict]:
    principal.require(Permission.DRAFT_EDIT)
    _load_product(session, principal, product_id)
    versions = session.scalars(
        select(ProductVersion)
        .where(ProductVersion.product_id == product_id, ProductVersion.workspace_id == principal.workspace_id)
        .order_by(ProductVersion.revision)
    ).all()
    return [_version_dict(v) for v in versions]


def lock_version(
    session: Session, principal: Principal, *, product_id: uuid.UUID, version_id: uuid.UUID, version: int | None, trace_id: str
) -> tuple[int, dict]:
    principal.require(Permission.DRAFT_EDIT)
    record = _load_version(session, principal, product_id, version_id)
    if version is not None and version != record.revision:
        raise version_conflict("版本号与当前修订不一致")
    if record.status == "locked":
        return 200, {**_version_dict(record), "already_locked": True}
    if record.status == "blocked":
        raise AppError(409, "version_blocked", "被拦截的版本不能锁定")
    before = {"status": record.status}
    record.status = "locked"
    AuditRepository(session).add(
        workspace_id=principal.workspace_id,
        actor_id=principal.user_id,
        action="product_version.locked",
        object_type="product_version",
        object_id=str(record.id),
        before_state=before,
        after_state={"status": record.status},
        trace_id=trace_id,
    )
    session.flush()
    return 200, {**_version_dict(record), "already_locked": False}


def preview_version(
    session: Session, principal: Principal, *, product_id: uuid.UUID, version_id: uuid.UUID
) -> dict:
    principal.require(Permission.DRAFT_EDIT)
    product = _load_product(session, principal, product_id)
    version = _load_version(session, principal, product_id, version_id)
    links = session.scalars(
        select(ProductAsset).where(
            ProductAsset.product_version_id == version.id,
            ProductAsset.workspace_id == principal.workspace_id,
        )
    ).all()
    asset_ids = [link.asset_id for link in links]
    assets = session.scalars(
        select(Asset).where(Asset.id.in_(asset_ids), Asset.workspace_id == principal.workspace_id)
    ).all() if asset_ids else []
    pages = session.scalars(
        select(AssetPage).where(AssetPage.asset_id.in_(asset_ids)).order_by(AssetPage.asset_id, AssetPage.page_no)
    ).all() if asset_ids else []

    pages_by_asset: dict[uuid.UUID, list[dict]] = {}
    for page in pages:
        pages_by_asset.setdefault(page.asset_id, []).append(
            {
                "page_no": page.page_no,
                "is_missing": page.is_missing,
                "char_count": page.char_count,
                "text": page.text[:PREVIEW_PAGE_CHARS],
            }
        )
    return {
        "product": {"product_id": str(product.id), "title": product.title, "status": product.status},
        "version": _version_dict(version),
        "sources": [
            {
                "asset_id": str(asset.id),
                "filename": asset.filename,
                "sha256": asset.sha256,
                "rights": asset.rights,
                "expires_at": asset.expires_at.isoformat() if asset.expires_at else None,
                "evidence_key": asset.evidence_key,
                "parse_status": asset.parse_status,
                "pages": pages_by_asset.get(asset.id, []),
            }
            for asset in assets
        ],
        "missing_pages": [
            {"asset_id": str(a.id), "pages": [p["page_no"] for p in pages_by_asset.get(a.id, []) if p["is_missing"]]}
            for a in assets
            if any(p["is_missing"] for p in pages_by_asset.get(a.id, []))
        ],
    }
