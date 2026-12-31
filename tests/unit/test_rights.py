"""授权规则单测：样本 A–D 的判定口径。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from siyu_domain.rights import Rights, RightsIssue, evaluate_sales_rights

NOW = datetime(2026, 12, 31, tzinfo=timezone.utc)


def test_sample_a_display_and_sales_valid_is_allowed() -> None:
    decision = evaluate_sales_rights(
        rights=Rights.DISPLAY_AND_SALES,
        expires_at=NOW + timedelta(days=30),
        evidence_key="contract-a-2026",
        now=NOW,
    )
    assert decision.allowed is True
    assert decision.issues == []


def test_sample_b_reference_only_is_blocked() -> None:
    decision = evaluate_sales_rights(
        rights=Rights.REFERENCE_ONLY,
        expires_at=NOW + timedelta(days=30),
        evidence_key="contract-b",
        now=NOW,
    )
    assert decision.allowed is False
    assert decision.issues == [RightsIssue.SALES_NOT_GRANTED]


def test_sample_c_expired_rights_is_blocked() -> None:
    decision = evaluate_sales_rights(
        rights=Rights.DISPLAY_AND_SALES,
        expires_at=NOW - timedelta(seconds=1),
        evidence_key="contract-c",
        now=NOW,
    )
    assert decision.allowed is False
    assert decision.issues == [RightsIssue.RIGHTS_EXPIRED]


def test_missing_evidence_is_blocked() -> None:
    decision = evaluate_sales_rights(
        rights=Rights.DISPLAY_AND_SALES, expires_at=None, evidence_key="  ", now=NOW
    )
    assert decision.allowed is False
    assert decision.issues == [RightsIssue.EVIDENCE_MISSING]


def test_multiple_issues_are_all_reported() -> None:
    decision = evaluate_sales_rights(
        rights=Rights.DISPLAY_ONLY, expires_at=NOW - timedelta(days=1), evidence_key=None, now=NOW
    )
    assert set(decision.issues) == {
        RightsIssue.SALES_NOT_GRANTED,
        RightsIssue.RIGHTS_EXPIRED,
        RightsIssue.EVIDENCE_MISSING,
    }
