"""ops 备份/恢复脚本：语法检查、帮助与安全护栏；缺少 PostgreSQL 客户端工具时跳过真实链路。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
from datetime import datetime, timezone
from pathlib import Path

import psycopg
import pytest
from sqlalchemy.engine import make_url

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKUP_SCRIPT = REPO_ROOT / "ops" / "backup.sh"
RESTORE_SCRIPT = REPO_ROOT / "ops" / "restore.sh"


def _run(args: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    full_env = os.environ.copy()
    if env:
        full_env.update(env)
    return subprocess.run(
        args,
        cwd=str(REPO_ROOT),
        env=full_env,
        capture_output=True,
        text=True,
        check=False,
    )


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _make_fake_backup(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    db_bytes = b"fake-custom-format-dump"
    storage_bytes = b"fake-storage-archive"
    (root / "db.dump").write_bytes(db_bytes)
    (root / "storage.tar.gz").write_bytes(storage_bytes)
    manifest = {
        "schema": 1,
        "created_at": "2026-12-31T00:00:00Z",
        "date": "20261231",
        "commit": "abc1234",
        "database_file": "db.dump",
        "database_sha256": _sha256(db_bytes),
        "database_bytes": len(db_bytes),
        "storage_file": "storage.tar.gz",
        "storage_sha256": _sha256(storage_bytes),
        "storage_bytes": len(storage_bytes),
    }
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return root


def _pg_tool_major(tool: str) -> int | None:
    if shutil.which(tool) is None:
        return None
    result = subprocess.run([tool, "--version"], capture_output=True, text=True, check=False)
    match = re.search(r"(\d+)(?:\.\d+)*", result.stdout)
    return int(match.group(1)) if match else None


PG_DUMP_MAJOR = _pg_tool_major("pg_dump")
PG_RESTORE_MAJOR = _pg_tool_major("pg_restore")
PSQL_MAJOR = _pg_tool_major("psql")

requires_pg_dump = pytest.mark.skipif(
    PG_DUMP_MAJOR is None or PG_DUMP_MAJOR < 16,
    reason="需要 pg_dump（PostgreSQL 16+）才能执行真实备份测试",
)
requires_pg_tools = pytest.mark.skipif(
    PG_DUMP_MAJOR is None
    or PG_DUMP_MAJOR < 16
    or PG_RESTORE_MAJOR is None
    or PG_RESTORE_MAJOR < 16
    or PSQL_MAJOR is None
    or PSQL_MAJOR < 16,
    reason="需要 pg_dump / pg_restore / psql（PostgreSQL 16+）才能执行真实恢复测试",
)


def _admin_dsn(url: str) -> str:
    parsed = make_url(url)
    return (
        f"host={parsed.host} port={parsed.port or 5432} user={parsed.username} "
        f"password={parsed.password} dbname=postgres"
    )


def _target_dsn(url: str, dbname: str) -> str:
    parsed = make_url(url)
    return (
        f"host={parsed.host} port={parsed.port or 5432} user={parsed.username} "
        f"password={parsed.password} dbname={dbname}"
    )


def _drop_database(admin_dsn: str, dbname: str) -> None:
    with psycopg.connect(admin_dsn, autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)')


@pytest.mark.parametrize("script", [BACKUP_SCRIPT, RESTORE_SCRIPT], ids=["backup", "restore"])
def test_script_bash_syntax(script: Path) -> None:
    result = _run(["bash", "-n", str(script)])
    assert result.returncode == 0, result.stderr


def test_backup_help_exits_zero() -> None:
    result = _run(["bash", str(BACKUP_SCRIPT), "--help"])
    assert result.returncode == 0, result.stderr
    assert "用法" in result.stdout
    assert "--out" in result.stdout


def test_restore_help_exits_zero() -> None:
    result = _run(["bash", str(RESTORE_SCRIPT), "--help"])
    assert result.returncode == 0, result.stderr
    assert "--from" in result.stdout
    assert "--target-db" in result.stdout
    assert "--target-storage" in result.stdout


def test_backup_rejects_unknown_option() -> None:
    result = _run(["bash", str(BACKUP_SCRIPT), "--nope"])
    assert result.returncode != 0
    assert "未知参数" in result.stderr


def test_restore_requires_explicit_targets(tmp_path: Path) -> None:
    backup = _make_fake_backup(tmp_path / "backup")

    missing_db = _run(
        ["bash", str(RESTORE_SCRIPT), "--from", str(backup), "--target-storage", str(tmp_path / "s")]
    )
    assert missing_db.returncode != 0
    assert "--target-db" in missing_db.stderr

    missing_storage = _run(
        ["bash", str(RESTORE_SCRIPT), "--from", str(backup), "--target-db", "ai_siyu_restore"]
    )
    assert missing_storage.returncode != 0
    assert "--target-storage" in missing_storage.stderr


def test_restore_refuses_current_database_without_force(tmp_path: Path) -> None:
    backup = _make_fake_backup(tmp_path / "backup")
    env = {
        "DATABASE_URL": "postgresql+psycopg://ai_siyu:local-dev-password@127.0.0.1:5432/ai_siyu",
        "PGDATABASE": "",
    }
    result = _run(
        [
            "bash",
            str(RESTORE_SCRIPT),
            "--from",
            str(backup),
            "--target-db",
            "ai_siyu",
            "--target-storage",
            str(tmp_path / "restored"),
        ],
        env=env,
    )
    assert result.returncode != 0
    assert "同名" in result.stderr
    assert not (tmp_path / "restored").exists()


def test_restore_refuses_checksum_mismatch(tmp_path: Path) -> None:
    backup = _make_fake_backup(tmp_path / "backup")
    with (backup / "storage.tar.gz").open("ab") as handle:
        handle.write(b"tampered")
    result = _run(
        [
            "bash",
            str(RESTORE_SCRIPT),
            "--from",
            str(backup),
            "--target-db",
            "ai_siyu_restore",
            "--target-storage",
            str(tmp_path / "restored"),
        ],
        env={
            "DATABASE_URL": "postgresql+psycopg://ai_siyu:local-dev-password@127.0.0.1:5432/ai_siyu",
            "PGDATABASE": "",
        },
    )
    assert result.returncode != 0
    assert "sha256" in result.stderr


def test_restore_refuses_existing_target_storage_without_force(tmp_path: Path) -> None:
    backup = _make_fake_backup(tmp_path / "backup")
    target = tmp_path / "restored"
    target.mkdir()
    (target / "old.txt").write_text("old", encoding="utf-8")
    result = _run(
        [
            "bash",
            str(RESTORE_SCRIPT),
            "--from",
            str(backup),
            "--target-db",
            "ai_siyu_restore",
            "--target-storage",
            str(target),
        ],
        env={
            "DATABASE_URL": "postgresql+psycopg://ai_siyu:local-dev-password@127.0.0.1:5432/ai_siyu",
            "PGDATABASE": "",
        },
    )
    assert result.returncode != 0
    assert "已存在" in result.stderr


@requires_pg_dump
def test_backup_writes_manifest_and_prunes_old_days(tmp_path: Path, test_database_url: str) -> None:
    storage = tmp_path / "private"
    (storage / "nested").mkdir(parents=True)
    (storage / "note.txt").write_text("hello-storage\n", encoding="utf-8")
    (storage / "nested" / "page.bin").write_bytes(b"\x00\x01page")

    out = tmp_path / "backups"
    for day in range(1, 9):
        (out / f"202001{day:02d}").mkdir(parents=True)

    result = _run(
        ["bash", str(BACKUP_SCRIPT), "--out", str(out)],
        env={
            "DATABASE_URL": test_database_url,
            "STORAGE_DIR": str(storage),
            "BACKUP_DIR": str(out),
        },
    )
    assert result.returncode == 0, result.stderr
    assert "local-dev-password" not in result.stdout + result.stderr

    day_dir = out / datetime.now(timezone.utc).strftime("%Y%m%d")
    assert day_dir.is_dir()
    manifest = json.loads((day_dir / "manifest.json").read_text(encoding="utf-8"))
    db_bytes = (day_dir / "db.dump").read_bytes()
    storage_bytes = (day_dir / "storage.tar.gz").read_bytes()

    assert db_bytes.startswith(b"PGDMP")
    assert manifest["database_file"] == "db.dump"
    assert manifest["database_sha256"] == hashlib.sha256(db_bytes).hexdigest()
    assert manifest["database_bytes"] == len(db_bytes)
    assert manifest["storage_file"] == "storage.tar.gz"
    assert manifest["storage_sha256"] == hashlib.sha256(storage_bytes).hexdigest()
    assert manifest["storage_bytes"] == len(storage_bytes)
    assert manifest["created_at"].endswith("Z")
    assert manifest["commit"]

    with tarfile.open(day_dir / "storage.tar.gz", "r:gz") as archive:
        names = archive.getnames()
    assert any(name.endswith("note.txt") for name in names)
    assert any(name.endswith("page.bin") for name in names)

    kept = sorted(
        path.name for path in out.iterdir() if path.is_dir() and re.fullmatch(r"\d{8}", path.name)
    )
    assert len(kept) == 7
    assert kept[0] == "20200103"
    assert kept[-1] == day_dir.name


@requires_pg_tools
def test_backup_and_restore_roundtrip_into_isolated_target(
    tmp_path: Path, migrated_database: str
) -> None:
    storage = tmp_path / "private"
    storage.mkdir()
    (storage / "note.txt").write_text("roundtrip\n", encoding="utf-8")

    out = tmp_path / "backups"
    env = {
        "DATABASE_URL": migrated_database,
        "STORAGE_DIR": str(storage),
        "BACKUP_DIR": str(out),
    }
    backup = _run(["bash", str(BACKUP_SCRIPT)], env=env)
    assert backup.returncode == 0, backup.stderr

    day = datetime.now(timezone.utc).strftime("%Y%m%d")
    batch = out / day

    source_db = make_url(migrated_database).database or "ai_siyu_test"
    target_db = f"{source_db}_restore"[:63]
    target_storage = tmp_path / "restored-storage"
    admin_dsn = _admin_dsn(migrated_database)
    _drop_database(admin_dsn, target_db)
    try:
        restore = _run(
            [
                "bash",
                str(RESTORE_SCRIPT),
                "--from",
                str(batch),
                "--target-db",
                target_db,
                "--target-storage",
                str(target_storage),
            ],
            env=env,
        )
        assert restore.returncode == 0, restore.stderr
        combined = restore.stdout + restore.stderr
        assert "local-dev-password" not in combined
        assert "校验通过" in restore.stdout
        assert "orders" in restore.stdout
        assert "entitlements" in restore.stdout
        assert (target_storage / "note.txt").read_text(encoding="utf-8") == "roundtrip\n"

        with psycopg.connect(_target_dsn(migrated_database, target_db)) as conn:
            has_orders = conn.execute("SELECT to_regclass('public.orders') IS NOT NULL").fetchone()
            has_entitlements = conn.execute(
                "SELECT to_regclass('public.entitlements') IS NOT NULL"
            ).fetchone()
        assert has_orders and has_orders[0] is True
        assert has_entitlements and has_entitlements[0] is True
    finally:
        _drop_database(admin_dsn, target_db)
