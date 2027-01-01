"""生成任务用例：创建（幂等 + 输入去重）、查询进度与草稿。"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from siyu_adapters.model import PROMPT_VERSION
from siyu_domain.errors import AppError, ErrorCode, forbidden, not_found
from siyu_domain.roles import Permission
from siyu_persistence.models import Draft, Job, ProductVersion, Run, Step
from siyu_persistence.repositories import AuditRepository, utcnow

from .idempotency import execute_idempotent
from .identity import Principal
from .pipeline import canonical_hash

ALLOWED_MODES = {"dry_run"}
DEFAULT_BUDGET_FEN = 200


def _run_dict(run: Run) -> dict:
    return {
        "run_id": str(run.id),
        "status": run.status,
        "current_step": run.current_step,
        "draft_id": str(run.draft_id) if run.draft_id else None,
        "product_version_id": str(run.product_version_id),
        "audience": run.audience,
        "channel": run.channel,
        "mode": run.mode,
        "cost_fen": run.cost_fen,
        "budget_fen": run.budget_fen,
        "trace_id": run.trace_id,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "updated_at": run.updated_at.isoformat() if run.updated_at else None,
        "error": (
            {
                "code": run.error_code,
                "message": run.error_message,
                "recoverable": run.recoverable,
            }
            if run.error_code
            else None
        ),
    }

def create_run(
    session: Session,
    principal: Principal,
    *,
    product_version_id: uuid.UUID,
    audience: str,
    channel: str,
    mode: str,
    idempotency_key: str | None,
    request_hash: str,
    trace_id: str,
) -> tuple[int, dict]:
    principal.require(Permission.DRAFT_EDIT)
    audience = audience.strip()
    channel = channel.strip()
    if not audience or not channel:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "受众与渠道不能为空")
    if mode not in ALLOWED_MODES:
        raise AppError(422, "unsupported_mode", f"首版只允许 {sorted(ALLOWED_MODES)}")

    version = session.scalar(
        select(ProductVersion).where(
            ProductVersion.id == product_version_id,
            ProductVersion.workspace_id == principal.workspace_id,
        )
    )
    if version is None:
        raise not_found("商品版本不存在或不在当前工作空间")

    input_hash = canonical_hash(
        {
            "product_version": str(version.id),
            "file_hash": version.file_hash,
            "audience": audience,
            "channel": channel,
            "mode": mode,
            "prompt_version": PROMPT_VERSION,
        }
    )

    def operation() -> tuple[int, dict]:
        existing = session.scalar(
            select(Run).where(
                Run.workspace_id == principal.workspace_id,
                Run.input_hash == input_hash,
                Run.status.in_(("queued", "running", "succeeded")),
            )
        )
        if existing is not None:
            # 输入摘要相同：复用已有产物，避免重复付费
            return 200, {**_run_dict(existing), "deduplicated": True}

        run = Run(
            id=uuid.uuid4(),
            workspace_id=principal.workspace_id,
            trace_id=trace_id,
            product_version_id=version.id,
            audience=audience,
            channel=channel,
            mode=mode,
            input_hash=input_hash,
            status="queued",
            budget_fen=DEFAULT_BUDGET_FEN,
            cost_fen=0,
            created_by=principal.user_id,
        )
        session.add(run)
        session.flush()
        session.add(
            Job(
                id=uuid.uuid4(),
                workspace_id=principal.workspace_id,
                run_id=run.id,
                status="queued",
                next_attempt_at=utcnow(),
            )
        )
        AuditRepository(session).add(
            workspace_id=principal.workspace_id,
            actor_id=principal.user_id,
            action="run.created",
            object_type="run",
            object_id=str(run.id),
            before_state={},
            after_state={
                "product_version_id": str(version.id),
                "audience": audience,
                "channel": channel,
                "mode": mode,
            },
            trace_id=trace_id,
        )
        session.flush()
        return 202, {**_run_dict(run), "deduplicated": False}

    return execute_idempotent(
        session,
        workspace_id=principal.workspace_id,
        route="POST /api/v1/runs",
        key=idempotency_key,
        request_hash=request_hash,
        operation=operation,
    )


def get_run(session: Session, principal: Principal, run_id: uuid.UUID) -> dict:
    principal.require(Permission.DRAFT_EDIT)
    run = session.scalar(
        select(Run).where(Run.id == run_id, Run.workspace_id == principal.workspace_id)
    )
    if run is None:
        raise not_found("任务不存在")
    steps = session.scalars(
        select(Step).where(Step.run_id == run.id).order_by(Step.started_at, Step.name, Step.attempt)
    ).all()
    job = session.scalar(select(Job).where(Job.run_id == run.id).order_by(Job.created_at.desc()).limit(1))
    return {
        **_run_dict(run),
        "attempt_count": job.attempts if job else 0,
        "steps": [
            {
                "name": s.name,
                "attempt": s.attempt,
                "status": s.status,
                "prompt_version": s.prompt_version,
                "model": s.model,
                "cost_fen": s.cost_fen,
                "error_code": s.error_code,
                "output_hash": s.output_hash,
            }
            for s in steps
        ],
    }


def get_draft(session: Session, principal: Principal, run_id: uuid.UUID) -> dict:
    principal.require(Permission.DRAFT_EDIT)
    run = session.scalar(
        select(Run).where(Run.id == run_id, Run.workspace_id == principal.workspace_id)
    )
    if run is None:
        raise not_found("任务不存在")
    if run.draft_id is None:
        raise not_found("任务尚未产出草稿")
    draft = session.scalar(
        select(Draft).where(Draft.id == run.draft_id, Draft.workspace_id == principal.workspace_id)
    )
    if draft is None:
        raise not_found("草稿不存在")
    return {
        "draft_id": str(draft.id),
        "run_id": str(run.id),
        "revision": draft.revision,
        "status": draft.status,
        "content_hash": draft.content_hash,
        "warnings": draft.warnings,
        "content": draft.content,
    }


def list_runs(
    session: Session,
    principal: Principal,
    *,
    status: str | None = None,
    limit: int = 50,
) -> list[dict]:
    """任务队列列表：运营、审核人或管理员可见本工作空间任务（按创建时间倒序）。"""
    if not (
        principal.can(Permission.DRAFT_EDIT)
        or principal.can(Permission.REVIEW_APPROVE)
        or principal.can(Permission.AUDIT_READ)
    ):
        raise forbidden("当前角色无权查看生成任务")
    stmt = select(Run).where(Run.workspace_id == principal.workspace_id)
    if status:
        stmt = stmt.where(Run.status == status.strip())
    stmt = stmt.order_by(Run.created_at.desc(), Run.id).limit(max(1, min(limit, 200)))
    runs = session.scalars(stmt).all()
    return [_run_dict(run) for run in runs]
