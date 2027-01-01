"""身份与工作空间：workspace_id 一律从已认证身份派生，不接受请求参数。"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from siyu_application.settings import DEMO_TOKENS
from siyu_domain.errors import forbidden, unauthenticated
from siyu_domain.roles import Permission, Role, has_permission, permissions_for
from siyu_persistence.repositories import UserRepository, hash_token

_DEMO_TOKEN_VALUES = frozenset(DEMO_TOKENS.values())

@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    workspace_id: uuid.UUID
    email: str
    display_name: str
    role: Role

    def can(self, permission: Permission) -> bool:
        return has_permission(self.role, permission)

    def require(self, permission: Permission) -> None:
        if not self.can(permission):
            raise forbidden(f"角色 {self.role.value} 缺少权限 {permission.value}")

    def as_dict(self) -> dict:
        return {
            "user_id": str(self.user_id),
            "workspace_id": str(self.workspace_id),
            "email": self.email,
            "display_name": self.display_name,
            "role": self.role.value,
            "permissions": sorted(p.value for p in permissions_for(self.role)),
        }


def authenticate(
    session: Session,
    bearer_token: str | None,
    *,
    allow_demo_tokens: bool = True,
) -> Principal:
    if not bearer_token:
        raise unauthenticated()
    if not allow_demo_tokens and bearer_token in _DEMO_TOKEN_VALUES:
        raise unauthenticated("当前环境禁止使用演示令牌")
    user = UserRepository(session).get_by_token_hash(hash_token(bearer_token))
    if user is None or user.status != "active":
        raise unauthenticated()
    return Principal(
        user_id=user.id,
        workspace_id=user.workspace_id,
        email=user.email,
        display_name=user.display_name,
        role=Role(user.role),
    )
