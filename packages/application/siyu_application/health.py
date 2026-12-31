"""健康检查：数据库、迁移版本、私有目录可写，worker 心跳单独展示。"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from alembic.config import Config as AlembicConfig
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.orm import Session

from siyu_persistence.repositories import HeartbeatRepository


@dataclass
class ComponentStatus:
    status: str  # ok | error | stale | missing
    detail: dict = field(default_factory=dict)


@dataclass
class ReadyReport:
    ready: bool
    components: dict[str, ComponentStatus]

    def as_dict(self) -> dict:
        return {
            "status": "ready" if self.ready else "not_ready",
            "ready": self.ready,
            "components": {
                name: {"status": c.status, **c.detail} for name, c in self.components.items()
            },
        }


def _alembic_heads(alembic_ini: Path) -> set[str]:
    config = AlembicConfig(str(alembic_ini))
    script = ScriptDirectory.from_config(config)
    return set(script.get_heads())


def check_database(session: Session) -> ComponentStatus:
    try:
        session.execute(text("SELECT 1"))
        return ComponentStatus("ok")
    except Exception as exc:  # pragma: no cover - 依赖不可用时才触发
        return ComponentStatus("error", {"message": type(exc).__name__})


def check_migrations(session: Session, alembic_ini: Path) -> ComponentStatus:
    try:
        expected = _alembic_heads(alembic_ini)
        rows = session.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
        current = set(rows)
        if current == expected and current:
            return ComponentStatus("ok", {"current": sorted(current), "expected": sorted(expected)})
        return ComponentStatus(
            "error",
            {"current": sorted(current), "expected": sorted(expected), "message": "迁移版本不一致"},
        )
    except Exception as exc:
        return ComponentStatus("error", {"message": type(exc).__name__})


def check_storage(storage_dir: Path) -> ComponentStatus:
    probe = storage_dir / f".probe-{uuid.uuid4().hex}"
    try:
        storage_dir.mkdir(parents=True, exist_ok=True)
        probe.write_bytes(b"ok")
        probe.unlink()
        return ComponentStatus("ok", {"path": str(storage_dir)})
    except Exception as exc:
        return ComponentStatus("error", {"path": str(storage_dir), "message": type(exc).__name__})


def check_worker(session: Session, stale_after_seconds: int, now: datetime | None = None) -> ComponentStatus:
    now = now or datetime.now(timezone.utc)
    repo = HeartbeatRepository(session)
    latest = repo.latest()
    if latest is None:
        return ComponentStatus("missing", {"message": "尚无 worker 心跳"})
    age = (now - latest.last_seen_at).total_seconds()
    detail = {
        "worker_id": latest.worker_id,
        "last_seen_at": latest.last_seen_at.isoformat(),
        "age_seconds": round(age, 1),
        "stale_after_seconds": stale_after_seconds,
        "worker_status": latest.status,
    }
    if age > stale_after_seconds:
        return ComponentStatus("stale", detail)
    return ComponentStatus("ok", detail)


def build_ready_report(
    session: Session,
    *,
    alembic_ini: Path,
    storage_dir: Path,
    worker_stale_seconds: int,
) -> ReadyReport:
    components = {
        "database": check_database(session),
        "migrations": check_migrations(session, alembic_ini),
        "storage": check_storage(storage_dir),
        "worker": check_worker(session, worker_stale_seconds),
    }
    core_ok = all(components[name].status == "ok" for name in ("database", "migrations", "storage"))
    return ReadyReport(ready=core_ok, components=components)
