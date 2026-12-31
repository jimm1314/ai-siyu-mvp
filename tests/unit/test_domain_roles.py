"""领域规则单测：角色权限矩阵与 Agent 权限边界。"""

from __future__ import annotations

import pytest

from siyu_domain.roles import (
    AGENT_TOOL_PERMISSIONS,
    FORBIDDEN_FOR_AGENT,
    ROLE_PERMISSIONS,
    Permission,
    Role,
    has_permission,
    permissions_for,
)


def test_all_five_roles_exist() -> None:
    assert [r.value for r in Role] == ["operator", "reviewer", "support", "finance", "admin"]
    assert set(ROLE_PERMISSIONS) == set(Role)


def test_reviewer_can_only_approve() -> None:
    assert permissions_for(Role.REVIEWER) == frozenset({Permission.REVIEW_APPROVE})
    assert not has_permission(Role.REVIEWER, Permission.USER_MANAGE)


def test_only_admin_manages_users() -> None:
    for role in Role:
        assert has_permission(role, Permission.USER_MANAGE) is (role is Role.ADMIN)


def test_finance_owns_refund_confirmation() -> None:
    assert has_permission(Role.FINANCE, Permission.REFUND_CONFIRM)
    for role in (Role.OPERATOR, Role.REVIEWER, Role.SUPPORT):
        assert not has_permission(role, Permission.REFUND_CONFIRM)


def test_support_cannot_confirm_refund_or_manage_users() -> None:
    assert has_permission(Role.SUPPORT, Permission.ORDER_READ_MASKED)
    assert not has_permission(Role.SUPPORT, Permission.REFUND_CONFIRM)
    assert not has_permission(Role.SUPPORT, Permission.USER_MANAGE)


@pytest.mark.parametrize("permission", sorted(FORBIDDEN_FOR_AGENT, key=lambda p: p.value))
def test_agent_tools_cannot_approve_change_roles_pay_or_export(permission: Permission) -> None:
    assert permission not in AGENT_TOOL_PERMISSIONS
