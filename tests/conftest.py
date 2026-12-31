"""测试夹具：在独立测试库上跑 Alembic 迁移，逐用例重置数据并重新种子。

测试库连接：环境变量 TEST_DATABASE_URL；缺省使用本机 compose 暴露的测试端口。
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.main import create_app
from app.seed_demo import seed_demo
from siyu_application.settings import load_settings

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TEST_URL = "postgresql+psycopg://ai_siyu:local-dev-password@127.0.0.1:5432/ai_siyu_test"
TEST_DB_NAME = "ai_siyu_test"


def _admin_dsn(url: str) -> tuple[str, str]:
    parsed = make_url(url)
    dsn = f"host={parsed.host} port={parsed.port or 5432} user={parsed.username} password={parsed.password} dbname=postgres"
    return dsn, parsed.database or TEST_DB_NAME


@pytest.fixture(scope="session")
def test_database_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_URL)
    dsn, dbname = _admin_dsn(url)
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)')
        conn.execute(f'CREATE DATABASE "{dbname}"')
    yield url
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)')


@pytest.fixture(scope="session")
def migrated_database(test_database_url: str) -> str:
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = test_database_url
    try:
        config = Config(str(REPO_ROOT / "alembic.ini"))
        config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
        command.upgrade(config, "head")
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous
    return test_database_url


@pytest.fixture()
def api(migrated_database: str, tmp_path: Path) -> SimpleNamespace:
    settings = load_settings(
        app_env="test",
        database_url=migrated_database,
        storage_dir=tmp_path / "private",
        alembic_ini=REPO_ROOT / "alembic.ini",
        worker_heartbeat_stale_seconds=30,
    )
    app = create_app(settings)
    with app.state.session_factory() as session:
        session.execute(
            text(
                "TRUNCATE audit_logs, idempotency_keys, worker_heartbeats, deliveries, entitlements, "
                "payment_events, order_items, orders, metrics, publications, reviews, drafts, "
                "steps, jobs, runs, product_assets, product_versions, products, asset_pages, "
                "assets, users, workspaces, seed_markers"
            )
        )
        session.commit()
        seed_demo(session)
    client = TestClient(app, raise_server_exceptions=False)
    return SimpleNamespace(
        app=app,
        settings=settings,
        client=client,
        session_factory=app.state.session_factory,
    )


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
