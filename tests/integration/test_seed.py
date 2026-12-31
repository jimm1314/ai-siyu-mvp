"""种子脚本：固定编号重复导入保持数量不变。"""

from __future__ import annotations

from sqlalchemy import func, select

from app.seed_demo import seed_demo
from siyu_persistence.models import User, Workspace


def _counts(session) -> tuple[int, int]:
    users = session.scalar(select(func.count()).select_from(User))
    workspaces = session.scalar(select(func.count()).select_from(Workspace))
    return users, workspaces


def test_seed_twice_keeps_counts_unchanged(api) -> None:
    with api.session_factory() as session:
        before = _counts(session)
        result = seed_demo(session)
        after = _counts(session)
    assert before == after == (5, 1)
    assert result["created_users"] == 0


def test_seed_creates_five_roles_in_one_workspace(api) -> None:
    with api.session_factory() as session:
        users = session.scalars(select(User)).all()
        assert {u.role for u in users} == {"operator", "reviewer", "support", "finance", "admin"}
        assert {u.workspace_id for u in users} == {users[0].workspace_id}
        assert all(u.version == 1 for u in users)
