"""指标导入与真实转化汇总：按 (workspace, work_id, window, source) upsert。

- T14：同一作品、窗口与来源重复导入只保留一行并更新 visitors/orders/captured_at。
- 汇总只统计非 test 来源；某窗口仅有 test 数据时 orders 为 0 且标注 only_test_data。
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from siyu_domain.errors import AppError, ErrorCode, forbidden
from siyu_domain.roles import Permission
from siyu_persistence.models import Metric
from siyu_persistence.repositories import AuditRepository, utcnow

from .idempotency import execute_idempotent
from .identity import Principal

WINDOW_ORDER = ("24h", "72h", "7d")
METRIC_SOURCES = ("channel", "manual", "test")
TEST_SOURCE = "test"


def _metric_payload(metric: Metric, *, upserted: bool) -> dict:
    return {
        "metric_id": str(metric.id),
        "work_id": metric.work_id,
        "window": metric.window_key,
        "source": metric.source,
        "visitors": metric.visitors,
        "orders": metric.orders,
        "upserted": upserted,
    }


def record_metric(
    session: Session,
    principal: Principal,
    *,
    work_id: str,
    window: str,
    visitors: int,
    orders: int,
    source: str,
    idempotency_key: str | None,
    request_hash: str,
    trace_id: str,
    route: str,
) -> tuple[int, dict]:
    principal.require(Permission.DRAFT_EDIT)
    work_id = (work_id or "").strip()
    if not work_id or len(work_id) > 120:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "work_id 不能为空且不超过 120 字符")
    if window not in WINDOW_ORDER:
        raise AppError(
            422, ErrorCode.VALIDATION_FAILED, f"window 必须是 {sorted(WINDOW_ORDER)} 之一"
        )
    if source not in METRIC_SOURCES:
        raise AppError(
            422, ErrorCode.VALIDATION_FAILED, f"source 必须是 {sorted(METRIC_SOURCES)} 之一"
        )
    if isinstance(visitors, bool) or not isinstance(visitors, int) or visitors < 0:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "visitors 必须是非负整数")
    if isinstance(orders, bool) or not isinstance(orders, int) or orders < 0:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "orders 必须是非负整数")

    def operation() -> tuple[int, dict]:
        existing = session.scalar(
            select(Metric).where(
                Metric.workspace_id == principal.workspace_id,
                Metric.work_id == work_id,
                Metric.window_key == window,
                Metric.source == source,
            )
        )
        now = utcnow()
        test_excluded = source != TEST_SOURCE
        if existing is None:
            metric = Metric(
                id=uuid.uuid4(),
                workspace_id=principal.workspace_id,
                work_id=work_id,
                window_key=window,
                source=source,
                visitors=visitors,
                orders=orders,
                test_orders_excluded=test_excluded,
                captured_at=now,
            )
            session.add(metric)
            session.flush()
            upserted = False
            status = 201
            before: dict = {}
        else:
            before = {
                "visitors": existing.visitors,
                "orders": existing.orders,
                "captured_at": (
                    existing.captured_at.isoformat() if existing.captured_at else None
                ),
            }
            existing.visitors = visitors
            existing.orders = orders
            existing.captured_at = now
            existing.test_orders_excluded = test_excluded
            session.flush()
            metric = existing
            upserted = True
            status = 200
        AuditRepository(session).add(
            workspace_id=principal.workspace_id,
            actor_id=principal.user_id,
            action="metric.imported",
            object_type="metric",
            object_id=str(metric.id),
            before_state=before,
            after_state={
                "work_id": work_id,
                "window": window,
                "source": source,
                "visitors": visitors,
                "orders": orders,
                "captured_at": now.isoformat(),
            },
            trace_id=trace_id,
        )
        session.flush()
        return status, _metric_payload(metric, upserted=upserted)

    return execute_idempotent(
        session,
        workspace_id=principal.workspace_id,
        route=route,
        key=idempotency_key,
        request_hash=request_hash,
        operation=operation,
    )


def metrics_summary(session: Session, principal: Principal, *, work_id: str) -> dict:
    """按窗口汇总真实指标（source != test）；只有测试数据的窗口 orders=0 且 only_test_data=True。"""
    if not (
        principal.can(Permission.DRAFT_EDIT) or principal.can(Permission.RECONCILIATION_READ)
    ):
        raise forbidden("当前角色无权查看指标汇总")
    work_id = (work_id or "").strip()
    if not work_id or len(work_id) > 120:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "work_id 不能为空且不超过 120 字符")
    rows = session.scalars(
        select(Metric).where(
            Metric.workspace_id == principal.workspace_id,
            Metric.work_id == work_id,
        )
    ).all()
    grouped: dict[str, list[Metric]] = {}
    for row in rows:
        grouped.setdefault(row.window_key, []).append(row)

    windows: list[dict] = []
    for window in WINDOW_ORDER:
        entries = grouped.get(window)
        if not entries:
            continue
        real = [m for m in entries if m.source != TEST_SOURCE]
        test_rows = [m for m in entries if m.source == TEST_SOURCE]
        if real:
            visitors = sum(m.visitors for m in real)
            orders = sum(m.orders for m in real)
            only_test_data = False
        else:
            visitors = 0
            orders = 0
            only_test_data = True
        windows.append(
            {
                "window": window,
                "visitors": visitors,
                "orders": orders,
                "only_test_data": only_test_data,
                "real_sources": sorted({m.source for m in real}),
                "test_rows_excluded": len(test_rows),
            }
        )
    return {
        "work_id": work_id,
        "windows": windows,
        "by_window": {entry["window"]: entry for entry in windows},
    }
