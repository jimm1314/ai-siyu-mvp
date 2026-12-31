"""M05 交付与下载用例：交付失败可重试且不再次计款；下载逐次校验权益、订单与买家。"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import NoReturn

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from siyu_domain.errors import AppError, ErrorCode, forbidden, not_found
from siyu_domain.roles import Permission
from siyu_persistence.models import Delivery, Entitlement, Order, OrderItem, ProductVersion
from siyu_persistence.repositories import AuditRepository, utcnow

from .identity import Principal
from .orders import mask_buyer_id


def _require_delivery_permission(principal: Principal) -> None:
    if not (
        principal.can(Permission.DRAFT_EDIT) or principal.can(Permission.DELIVERY_RESEND_REQUEST)
    ):
        raise forbidden("需要草稿编辑或补发申请权限")


def latest_delivery(
    session: Session, workspace_id: uuid.UUID, order_id: uuid.UUID
) -> Delivery | None:
    return session.scalar(
        select(Delivery)
        .where(Delivery.workspace_id == workspace_id, Delivery.order_id == order_id)
        .order_by(Delivery.attempt.desc(), Delivery.created_at.desc())
        .limit(1)
    )


def get_or_create_entitlement(
    session: Session, *, workspace_id: uuid.UUID, order: Order, order_item: OrderItem
) -> Entitlement:
    """按订单明细创建或复用权益；唯一约束 (order_item_id, type) 保证只有一份。"""
    entitlement = session.scalar(
        select(Entitlement).where(
            Entitlement.order_item_id == order_item.id,
            Entitlement.type == "download",
            Entitlement.workspace_id == workspace_id,
        )
    )
    if entitlement is None:
        entitlement = Entitlement(
            id=uuid.uuid4(),
            workspace_id=workspace_id,
            order_id=order.id,
            order_item_id=order_item.id,
            product_version_id=order_item.product_version_id,
            buyer_id=order.buyer_id,
            type="download",
            status="active",
        )
        session.add(entitlement)
        session.flush()
    return entitlement


def attempt_delivery(
    session: Session,
    storage,
    *,
    order: Order,
    entitlement: Entitlement,
    actor_id: uuid.UUID | None,
    trace_id: str,
) -> Delivery:
    """执行一次交付尝试：只读交付文件并记录尝试，不改金额、不写支付事件。"""
    if order.status != "paid":
        raise AppError(409, "order_not_paid", "订单未支付或已退款，不能交付")
    if entitlement.status != "active":
        raise AppError(409, "entitlement_revoked", "权益已撤销，不能交付")

    version = session.scalar(
        select(ProductVersion).where(
            ProductVersion.id == entitlement.product_version_id,
            ProductVersion.workspace_id == order.workspace_id,
        )
    )
    if version is None:
        raise not_found("商品版本不存在")

    previous_attempt = session.scalar(
        select(func.coalesce(func.max(Delivery.attempt), 0)).where(
            Delivery.workspace_id == order.workspace_id,
            Delivery.order_id == order.id,
        )
    )
    attempt = int(previous_attempt or 0) + 1
    object_key = version.delivery_object_key
    before_status = order.delivery_status
    data: bytes | None = None
    error: str | None = None
    if not object_key:
        error = "delivery_object_missing"
    else:
        try:
            data = storage.read_bytes(object_key)
        except Exception as exc:  # 存储不可读：记录失败，等待重试；不改变支付状态
            error = f"storage_read_failed:{type(exc).__name__}"

    if data is None:
        delivery = Delivery(
            id=uuid.uuid4(),
            workspace_id=order.workspace_id,
            order_id=order.id,
            entitlement_id=entitlement.id,
            status="failed",
            attempt=attempt,
            object_key=object_key,
            sha256=None,
            receipt=None,
            error=error or "delivery_failed",
        )
        session.add(delivery)
        order.delivery_status = "failed"
        session.flush()
        AuditRepository(session).add(
            workspace_id=order.workspace_id,
            actor_id=actor_id,
            action="delivery.failed",
            object_type="delivery",
            object_id=str(delivery.id),
            before_state={"delivery_status": before_status},
            after_state={
                "delivery_status": order.delivery_status,
                "delivery_id": str(delivery.id),
                "entitlement_id": str(entitlement.id),
                "attempt": attempt,
                "error": delivery.error,
            },
            trace_id=trace_id,
        )
        return delivery

    sha256 = hashlib.sha256(data).hexdigest()
    receipt = json.dumps(
        {"object_key": object_key, "sha256": sha256, "size_bytes": len(data)},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    delivery = Delivery(
        id=uuid.uuid4(),
        workspace_id=order.workspace_id,
        order_id=order.id,
        entitlement_id=entitlement.id,
        status="succeeded",
        attempt=attempt,
        object_key=object_key,
        sha256=sha256,
        receipt=receipt,
        error=None,
    )
    session.add(delivery)
    order.delivery_status = "delivered"
    session.flush()
    AuditRepository(session).add(
        workspace_id=order.workspace_id,
        actor_id=actor_id,
        action="delivery.succeeded",
        object_type="delivery",
        object_id=str(delivery.id),
        before_state={"delivery_status": before_status},
        after_state={
            "delivery_status": order.delivery_status,
            "delivery_id": str(delivery.id),
            "entitlement_id": str(entitlement.id),
            "attempt": attempt,
            "object_key": object_key,
            "sha256": sha256,
            "size_bytes": len(data),
        },
        trace_id=trace_id,
    )
    return delivery


def deliver_order(
    session: Session,
    storage,
    principal: Principal,
    *,
    order_id: uuid.UUID,
    trace_id: str,
) -> tuple[int, dict]:
    """触发（或重试）订单交付：复用同一权益，失败不改变支付状态。"""
    _require_delivery_permission(principal)
    order = session.scalar(
        select(Order)
        .where(Order.id == order_id, Order.workspace_id == principal.workspace_id)
        .with_for_update()
    )
    if order is None:
        raise not_found("订单不存在或不在当前工作空间")
    if order.status != "paid":
        raise AppError(409, "order_not_paid", "订单未支付或已退款，不能交付")

    order_item = session.scalar(
        select(OrderItem)
        .where(OrderItem.order_id == order.id, OrderItem.workspace_id == order.workspace_id)
        .order_by(OrderItem.id)
        .limit(1)
    )
    if order_item is None:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "订单缺少明细")

    entitlement = session.scalar(
        select(Entitlement).where(
            Entitlement.order_item_id == order_item.id,
            Entitlement.type == "download",
            Entitlement.workspace_id == order.workspace_id,
        )
    )
    if entitlement is not None and entitlement.status != "active":
        raise AppError(409, "entitlement_revoked", "权益已撤销，不能交付")
    if entitlement is None:
        entitlement = get_or_create_entitlement(
            session, workspace_id=order.workspace_id, order=order, order_item=order_item
        )

    version = session.scalar(
        select(ProductVersion).where(
            ProductVersion.id == entitlement.product_version_id,
            ProductVersion.workspace_id == order.workspace_id,
        )
    )
    if version is None:
        raise not_found("商品版本不存在")

    if order.delivery_status == "delivered":
        existing = latest_delivery(session, order.workspace_id, order.id)
        if existing is not None and existing.status == "succeeded":
            return 200, {
                "order_id": str(order.id),
                "status": order.status,
                "delivery_status": order.delivery_status,
                "delivery_result": existing.status,
                "entitlement_id": str(entitlement.id),
                "delivery_id": str(existing.id),
                "attempt": existing.attempt,
                "error": None,
                "already_delivered": True,
                "retryable": False,
            }

    delivery = attempt_delivery(
        session,
        storage,
        order=order,
        entitlement=entitlement,
        actor_id=principal.user_id,
        trace_id=trace_id,
    )
    return 200, {
        "order_id": str(order.id),
        "status": order.status,
        "delivery_status": order.delivery_status,
        "delivery_result": delivery.status,
        "entitlement_id": str(entitlement.id),
        "delivery_id": str(delivery.id),
        "attempt": delivery.attempt,
        "error": delivery.error,
        "already_delivered": False,
        "retryable": delivery.status != "succeeded",
    }


def download_entitlement(
    session: Session,
    storage,
    principal: Principal,
    *,
    entitlement_id: uuid.UUID,
    buyer_id: str | None,
    trace_id: str,
) -> bytes:
    """下载交付文件：逐次校验空间、权益、订单支付状态与买家身份；拒绝时无文件字节。"""

    def deny(error: AppError, *, reason: str, masked_buyer: str | None = None) -> NoReturn:
        AuditRepository(session).add(
            workspace_id=principal.workspace_id,
            actor_id=principal.user_id,
            action="entitlement.download_denied",
            object_type="entitlement",
            object_id=str(entitlement_id),
            before_state={},
            after_state={
                "result": "denied",
                "reason": reason,
                "buyer_id": masked_buyer,
                "downloaded_at": utcnow().isoformat(),
            },
            trace_id=trace_id,
        )
        session.commit()
        raise error

    entitlement = session.scalar(
        select(Entitlement).where(
            Entitlement.id == entitlement_id,
            Entitlement.workspace_id == principal.workspace_id,
        )
    )
    if entitlement is None:
        deny(
            not_found("权益不存在或不在当前工作空间"),
            reason="entitlement_not_found",
            masked_buyer=mask_buyer_id(buyer_id) if buyer_id else None,
        )
    if buyer_id is None or not buyer_id.strip():
        deny(forbidden("缺少买家身份"), reason="buyer_missing")
    buyer_id = buyer_id.strip()
    masked_buyer = mask_buyer_id(buyer_id)

    order = session.scalar(
        select(Order).where(
            Order.id == entitlement.order_id,
            Order.workspace_id == principal.workspace_id,
        )
    )
    if order is None:
        deny(not_found("订单不存在"), reason="order_not_found", masked_buyer=masked_buyer)
    if entitlement.status != "active":
        deny(
            forbidden("权益不可用"),
            reason="entitlement_revoked",
            masked_buyer=masked_buyer,
        )
    if order.status != "paid":
        deny(
            forbidden("订单未支付或已退款"),
            reason="order_not_paid",
            masked_buyer=masked_buyer,
        )
    if entitlement.buyer_id != order.buyer_id or buyer_id != order.buyer_id:
        deny(
            forbidden("买家身份不匹配"),
            reason="buyer_mismatch",
            masked_buyer=masked_buyer,
        )

    version = session.scalar(
        select(ProductVersion).where(
            ProductVersion.id == entitlement.product_version_id,
            ProductVersion.workspace_id == principal.workspace_id,
        )
    )
    if version is None:
        deny(not_found("商品版本不存在"), reason="version_not_found", masked_buyer=masked_buyer)
    object_key = version.delivery_object_key
    if not object_key:
        deny(
            AppError(503, ErrorCode.DEPENDENCY_UNAVAILABLE, "交付文件暂不可用", retryable=True),
            reason="delivery_object_missing",
            masked_buyer=masked_buyer,
        )
    try:
        data = storage.read_bytes(object_key)
    except Exception:
        deny(
            AppError(503, ErrorCode.DEPENDENCY_UNAVAILABLE, "交付文件暂不可用", retryable=True),
            reason="storage_read_failed",
            masked_buyer=masked_buyer,
        )

    AuditRepository(session).add(
        workspace_id=principal.workspace_id,
        actor_id=principal.user_id,
        action="entitlement.downloaded",
        object_type="entitlement",
        object_id=str(entitlement.id),
        before_state={},
        after_state={
            "result": "allowed",
            "buyer_id": masked_buyer,
            "order_id": str(order.id),
            "product_version_id": str(version.id),
            "sha256": hashlib.sha256(data).hexdigest(),
            "size_bytes": len(data),
            "downloaded_at": utcnow().isoformat(),
        },
        trace_id=trace_id,
    )
    return data
