"""内容审核用例：草稿预览、批准/驳回（T05 并发保护）与修订（版本递增、旧审批失效）。

- 审核批准/驳回需要 REVIEW_APPROVE（reviewer）；编辑/修订需要 DRAFT_EDIT（operator）。
- 所有查询带 workspace_id，跨空间返回 404。
- 条件 UPDATE 影响 0 行返回 409 version_conflict；同一草稿同一修订只允许一次评审。
"""

from __future__ import annotations

import copy
import uuid

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from siyu_domain.errors import AppError, ErrorCode, forbidden, not_found, version_conflict
from siyu_domain.roles import Permission
from siyu_persistence.models import Draft, Review
from siyu_persistence.repositories import AuditRepository

from .idempotency import execute_idempotent
from .identity import Principal
from .pipeline import canonical_hash

DECISIONS = ("approve", "reject")
PATCHABLE_FIELDS = ("titles", "body", "slides", "tags")
FORBIDDEN_PATCH_FIELDS = ("claims", "review")


def _draft_dict(draft: Draft) -> dict:
    return {
        "draft_id": str(draft.id),
        "run_id": str(draft.run_id),
        "product_version_id": str(draft.product_version_id),
        "revision": draft.revision,
        "status": draft.status,
        "approved_revision": draft.approved_revision,
        "content_hash": draft.content_hash,
        "warnings": draft.warnings,
        "content": draft.content,
        "created_at": draft.created_at.isoformat() if draft.created_at else None,
    }


def _draft_summary(draft: Draft) -> dict:
    """列表用摘要：不返回整份 content，只带首标题与告警，避免队列接口过重。"""
    content = draft.content or {}
    titles = content.get("titles") or []
    return {
        "draft_id": str(draft.id),
        "run_id": str(draft.run_id),
        "product_version_id": str(draft.product_version_id),
        "revision": draft.revision,
        "status": draft.status,
        "approved_revision": draft.approved_revision,
        "title": str(titles[0]) if titles else "",
        "warnings": draft.warnings or [],
        "created_at": draft.created_at.isoformat() if draft.created_at else None,
    }


def _load_draft(session: Session, principal: Principal, draft_id: uuid.UUID) -> Draft:
    draft = session.scalar(
        select(Draft).where(Draft.id == draft_id, Draft.workspace_id == principal.workspace_id)
    )
    if draft is None:
        raise not_found("草稿不存在或不在当前工作空间")
    return draft


def _validate_content_patch(patch: object) -> dict:
    if not isinstance(patch, dict):
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "content 必须是对象")
    if not patch:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "content 至少包含一个可修订字段")
    forbidden_keys = sorted(k for k in patch if k in FORBIDDEN_PATCH_FIELDS)
    if forbidden_keys:
        raise AppError(
            422,
            ErrorCode.VALIDATION_FAILED,
            "claims 与 review 不允许通过修订修改",
            details={"fields": forbidden_keys},
        )
    unknown = sorted(k for k in patch if k not in PATCHABLE_FIELDS)
    if unknown:
        raise AppError(
            422,
            ErrorCode.VALIDATION_FAILED,
            "存在不支持的修订字段",
            details={"fields": unknown},
        )

    cleaned: dict = {}
    if "titles" in patch:
        titles = patch["titles"]
        if not isinstance(titles, list) or not 1 <= len(titles) <= 5:
            raise AppError(422, ErrorCode.VALIDATION_FAILED, "titles 必须是 1–5 个非空字符串")
        if any(not isinstance(t, str) or not t.strip() for t in titles):
            raise AppError(422, ErrorCode.VALIDATION_FAILED, "titles 必须是 1–5 个非空字符串")
        cleaned["titles"] = list(titles)
    if "body" in patch:
        body = patch["body"]
        if not isinstance(body, str):
            raise AppError(422, ErrorCode.VALIDATION_FAILED, "body 必须是字符串")
        cleaned["body"] = body
    if "tags" in patch:
        tags = patch["tags"]
        if not isinstance(tags, list) or any(not isinstance(t, str) for t in tags):
            raise AppError(422, ErrorCode.VALIDATION_FAILED, "tags 必须是字符串列表")
        cleaned["tags"] = list(tags)
    if "slides" in patch:
        slides = patch["slides"]
        if not isinstance(slides, list) or len(slides) != 4:
            raise AppError(422, ErrorCode.VALIDATION_FAILED, "slides 必须是 4 页（index 1..4）")
        normalized: dict[int, dict] = {}
        for slide in slides:
            if not isinstance(slide, dict):
                raise AppError(422, ErrorCode.VALIDATION_FAILED, "slides 每项必须是对象")
            if set(slide.keys()) - {"index", "heading", "text"}:
                raise AppError(
                    422, ErrorCode.VALIDATION_FAILED, "slides 只允许 index/heading/text 字段"
                )
            idx = slide.get("index")
            heading = slide.get("heading")
            text = slide.get("text")
            if isinstance(idx, bool) or not isinstance(idx, int) or not 1 <= idx <= 4:
                raise AppError(422, ErrorCode.VALIDATION_FAILED, "slides index 必须是 1..4")
            if not isinstance(heading, str) or not isinstance(text, str):
                raise AppError(422, ErrorCode.VALIDATION_FAILED, "slides heading/text 必须是字符串")
            if idx in normalized:
                raise AppError(422, ErrorCode.VALIDATION_FAILED, "slides index 不能重复")
            normalized[idx] = {"index": idx, "heading": heading, "text": text}
        if set(normalized.keys()) != {1, 2, 3, 4}:
            raise AppError(422, ErrorCode.VALIDATION_FAILED, "slides 必须覆盖 index 1..4")
        cleaned["slides"] = [normalized[i] for i in range(1, 5)]
    return cleaned


def get_draft(session: Session, principal: Principal, draft_id: uuid.UUID) -> dict:
    """操作员或审核人均可查看草稿；其他角色 403。"""
    if not (principal.can(Permission.DRAFT_EDIT) or principal.can(Permission.REVIEW_APPROVE)):
        raise forbidden("当前角色无权查看草稿")
    draft = _load_draft(session, principal, draft_id)
    return _draft_dict(draft)


def list_drafts(session: Session, principal: Principal) -> list[dict]:
    """待审队列：工作空间内全部草稿按创建时间倒序；操作员或审核人可见，其他角色 403。"""
    if not (principal.can(Permission.DRAFT_EDIT) or principal.can(Permission.REVIEW_APPROVE)):
        raise forbidden("当前角色无权查看草稿")
    drafts = session.scalars(
        select(Draft)
        .where(Draft.workspace_id == principal.workspace_id)
        .order_by(Draft.created_at.desc(), Draft.id)
    ).all()
    return [_draft_summary(draft) for draft in drafts]


def review_draft(
    session: Session,
    principal: Principal,
    *,
    draft_id: uuid.UUID,
    revision: int,
    decision: str,
    reason: str,
    idempotency_key: str | None,
    request_hash: str,
    trace_id: str,
    route: str,
) -> tuple[int, dict]:
    principal.require(Permission.REVIEW_APPROVE)
    if decision not in DECISIONS:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "decision 只能是 approve 或 reject")
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "revision 必须是正整数")
    reason = (reason or "").strip()
    if decision == "reject" and not reason:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "驳回必须填写原因")
    draft = _load_draft(session, principal, draft_id)

    def operation() -> tuple[int, dict]:
        existing = session.scalar(
            select(Review).where(Review.draft_id == draft.id, Review.revision == revision)
        )
        if existing is not None:
            raise AppError(409, "review_already_exists", "该修订已评审，不能重复评审")
        before = {
            "status": draft.status,
            "revision": draft.revision,
            "approved_revision": draft.approved_revision,
            "content_hash": draft.content_hash,
        }
        new_status = "approved" if decision == "approve" else "rejected"
        new_approved = revision if decision == "approve" else None
        result = session.execute(
            update(Draft)
            .where(
                Draft.id == draft.id,
                Draft.workspace_id == principal.workspace_id,
                Draft.revision == revision,
                Draft.status == "draft",
            )
            .values(status=new_status, approved_revision=new_approved)
            .execution_options(synchronize_session=False)
        )
        if (result.rowcount or 0) == 0:
            raise version_conflict("草稿修订已变更或已不在待审状态，请刷新后重试")
        review = Review(
            id=uuid.uuid4(),
            workspace_id=principal.workspace_id,
            draft_id=draft.id,
            revision=revision,
            decision=decision,
            reviewer_id=principal.user_id,
            reason=reason,
        )
        session.add(review)
        session.flush()
        session.refresh(draft)
        AuditRepository(session).add(
            workspace_id=principal.workspace_id,
            actor_id=principal.user_id,
            action="draft.approved" if decision == "approve" else "draft.rejected",
            object_type="draft",
            object_id=str(draft.id),
            before_state=before,
            after_state={
                "status": draft.status,
                "revision": draft.revision,
                "approved_revision": draft.approved_revision,
                "decision": decision,
                "reason": reason,
            },
            trace_id=trace_id,
        )
        return 200, {
            "review_id": str(review.id),
            "draft_id": str(draft.id),
            "revision": review.revision,
            "decision": review.decision,
            "status": draft.status,
            "approved_revision": draft.approved_revision,
            "reason": review.reason,
        }

    return execute_idempotent(
        session,
        workspace_id=principal.workspace_id,
        route=route,
        key=idempotency_key,
        request_hash=request_hash,
        operation=operation,
    )


def revise_draft(
    session: Session,
    principal: Principal,
    *,
    draft_id: uuid.UUID,
    revision: int,
    content_patch: dict,
    idempotency_key: str | None,
    request_hash: str,
    trace_id: str,
    route: str,
) -> tuple[int, dict]:
    principal.require(Permission.DRAFT_EDIT)
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
        raise AppError(422, ErrorCode.VALIDATION_FAILED, "revision 必须是正整数")
    patch = _validate_content_patch(content_patch)
    draft = _load_draft(session, principal, draft_id)

    def operation() -> tuple[int, dict]:
        before = {
            "revision": draft.revision,
            "status": draft.status,
            "approved_revision": draft.approved_revision,
            "content_hash": draft.content_hash,
        }
        new_content = copy.deepcopy(dict(draft.content or {}))
        for key, value in patch.items():
            new_content[key] = copy.deepcopy(value)
        new_content.setdefault("claims", [])
        new_content.setdefault("review", {})
        new_hash = canonical_hash(new_content)
        new_revision = draft.revision + 1
        result = session.execute(
            update(Draft)
            .where(
                Draft.id == draft.id,
                Draft.workspace_id == principal.workspace_id,
                Draft.revision == revision,
            )
            .values(
                revision=new_revision,
                content=new_content,
                content_hash=new_hash,
                status="draft",
                approved_revision=None,
            )
            .execution_options(synchronize_session=False)
        )
        if (result.rowcount or 0) == 0:
            raise version_conflict("草稿修订已变更，请刷新后重试")
        session.refresh(draft)
        AuditRepository(session).add(
            workspace_id=principal.workspace_id,
            actor_id=principal.user_id,
            action="draft.revised",
            object_type="draft",
            object_id=str(draft.id),
            before_state=before,
            after_state={
                "revision": draft.revision,
                "status": draft.status,
                "approved_revision": draft.approved_revision,
                "content_hash": draft.content_hash,
                "changed_fields": sorted(patch.keys()),
            },
            trace_id=trace_id,
        )
        return 200, _draft_dict(draft)

    return execute_idempotent(
        session,
        workspace_id=principal.workspace_id,
        route=route,
        key=idempotency_key,
        request_hash=request_hash,
        operation=operation,
    )
