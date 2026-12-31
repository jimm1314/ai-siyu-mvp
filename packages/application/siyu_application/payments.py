"""M05 支付事件用例：事件去重（T07）、金额校验（T08）、退款与乱序重放（T10）。

同一订单的支付事件通过 SELECT ... FOR UPDATE 串行化；事件唯一键
(workspace_id, channel, merchant_id, event_id) 兜底并发去重。
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from siyu_domain.errors import AppError, ErrorCode, not_found
from siyu_persistence.models import Entitlement, Order, OrderItem, PaymentEvent
from siyu_persistence.repositories import AuditRepository, utcnow

from .delivery import attempt_delivery, get_or_create_entitlement, latest_delivery
from .idempotency import execute_idempotent
from .identity import Principal
from .orders import cancel_pending_deliveries, revoke_order_entitlements

EVENT_TYPES = ("paid", "refunded")


def _find_event(
    session: Session,
    *,
    workspace_id: uuid.UUID,
    channel: str,
    merchant_id: str,
    event_id: str,
) -> PaymentEvent | None:
    return session.scalar(
        select(PaymentEvent).where(
            PaymentEvent.workspace_id == workspace_id,
            PaymentEvent.channel == channel,
            PaymentEvent.merchant_id == merchant_id,
            PaymentEvent.event_id == event_id,
        )
    )


def _audit_order(
    session: Session,
    order: Order,
    *,
    action: str,
    before: dict,
    after: dict,
    actor_id: uuid.UUID | None,
    trace_id: str,
) -> None:
    AuditRepository(session).add(
        workspace_id=order.workspace_id,
        actor_id=actor_id,
        action=action,
        object_type="order",
        object_id=str(order.id),
        before_state=before,
        after_state=after,
        trace_id=trace_id,
    )


def _record_event(
    session: Session,
    order: Order,
    *,
    event_id: str,
    event_type: str,
    amount_fen: int,
    currency: str,
    result: str,
    actor_id: uuid.UUID | None,
    trace_id: str,
) -> PaymentEvent:
    event = PaymentEvent(
        id=uuid.uuid4(),
        workspace_id=order.workspace_id,
        order_id=order.id,
        channel=order.channel,
        merchant_id=order.merchant_id,
        event_id=event_id,
        type=event_type,
        amount_fen=amount_fen,
        currency=currency,
        result=result,
    )
    session.add(event)
    AuditRepository(session).add(
        workspace_id=order.workspace_id,
        actor_id=actor_id,
        action="payment_event.processed",
        object_type="payment_event",
        object_id=str(event.id),
        before_state={},
        after_state={
            "order_id": str(order.id),
            "event_id": event_id,
            "type": event_type,
            "amount_fen": amount_fen,
            "currency": currency,
            "result": result,
        },
        trace_id=trace_id,
    )
    return event


def _event_payload(session: Session, event: PaymentEvent, *, deduplicated: bool) -> dict:
    order = session.scalar(
        select(Order).where(
            Order.id == event.order_id, Order.workspace_id == event.workspace_id
        )
    )
    payload: dict = {
        "event_id": event.event_id,
        "order_id": str(event.order_id),
        "type": event.type,
        "status": order.status if order is not None else None,
        "delivery_status": order.delivery_status if order is not None else None,
        "result": event.result,
        "deduplicated": deduplicated,
    }
    if event.result == "already_paid":
        payload["already_paid"] = True
    if order is not None and order.status == "reconciliation_required":
        payload["reconciliation_required"] = True
    if event.type == "refunded" and order is not None and order.status == "refunded":
        payload["refunded"] = True

    entitlement = session.scalar(
        select(Entitlement)
        .where(
            Entitlement.order_id == event.order_id,
            Entitlement.workspace_id == event.workspace_id,
        )
        .order_by(Entitlement.created_at)
        .limit(1)
    )
    if entitlement is not None:
        payload["entitlement_id"] = str(entitlement.id)
        payload["entitlement_status"] = entitlement.status
    delivery = latest_delivery(session, event.workspace_id, event.order_id)
    if delivery is not None:
        payload["delivery_id"] = str(delivery.id)
    return payload


def _apply_event(
    session: Session,
    storage,
    *,
    order: Order,
    order_item: OrderItem,
    event_id: str,
    amount_fen: int,
    currency: str,
    event_type: str,
    actor_id: uuid.UUID | None,
    trace_id: str,
) -> tuple[int, dict]:
    amount_matches = amount_fen == order.amount_fen
    currency_matches = currency == order.currency.upper()
    before = {"status": order.status}

    if event_type == "paid":
        if order.status == "refunded":
            # T10：退款后重放 paid 不恢复订单与权益。
            event = _record_event(
                session,
                order,
                event_id=event_id,
                event_type="paid",
                amount_fen=amount_fen,
                currency=currency,
                result="ignored_refunded",
                actor_id=actor_id,
                trace_id=trace_id,
            )
        elif order.status == "reconciliation_required":
            # 对账中的订单不自动补差、不自动发权益。
            event = _record_event(
                session,
                order,
                event_id=event_id,
                event_type="paid",
                amount_fen=amount_fen,
                currency=currency,
                result="reconciliation_required",
                actor_id=actor_id,
                trace_id=trace_id,
            )
        elif order.status == "paid":
            event = _record_event(
                session,
                order,
                event_id=event_id,
                event_type="paid",
                amount_fen=amount_fen,
                currency=currency,
                result="already_paid",
                actor_id=actor_id,
                trace_id=trace_id,
            )
        elif not amount_matches or not currency_matches:
            # T08：金额或币种不符 → 对账，不发权益、不自动补差。
            order.status = "reconciliation_required"
            event = _record_event(
                session,
                order,
                event_id=event_id,
                event_type="paid",
                amount_fen=amount_fen,
                currency=currency,
                result="amount_mismatch",
                actor_id=actor_id,
                trace_id=trace_id,
            )
            _audit_order(
                session,
                order,
                action="order.reconciliation_required",
                before=before,
                after={
                    "status": order.status,
                    "reason": "amount_mismatch",
                    "expected_amount_fen": order.amount_fen,
                    "expected_currency": order.currency,
                    "received_amount_fen": amount_fen,
                    "received_currency": currency,
                },
                actor_id=actor_id,
                trace_id=trace_id,
            )
        else:
            order.status = "paid"
            entitlement = get_or_create_entitlement(
                session, workspace_id=order.workspace_id, order=order, order_item=order_item
            )
            delivery = attempt_delivery(
                session,
                storage,
                order=order,
                entitlement=entitlement,
                actor_id=actor_id,
                trace_id=trace_id,
            )
            event = _record_event(
                session,
                order,
                event_id=event_id,
                event_type="paid",
                amount_fen=amount_fen,
                currency=currency,
                result="paid",
                actor_id=actor_id,
                trace_id=trace_id,
            )
            _audit_order(
                session,
                order,
                action="order.paid",
                before=before,
                after={
                    "status": order.status,
                    "entitlement_id": str(entitlement.id),
                    "delivery_id": str(delivery.id),
                    "delivery_status": order.delivery_status,
                },
                actor_id=actor_id,
                trace_id=trace_id,
            )
    else:
        if order.status == "refunded":
            event = _record_event(
                session,
                order,
                event_id=event_id,
                event_type="refunded",
                amount_fen=amount_fen,
                currency=currency,
                result="already_refunded",
                actor_id=actor_id,
                trace_id=trace_id,
            )
        elif not amount_matches or not currency_matches:
            # 首版只支持全额退款：部分退款/币种不符进入对账。
            order.status = "reconciliation_required"
            event = _record_event(
                session,
                order,
                event_id=event_id,
                event_type="refunded",
                amount_fen=amount_fen,
                currency=currency,
                result="amount_mismatch",
                actor_id=actor_id,
                trace_id=trace_id,
            )
            _audit_order(
                session,
                order,
                action="order.reconciliation_required",
                before=before,
                after={
                    "status": order.status,
                    "reason": "refund_amount_mismatch",
                    "expected_amount_fen": order.amount_fen,
                    "expected_currency": order.currency,
                    "received_amount_fen": amount_fen,
                    "received_currency": currency,
                },
                actor_id=actor_id,
                trace_id=trace_id,
            )
        else:
            order.status = "refunded"
            revoked = revoke_order_entitlements(
                session, order=order, actor_id=actor_id, trace_id=trace_id
            )
            cancelled = cancel_pending_deliveries(session, order=order)
            event = _record_event(
                session,
                order,
                event_id=event_id,
                event_type="refunded",
                amount_fen=amount_fen,
                currency=currency,
                result="refunded",
                actor_id=actor_id,
                trace_id=trace_id,
            )
            _audit_order(
                session,
                order,
                action="order.refunded",
                before=before,
                after={
                    "status": order.status,
                    "source": "payment_event",
                    "revoked_entitlement_ids": revoked,
                    "cancelled_deliveries": cancelled,
                },
                actor_id=actor_id,
                trace_id=trace_id,
            )

    session.flush()
    return 200, _event_payload(session, event, deduplicated=False)


def process_test_payment(
    session: Session,
    storage,
    principal: Principal,
    *,
    event_id: str,
    order_id: uuid.UUID,
    amount_fen: int,
    currency: str,
    event_type: str,
    idempotency_key: str | None,
    request_hash: str,
    trace_id: str,
) -> tuple[int, dict]:
    """处理模拟支付事件：去重键 (workspace, channel, merchant, event_id)。"""
    event_id = event_id.strip()
    currency = (currency or "").strip().upper()
    if not event_id:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "event_id 不能为空")
    if event_type not in EVENT_TYPES:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "事件类型只支持 paid/refunded")
    if amount_fen < 0:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "金额不能为负")
    if len(currency) != 3:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "币种必须是 3 位代码")

    def operation() -> tuple[int, dict]:
        # 行锁串行化同一订单的并发事件，保证 T07 并发重复通知只处理一次。
        order = session.scalar(
            select(Order)
            .where(Order.id == order_id, Order.workspace_id == principal.workspace_id)
            .with_for_update()
        )
        if order is None:
            raise not_found("订单不存在或不在当前工作空间")
        existing = _find_event(
            session,
            workspace_id=order.workspace_id,
            channel=order.channel,
            merchant_id=order.merchant_id,
            event_id=event_id,
        )
        if existing is not None:
            return 200, _event_payload(session, existing, deduplicated=True)

        order_item = session.scalar(
            select(OrderItem)
            .where(
                OrderItem.order_id == order.id, OrderItem.workspace_id == order.workspace_id
            )
            .order_by(OrderItem.id)
            .limit(1)
        )
        if order_item is None:
            raise AppError(422, ErrorCode.VALIDATION_FAILED, "订单缺少明细")

        channel = order.channel
        merchant_id = order.merchant_id
        try:
            return _apply_event(
                session,
                storage,
                order=order,
                order_item=order_item,
                event_id=event_id,
                amount_fen=amount_fen,
                currency=currency,
                event_type=event_type,
                actor_id=principal.user_id,
                trace_id=trace_id,
            )
        except IntegrityError:
            # 不同订单共用同一事件号等极端并发：唯一约束兜底，回滚后返回已有结果。
            session.rollback()
            existing = session.scalar(
                select(PaymentEvent).where(
                    PaymentEvent.workspace_id == principal.workspace_id,
                    PaymentEvent.channel == channel,
                    PaymentEvent.merchant_id == merchant_id,
                    PaymentEvent.event_id == event_id,
                )
            )
            if existing is None:
                raise
            return 200, _event_payload(session, existing, deduplicated=True)

    return execute_idempotent(
        session,
        workspace_id=principal.workspace_id,
        route="POST /api/v1/test/payments",
        key=idempotency_key,
        request_hash=request_hash,
        operation=operation,
    )
