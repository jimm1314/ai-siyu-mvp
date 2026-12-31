"""资料授权规则（飞书 04.1 样本 A–D、03.2 步骤 1、02.2 assets）。

授权、版本、审核、支付状态分开记录；禁止自动提升授权。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum


class Rights(StrEnum):
    DISPLAY_AND_SALES = "display_and_sales"  # 展示 + 销售
    DISPLAY_ONLY = "display_only"  # 仅展示
    REFERENCE_ONLY = "reference_only"  # 仅限参考


class RightsIssue(StrEnum):
    SALES_NOT_GRANTED = "sales_not_granted"
    RIGHTS_EXPIRED = "rights_expired"
    EVIDENCE_MISSING = "evidence_missing"


@dataclass(frozen=True)
class SalesRightsDecision:
    allowed: bool
    issues: list[RightsIssue]

    def as_dict(self) -> dict:
        return {"allowed": self.allowed, "issues": [i.value for i in self.issues]}


def evaluate_sales_rights(
    *,
    rights: Rights,
    expires_at: datetime | None,
    evidence_key: str | None,
    now: datetime | None = None,
) -> SalesRightsDecision:
    """判断某份资料能否进入销售版本。缺证据、无销售授权或已到期一律拦截。"""
    now = now or datetime.now(timezone.utc)
    issues: list[RightsIssue] = []
    if rights is not Rights.DISPLAY_AND_SALES:
        issues.append(RightsIssue.SALES_NOT_GRANTED)
    if expires_at is not None and expires_at <= now:
        issues.append(RightsIssue.RIGHTS_EXPIRED)
    if not evidence_key or not evidence_key.strip():
        issues.append(RightsIssue.EVIDENCE_MISSING)
    return SalesRightsDecision(allowed=not issues, issues=issues)
