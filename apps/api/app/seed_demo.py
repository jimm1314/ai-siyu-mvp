"""种子脚本：固定编号的工作空间与 5 个业务角色用户。

用法：python -m app.seed_demo
重复导入保持数量不变（按固定 UUID 判断是否已存在）。
仅本地/测试环境可用；非本地环境拒绝写入演示令牌。
"""

from __future__ import annotations

import hashlib
import sys
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from siyu_application.settings import DEMO_TOKENS, load_settings
from siyu_persistence.models import SeedMarker, User, Workspace
from siyu_persistence.repositories import hash_token
from siyu_persistence.session import create_db_engine, create_session_factory

NAMESPACE = uuid.UUID("6f9f0d5e-0b8a-5f1e-9a57-2b0e7c5d8a11")
WORKSPACE_ID = uuid.uuid5(NAMESPACE, "workspace:demo")

DEMO_USERS: list[tuple[str, str, str]] = [
    ("operator", "运营小艾", "operator@demo.local"),
    ("reviewer", "审核老周", "reviewer@demo.local"),
    ("support", "客服小林", "support@demo.local"),
    ("finance", "财务小陈", "finance@demo.local"),
    ("admin", "管理员", "admin@demo.local"),
]


def user_id_for(role: str) -> uuid.UUID:
    return uuid.uuid5(NAMESPACE, f"user:{role}")


def seed_demo(session: Session) -> dict:
    workspace = session.get(Workspace, WORKSPACE_ID)
    if workspace is None:
        session.add(Workspace(id=WORKSPACE_ID, name="演示工作空间"))
        session.flush()

    created = 0
    for role, display_name, email in DEMO_USERS:
        uid = user_id_for(role)
        if session.get(User, uid) is None:
            session.add(
                User(
                    id=uid,
                    workspace_id=WORKSPACE_ID,
                    email=email,
                    display_name=display_name,
                    role=role,
                    status="active",
                    token_hash=hash_token(DEMO_TOKENS[role]),
                    version=1,
                )
            )
            created += 1

    checksum = hashlib.sha256(
        "|".join(sorted(f"{role}:{email}" for role, _, email in DEMO_USERS)).encode("utf-8")
    ).hexdigest()
    marker = session.get(SeedMarker, "seed_demo:v1")
    if marker is None:
        session.add(SeedMarker(key="seed_demo:v1", checksum=checksum, note="M01 演示工作空间与角色"))
    session.commit()

    counts = {
        "workspaces": session.scalar(select(func.count()).select_from(Workspace)) or 0,
        "users": session.scalar(select(func.count()).select_from(User)) or 0,
    }
    return {"created_users": created, **counts}


def main() -> int:
    settings = load_settings()
    if not settings.is_local or not settings.demo_tokens_enabled:
        print("拒绝执行：种子脚本只允许在 local/test 且启用演示令牌时运行", file=sys.stderr)
        return 2
    engine = create_db_engine(settings.database_url)
    factory = create_session_factory(engine)
    with factory() as session:
        result = seed_demo(session)
    print(
        "seed_demo 完成：workspaces={workspaces} users={users} 本次新增用户={created_users}".format(
            **result
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
