"""M05 订单用例：测试下单（外部订单号复用）、脱敏查询与财务退款。

金额一律整数分；订单引用固定商品版本（T13）；响应与审计中的 buyer_id 只保留前 4 位。
"""

from __future__ import annotations

import uuid

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from siyu_domain.errors import AppError, ErrorCode, forbidden, not_found
from siyu_domain.roles import Permission
from siyu_persistence.models import Delivery, Entitlement, Order, OrderItem, ProductVersion
from siyu_persistence.repositories import AuditRepository, utcnow

from .idempotency import execute_idempotent
from .identity import Principal


def mask_buyer_id(buyer_id: str) -> str:
    """脱敏买家标识：只保留前 4 位。"""
    return f"{buyer_id[:4]}***"


def _require_order_read(principal: Principal) -> None:
    if not (
        principal.can(Permission.ORDER_READ_MASKED)
        or principal.can(Permission.DRAFT_EDIT)
        or principal.can(Permission.RECONCILIATION_READ)
    ):
        raise forbidden("需要订单脱敏读取、对账或草稿编辑权限")

def _order_create_payload(order: Order, *, deduplicated: bool) -> dict:
    return {
        "order_id": str(order.id),
        "status": order.status,
        "amount_fen": order.amount_fen,
        "currency": order.currency,
        "external_order_id": order.external_order_id,
        "product_version_id": str(order.product_version_id),
        "deduplicated": deduplicated,
    }


def _find_external_order(
    session: Session,
    *,
    workspace_id: uuid.UUID,
    channel: str,
    merchant_id: str,
    external_order_id: str,
) -> Order | None:
    return session.scalar(
        select(Order).where(
            Order.workspace_id == workspace_id,
            Order.channel == channel,
            Order.merchant_id == merchant_id,
            Order.external_order_id == external_order_id,
        )
    )


def create_test_order(
    session: Session,
    principal: Principal,
    *,
    product_version_id: uuid.UUID,
    buyer_id: str,
    external_order_id: str | None,
    channel: str,
    merchant_id: str,
    idempotency_key: str | None,
    request_hash: str,
    trace_id: str,
) -> tuple[int, dict]:
    """模拟买家下单：任一已登录角色均可；仅允许已锁定的商品版本。"""
    buyer_id = buyer_id.strip()
    channel = channel.strip()
    merchant_id = merchant_id.strip()
    if not buyer_id or not channel or not merchant_id:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "买家、渠道与商家不能为空")

    version = session.scalar(
        select(ProductVersion).where(
            ProductVersion.id == product_version_id,
            ProductVersion.workspace_id == principal.workspace_id,
        )
    )
    if version is None:
        raise not_found("商品版本不存在或不在当前工作空间")
    if version.status != "locked":
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "商品版本未锁定，不能创建订单")

    resolved_external_id = (external_order_id or "").strip() or f"auto-{uuid.uuid4().hex}"

    def operation() -> tuple[int, dict]:
        existing = _find_external_order(
            session,
            workspace_id=principal.workspace_id,
            channel=channel,
            merchant_id=merchant_id,
            external_order_id=resolved_external_id,
        )
        if existing is not None:
            return 200, _order_create_payload(existing, deduplicated=True)

        order = Order(
            id=uuid.uuid4(),
            workspace_id=principal.workspace_id,
            channel=channel,
            merchant_id=merchant_id,
            external_order_id=resolved_external_id,
            buyer_id=buyer_id,
            product_version_id=version.id,
            amount_fen=version.price_fen,
            currency=version.currency,
            status="pending",
            delivery_status="pending",
        )
        item = OrderItem(
            id=uuid.uuid4(),
            workspace_id=principal.workspace_id,
            order_id=order.id,
            product_version_id=version.id,
            price_fen=version.price_fen,
            currency=version.currency,
            quantity=1,
        )
        session.add(order)
        session.add(item)
        try:
            session.flush()
        except IntegrityError:
            # 并发重复外部订单号：唯一约束兜底，回滚后复用已有订单。
            session.rollback()
            existing = _find_external_order(
                session,
                workspace_id=principal.workspace_id,
                channel=channel,
                merchant_id=merchant_id,
                external_order_id=resolved_external_id,
            )
            if existing is None:
                raise
            return 200, _order_create_payload(existing, deduplicated=True)

        AuditRepository(session).add(
            workspace_id=principal.workspace_id,
            actor_id=principal.user_id,
            action="order.created",
            object_type="order",
            object_id=str(order.id),
            before_state={},
            after_state={
                "product_version_id": str(version.id),
                "amount_fen": order.amount_fen,
                "currency": order.currency,
                "channel": channel,
                "merchant_id": merchant_id,
                "external_order_id": resolved_external_id,
                "buyer_id": mask_buyer_id(buyer_id),
                "status": order.status,
                "delivery_status": order.delivery_status,
            },
            trace_id=trace_id,
        )
        session.flush()
        return 201, _order_create_payload(order, deduplicated=False)

    return execute_idempotent(
        session,
        workspace_id=principal.workspace_id,
        route="POST /api/v1/test/orders",
        key=idempotency_key,
        request_hash=request_hash,
        operation=operation,
    )


def get_order_detail(session: Session, principal: Principal, order_id: uuid.UUID) -> dict:
    """订单详情：返回支付/交付/权益状态；buyer_id 脱敏。"""
    _require_order_read(principal)
    order = session.scalar(
        select(Order).where(Order.id == order_id, Order.workspace_id == principal.workspace_id)
    )
    if order is None:
        raise not_found("订单不存在或不在当前工作空间")

    items = session.scalars(
        select(OrderItem).where(
            OrderItem.order_id == order.id, OrderItem.workspace_id == order.workspace_id
        )
    ).all()
    entitlements = session.scalars(
        select(Entitlement)
        .where(
            Entitlement.order_id == order.id, Entitlement.workspace_id == order.workspace_id
        )
        .order_by(Entitlement.created_at)
    ).all()
    deliveries = session.scalars(
        select(Delivery)
        .where(Delivery.order_id == order.id, Delivery.workspace_id == order.workspace_id)
        .order_by(Delivery.attempt, Delivery.created_at)
    ).all()

    return {
        "order_id": str(order.id),
        "status": order.status,
        "delivery_status": order.delivery_status,
        "amount_fen": order.amount_fen,
        "currency": order.currency,
        "product_version_id": str(order.product_version_id),
        "buyer_id": mask_buyer_id(order.buyer_id),
        "external_order_id": order.external_order_id,
        "channel": order.channel,
        "merchant_id": order.merchant_id,
        "order_items": [
            {
                "order_item_id": str(item.id),
                "product_version_id": str(item.product_version_id),
                "price_fen": item.price_fen,
                "currency": item.currency,
                "quantity": item.quantity,
            }
            for item in items
        ],
        "entitlements": [
            {
                "entitlement_id": str(ent.id),
                "order_item_id": str(ent.order_item_id),
                "product_version_id": str(ent.product_version_id),
                "type": ent.type,
                "status": ent.status,
                "revoked_at": ent.revoked_at.isoformat() if ent.revoked_at else None,
            }
            for ent in entitlements
        ],
        "deliveries": [
            {
                "delivery_id": str(delivery.id),
                "entitlement_id": str(delivery.entitlement_id),
                "status": delivery.status,
                "attempt": delivery.attempt,
                "sha256": delivery.sha256,
                "error": delivery.error,
                "created_at": delivery.created_at.isoformat() if delivery.created_at else None,
            }
            for delivery in deliveries
        ],
    }



def list_orders(
    session: Session,
    principal: Principal,
    *,
    status: str | None = None,
    q: str | None = None,
    limit: int = 50,
) -> list[dict]:
    """脱敏订单列表：按创建时间倒序，支持状态与订单号/外部订单号搜索（不按 buyer 明文反查）。"""
    _require_order_read(principal)
    stmt = select(Order).where(Order.workspace_id == principal.workspace_id)
    if status:
        stmt = stmt.where(Order.status == status.strip())
    stmt = stmt.order_by(Order.created_at.desc(), Order.id).limit(max(1, min(limit, 200)))
    orders = session.scalars(stmt).all()
    keyword = (q or "").strip().lower()
    if keyword:
        orders = [
            order
            for order in orders
            if keyword in str(order.id).lower() or keyword in order.external_order_id.lower()
        ]
    if not orders:
        return []
    order_ids = [order.id for order in orders]
    entitlements = session.scalars(
        select(Entitlement).where(
            Entitlement.workspace_id == principal.workspace_id,
            Entitlement.order_id.in_(order_ids),
        )
    ).all()
    ent_by_order: dict[uuid.UUID, list[Entitlement]] = {}
    for ent in entitlements:
        ent_by_order.setdefault(ent.order_id, []).append(ent)
    return [
        {
            "order_id": str(order.id),
            "external_order_id": order.external_order_id,
            "channel": order.channel,
            "merchant_id": order.merchant_id,
            "status": order.status,
            "delivery_status": order.delivery_status,
            "amount_fen": order.amount_fen,
            "currency": order.currency,
            "product_version_id": str(order.product_version_id),
            "buyer_id": mask_buyer_id(order.buyer_id),
            "entitlement_count": len(ent_by_order.get(order.id, [])),
            "active_entitlement_count": sum(
                1 for ent in ent_by_order.get(order.id, []) if ent.status == "active"
            ),
            "created_at": order.created_at.isoformat() if order.created_at else None,
        }
        for order in orders
    ]

def revoke_order_entitlements(
    session: Session, *, order: Order, actor_id: uuid.UUID | None, trace_id: str
) -> list[str]:
    """撤销订单下全部有效权益，并逐条写审计。"""
    now = utcnow()
    entitlements = session.scalars(
        select(Entitlement).where(
            Entitlement.order_id == order.id,
            Entitlement.workspace_id == order.workspace_id,
        )
    ).all()
    revoked: list[str] = []
    for entitlement in entitlements:
        if entitlement.status != "active":
            continue
        entitlement.status = "revoked"
        entitlement.revoked_at = now
        revoked.append(str(entitlement.id))
        AuditRepository(session).add(
            workspace_id=order.workspace_id,
            actor_id=actor_id,
            action="entitlement.revoked",
            object_type="entitlement",
            object_id=str(entitlement.id),
            before_state={"status": "active"},
            after_state={
                "status": "revoked",
                "order_id": str(order.id),
                "revoked_at": now.isoformat(),
            },
            trace_id=trace_id,
        )
    return revoked


def cancel_pending_deliveries(session: Session, *, order: Order) -> int:
    """取消尚未完成的待交付记录（本版不产生 pending 交付，保留兜底）。"""
    result = session.execute(
        update(Delivery)
        .where(
            Delivery.order_id == order.id,
            Delivery.workspace_id == order.workspace_id,
            Delivery.status == "pending",
        )
        .values(status="cancelled")
    )
    return result.rowcount or 0


def refund_order(
    session: Session,
    principal: Principal,
    *,
    order_id: uuid.UUID,
    reason: str,
    idempotency_key: str | None,
    request_hash: str,
    trace_id: str,
) -> tuple[int, dict]:
    """财务确认退款：订单置 refunded 并撤销权益；不改金额、不写支付事件。"""
    principal.require(Permission.REFUND_CONFIRM)
    reason = reason.strip()
    if not reason:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "退款原因不能为空")

    def operation() -> tuple[int, dict]:
        order = session.scalar(
            select(Order)
            .where(Order.id == order_id, Order.workspace_id == principal.workspace_id)
            .with_for_update()
        )
        if order is None:
            raise not_found("订单不存在或不在当前工作空间")
        if order.status == "refunded":
            return 200, {
                "order_id": str(order.id),
                "status": order.status,
                "already_refunded": True,
                "reason": reason,
            }
        before = {"status": order.status}
        order.status = "refunded"
        revoked = revoke_order_entitlements(
            session, order=order, actor_id=principal.user_id, trace_id=trace_id
        )
        cancelled = cancel_pending_deliveries(session, order=order)
        AuditRepository(session).add(
            workspace_id=principal.workspace_id,
            actor_id=principal.user_id,
            action="order.refunded",
            object_type="order",
            object_id=str(order.id),
            before_state=before,
            after_state={
                "status": order.status,
                "reason": reason,
                "source": "manual_refund",
                "revoked_entitlement_ids": revoked,
                "cancelled_deliveries": cancelled,
            },
            trace_id=trace_id,
        )
        session.flush()
        return 200, {
            "order_id": str(order.id),
            "status": order.status,
            "already_refunded": False,
            "reason": reason,
            "revoked_entitlement_ids": revoked,
        }

    return execute_idempotent(
        session,
        workspace_id=principal.workspace_id,
        route=f"POST /api/v1/orders/{order_id}/refund",
        key=idempotency_key,
        request_hash=request_hash,
        operation=operation,
    )
