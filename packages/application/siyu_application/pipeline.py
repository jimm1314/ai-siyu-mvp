"""生成任务流水线与任务租约（飞书 01.2 决策 A、01.3 可靠性、03.1 四角色、10.4）。

- 领取：单事务 SELECT ... FOR UPDATE SKIP LOCKED，写入 worker_id、lease_version、lease_until 后提交。
- 执行：模型调用不持有数据库锁；每一步单独提交，失败按步骤重试（10 秒 / 60 秒，第三次 failed）。
- 写回：只允许当前租约版本 + 未过期时写回；租约丢失立即丢弃迟到结果（T11）。
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from siyu_adapters.model import (
    PROMPT_VERSION,
    GenerationInput,
    SourceDoc,
    SourcePage,
    TransientModelError,
    validate_output,
)
from siyu_persistence.models import (
    Asset,
    AssetPage,
    Draft,
    Job,
    ProductAsset,
    ProductVersion,
    Run,
    Step,
)

STEP_ORDER = ("research", "content", "review")
LEASE_SECONDS = 90
RETRY_DELAYS_SECONDS = (10, 60)
MAX_ATTEMPTS = 3


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def canonical_hash(payload: object) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass
class JobLease:
    job_id: uuid.UUID
    run_id: uuid.UUID
    lease_version: int
    attempts: int


def claim_job(session: Session, worker_id: str, *, now: datetime | None = None, lease_seconds: int = LEASE_SECONDS) -> JobLease | None:
    now = now or utcnow()
    job_id = session.execute(
        text(
            """
            SELECT id FROM jobs
            WHERE status IN ('queued','retry_wait') AND next_attempt_at <= :now
            ORDER BY next_attempt_at, id
            FOR UPDATE SKIP LOCKED
            LIMIT 1
            """
        ),
        {"now": now},
    ).scalar_one_or_none()
    if job_id is None:
        session.rollback()
        return None
    job = session.get(Job, job_id)
    job.status = "running"
    job.worker_id = worker_id
    job.lease_version = job.lease_version + 1
    job.lease_until = now + timedelta(seconds=lease_seconds)
    job.attempts = job.attempts + 1
    session.commit()
    return JobLease(job_id=job.id, run_id=job.run_id, lease_version=job.lease_version, attempts=job.attempts)


def reclaim_expired(session: Session, *, now: datetime | None = None) -> int:
    """回收租约过期的任务：可重试的回 retry_wait，超过最大次数的置 failed。"""
    now = now or utcnow()
    expired = session.scalars(
        select(Job).where(Job.status == "running", Job.lease_until < now)
    ).all()
    count = 0
    for job in expired:
        job.lease_until = None
        if job.attempts >= MAX_ATTEMPTS:
            job.status = "failed"
            job.last_error = "lease_expired_max_attempts"
        else:
            job.status = "retry_wait"
            job.next_attempt_at = now
        count += 1
    if count:
        session.commit()
    return count


def _lease_ok(session: Session, job_id: uuid.UUID, lease_version: int, now: datetime) -> Job | None:
    job = session.get(Job, job_id)
    if job is None or job.status != "running" or job.lease_version != lease_version:
        return None
    if job.lease_until is None or job.lease_until <= now:
        return None
    return job


def renew_lease(session: Session, job_id: uuid.UUID, lease_version: int, *, now: datetime | None = None) -> bool:
    now = now or utcnow()
    job = _lease_ok(session, job_id, lease_version, now)
    if job is None:
        return False
    job.lease_until = now + timedelta(seconds=LEASE_SECONDS)
    session.commit()
    return True


def load_sources(session: Session, run: Run) -> list[SourceDoc]:
    asset_ids = session.scalars(
        select(ProductAsset.asset_id).where(ProductAsset.product_version_id == run.product_version_id)
    ).all()
    if not asset_ids:
        return []
    assets = session.scalars(select(Asset).where(Asset.id.in_(asset_ids))).all()
    docs: list[SourceDoc] = []
    for asset in assets:
        pages = session.scalars(
            select(AssetPage).where(AssetPage.asset_id == asset.id).order_by(AssetPage.page_no)
        ).all()
        docs.append(
            SourceDoc(
                asset_id=str(asset.id),
                filename=asset.filename,
                pages=[SourcePage(p.page_no, p.text, p.is_missing) for p in pages],
            )
        )
    return docs


def _mark_run(session: Session, run: Run, *, status: str, error_code: str | None, error_message: str | None, recoverable: bool) -> None:
    run.status = status
    run.error_code = error_code
    run.error_message = error_message
    run.recoverable = recoverable


def _finish_job(session: Session, job: Job, *, status: str, error: str | None = None) -> None:
    job.status = status
    job.lease_until = None
    job.last_error = error


def _schedule_retry(session: Session, job: Job, run: Run, *, now: datetime, error: str) -> str:
    if job.attempts >= MAX_ATTEMPTS:
        _finish_job(session, job, status="failed", error=error)
        _mark_run(
            session,
            run,
            status="failed",
            error_code="model_unavailable",
            error_message=error,
            recoverable=True,
        )
        session.commit()
        return "failed"
    delay = RETRY_DELAYS_SECONDS[min(job.attempts - 1, len(RETRY_DELAYS_SECONDS) - 1)]
    job.status = "retry_wait"
    job.next_attempt_at = now + timedelta(seconds=delay)
    job.lease_until = None
    job.last_error = error
    run.status = "queued"
    run.error_code = "model_unavailable"
    run.error_message = error
    run.recoverable = True
    session.commit()
    return "retry_wait"


def execute_run(
    session_factory,
    provider,
    *,
    job_id: uuid.UUID,
    lease_version: int,
    now: datetime | None = None,
) -> str:
    now = now or utcnow()
    session = session_factory()
    try:
        job = _lease_ok(session, job_id, lease_version, now)
        if job is None:
            return "lease_lost"
        run = session.get(Run, job.run_id)
        if run is None:
            _finish_job(session, job, status="failed", error="run_missing")
            session.commit()
            return "failed"

        sources = load_sources(session, run)
        succeeded_steps = {
            step.name: step
            for step in session.scalars(
                select(Step).where(Step.run_id == run.id, Step.status == "succeeded")
            ).all()
        }
        artifacts: dict[str, dict] = {name: step.artifact for name, step in succeeded_steps.items()}

        for role in STEP_ORDER:
            if role in succeeded_steps:
                continue
            if not _lease_ok(session, job_id, lease_version, now):
                return "lease_lost"

            cost = provider.cost_fen(role)
            if run.cost_fen + cost > run.budget_fen:
                _finish_job(session, job, status="failed", error="budget_exceeded")
                _mark_run(
                    session,
                    run,
                    status="failed",
                    error_code="budget_exceeded",
                    error_message="模型费用超出项目预算上限，已暂停",
                    recoverable=False,
                )
                session.commit()
                return "failed"

            request = GenerationInput(
                role=role,
                run_id=str(run.id),
                audience=run.audience,
                channel=run.channel,
                sources=sources,
                budget_fen=run.budget_fen,
                prompt_version=PROMPT_VERSION,
                previous=artifacts.get("content") if role == "review" else None,
            )
            try:
                raw = provider.generate(request)
            except TransientModelError as exc:
                return _schedule_retry(session, job, run, now=now, error=str(exc) or "transient")

            try:
                validated = validate_output(role, raw).model_dump()
            except ValidationError:
                # 允许一次格式修复；仍失败交人工
                try:
                    repaired = provider.generate(replace(request, repair=True, previous=raw))
                    validated = validate_output(role, repaired).model_dump()
                except (ValidationError, Exception):
                    _finish_job(session, job, status="failed", error="schema_invalid")
                    _mark_run(
                        session,
                        run,
                        status="needs_manual",
                        error_code="schema_invalid",
                        error_message="结构化输出校验失败（已尝试一次格式修复）",
                        recoverable=True,
                    )
                    session.commit()
                    return "needs_manual"

            prior_attempts = session.scalar(
                select(Step.attempt).where(Step.run_id == run.id, Step.name == role).order_by(Step.attempt.desc()).limit(1)
            )
            step = Step(
                id=uuid.uuid4(),
                workspace_id=run.workspace_id,
                run_id=run.id,
                name=role,
                attempt=int(prior_attempts or 0) + 1,
                prompt_version=PROMPT_VERSION,
                model=provider.name,
                status="succeeded",
                input_hash=canonical_hash(
                    {"role": role, "audience": run.audience, "channel": run.channel, "sources": [s.asset_id for s in sources]}
                ),
                output_hash=canonical_hash(validated),
                artifact=validated,
                cost_fen=cost,
                finished_at=now,
            )
            session.add(step)
            run.cost_fen = run.cost_fen + cost
            run.current_step = role
            run.status = "running"
            artifacts[role] = validated
            session.commit()

        review = artifacts.get("review", {})
        if review.get("decision") == "block":
            _finish_job(session, job, status="failed", error="review_blocked")
            _mark_run(
                session,
                run,
                status="blocked",
                error_code="review_blocked",
                error_message="Review 命中硬性拦截项，需人工处理",
                recoverable=True,
            )
            session.commit()
            return "blocked"

        content = artifacts.get("content", {})
        warnings = list(content.get("warnings", []))
        draft_content = {
            "titles": content.get("titles", []),
            "body": content.get("body", ""),
            "slides": content.get("slides", []),
            "tags": content.get("tags", []),
            "claims": content.get("claims", []),
            "review": review,
        }
        draft = Draft(
            id=uuid.uuid4(),
            workspace_id=run.workspace_id,
            run_id=run.id,
            product_version_id=run.product_version_id,
            revision=1,
            content_hash=canonical_hash(draft_content),
            content=draft_content,
            warnings=warnings,
            status="draft",
        )
        session.add(draft)
        run.draft_id = draft.id
        _finish_job(session, job, status="succeeded")
        _mark_run(session, run, status="succeeded", error_code=None, error_message=None, recoverable=False)
        session.commit()
        return "succeeded"
    finally:
        session.close()
