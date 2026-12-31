"""业务角色与权限矩阵（来源：飞书 05.1 环境与权限清单、03.1 Agent 角色输入输出与权限）。"""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    OPERATOR = "operator"  # 运营：编辑草稿、导出已审内容
    REVIEWER = "reviewer"  # 审核人：批准指定修订
    SUPPORT = "support"  # 客服：查看所属范围脱敏订单、提交补发申请
    FINANCE = "finance"  # 财务：对账、确认退款
    ADMIN = "admin"  # 管理员：维护角色与配置


class Permission(StrEnum):
    DRAFT_EDIT = "draft:edit"
    PUBLICATION_EXPORT = "publication:export"
    REVIEW_APPROVE = "review:approve"
    ORDER_READ_MASKED = "order:read_masked"
    DELIVERY_RESEND_REQUEST = "delivery:resend_request"
    RECONCILIATION_READ = "reconciliation:read"
    REFUND_CONFIRM = "refund:confirm"
    USER_MANAGE = "user:manage"
    CONFIG_MANAGE = "config:manage"
    AUDIT_READ = "audit:read"


ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.OPERATOR: frozenset({Permission.DRAFT_EDIT, Permission.PUBLICATION_EXPORT}),
    Role.REVIEWER: frozenset({Permission.REVIEW_APPROVE}),
    Role.SUPPORT: frozenset({Permission.ORDER_READ_MASKED, Permission.DELIVERY_RESEND_REQUEST}),
    Role.FINANCE: frozenset({Permission.RECONCILIATION_READ, Permission.REFUND_CONFIRM}),
    Role.ADMIN: frozenset(
        {
            Permission.USER_MANAGE,
            Permission.CONFIG_MANAGE,
            Permission.AUDIT_READ,
            Permission.ORDER_READ_MASKED,
        }
    ),
}

# 模型工具（Agent）只能生成草稿与写产物，不能审批、改角色、确认支付或外发。
AGENT_TOOL_PERMISSIONS: frozenset[Permission] = frozenset({Permission.DRAFT_EDIT})

# 任何业务角色都不应拥有“自动外发”能力；真实发布保持关闭。
FORBIDDEN_FOR_AGENT: frozenset[Permission] = frozenset(
    {
        Permission.REVIEW_APPROVE,
        Permission.USER_MANAGE,
        Permission.REFUND_CONFIRM,
        Permission.PUBLICATION_EXPORT,
    }
)


def permissions_for(role: Role) -> frozenset[Permission]:
    return ROLE_PERMISSIONS.get(role, frozenset())


def has_permission(role: Role, permission: Permission) -> bool:
    return permission in permissions_for(role)
