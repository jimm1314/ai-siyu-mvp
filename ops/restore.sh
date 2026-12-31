#!/usr/bin/env bash
# ops/restore.sh — 在隔离目标中恢复备份批次（数据库 + 私有存储 + 完整性校验 + 行数抽查）。
#
# 用法: ops/restore.sh --from DIR --target-db NAME --target-storage DIR [--force]
#
# 安全护栏:
#   - 必须显式指定 --from、--target-db、--target-storage，不提供默认目标。
#   - 目标库名与 DATABASE_URL（或 PGDATABASE）当前库名相同时默认拒绝，除非 --force。
#   - 目标库或目标存储目录已存在时默认拒绝，除非 --force。
#   - 恢复前校验 manifest.json 中数据库文件与存储包的 sha256（及字节数）。
#   - 恢复前不修改目标；不打印密码或完整连接串；兼容 macOS bash 3.2。
set -euo pipefail

usage() {
  cat <<'EOF'
用法: ops/restore.sh --from DIR --target-db NAME --target-storage DIR [--force]

在隔离目标中恢复一个备份批次（DIR 下需有 manifest.json、db.dump、storage.tar.gz）。

选项:
  --from DIR            备份批次目录（例如 var/backups/20261231）
  --target-db NAME      隔离目标库名（必须显式指定；不得与当前 DATABASE_URL 的库同名）
  --target-storage DIR  隔离目标存储目录（必须显式指定且不应已存在）
  --force               允许覆盖已存在的目标库/目标存储目录，或与当前库同名
  -h, --help            显示本帮助并退出

安全护栏:
  1. 恢复前校验 manifest.json 中每个文件的 sha256 与字节数，校验失败直接退出。
  2. 默认拒绝恢复到 DATABASE_URL（或 PGDATABASE）指向的当前库。
  3. 目标库已存在时默认拒绝；--force 时使用 pg_restore --clean --if-exists 覆盖。
  4. 目标存储目录已存在时默认拒绝；--force 时旧目录会被改名保留，不会直接删除。
  5. 恢复后打印 orders / entitlements 表的行数抽查（表不存在则跳过）。

环境变量:
  DATABASE_URL  数据库连接串（支持 postgresql+psycopg://）；未设置时使用 PG* 环境变量
  PGHOST/PGPORT/PGUSER/PGPASSWORD/PGDATABASE

示例:
  ops/restore.sh --from var/backups/20261231 --target-db ai_siyu_restore --target-storage /tmp/ai-siyu-restore-storage
EOF
}

die() {
  echo "[restore] 错误: $*" >&2
  exit 1
}

FROM_DIR=""
TARGET_DB=""
TARGET_STORAGE=""
FORCE=0

while [ "$#" -gt 0 ]; do
  case "$1" in
    --from)
      [ "$#" -ge 2 ] || die "--from 需要一个目录参数"
      FROM_DIR="$2"
      shift 2
      ;;
    --from=*)
      FROM_DIR="${1#--from=}"
      shift
      ;;
    --target-db)
      [ "$#" -ge 2 ] || die "--target-db 需要一个库名参数"
      TARGET_DB="$2"
      shift 2
      ;;
    --target-db=*)
      TARGET_DB="${1#--target-db=}"
      shift
      ;;
    --target-storage)
      [ "$#" -ge 2 ] || die "--target-storage 需要一个目录参数"
      TARGET_STORAGE="$2"
      shift 2
      ;;
    --target-storage=*)
      TARGET_STORAGE="${1#--target-storage=}"
      shift
      ;;
    --force)
      FORCE=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "[restore] 错误: 未知参数: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

[ -n "$FROM_DIR" ] || { echo "[restore] 错误: 必须指定 --from DIR" >&2; exit 2; }
[ -n "$TARGET_DB" ] || { echo "[restore] 错误: 必须显式指定 --target-db NAME（恢复必须使用隔离库）" >&2; exit 2; }
[ -n "$TARGET_STORAGE" ] || { echo "[restore] 错误: 必须显式指定 --target-storage DIR（恢复必须使用隔离目录）" >&2; exit 2; }

case "$TARGET_DB" in
  ''|*[!A-Za-z0-9_]*)
    echo "[restore] 错误: --target-db 只能包含字母、数字和下划线: $TARGET_DB" >&2
    exit 2
    ;;
esac
[ "${#TARGET_DB}" -le 63 ] || { echo "[restore] 错误: --target-db 超过 63 个字符" >&2; exit 2; }

while [ "${TARGET_STORAGE%/}" != "$TARGET_STORAGE" ]; do TARGET_STORAGE="${TARGET_STORAGE%/}"; done
case "$TARGET_STORAGE" in
  ''|'/'|'.'|'..')
    echo "[restore] 错误: --target-storage 不能为空、/、. 或 .." >&2
    exit 2
    ;;
esac

[ -d "$FROM_DIR" ] || die "备份批次目录不存在: $FROM_DIR"
MANIFEST="$FROM_DIR/manifest.json"
[ -f "$MANIFEST" ] || die "缺少 manifest.json: $MANIFEST"

json_string_field() {
  sed -n 's/.*"'"$2"'"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$1" | head -n 1
}

json_number_field() {
  sed -n 's/.*"'"$2"'"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$1" | head -n 1
}

sha256_file() {
  local file="$1"
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$file" | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$file" | awk '{print $1}'
  elif command -v openssl >/dev/null 2>&1; then
    openssl dgst -sha256 "$file" | awk '{print $NF}'
  else
    echo "[restore] 错误: 找不到 sha256 工具（sha256sum / shasum / openssl）" >&2
    exit 1
  fi
}

file_bytes() {
  wc -c < "$1" | tr -d '[:space:]'
}

CREATED_AT="$(json_string_field "$MANIFEST" created_at)"
COMMIT="$(json_string_field "$MANIFEST" commit)"
DB_FILE="$(json_string_field "$MANIFEST" database_file)"
DB_SHA="$(json_string_field "$MANIFEST" database_sha256)"
DB_BYTES="$(json_number_field "$MANIFEST" database_bytes)"
STORAGE_FILE="$(json_string_field "$MANIFEST" storage_file)"
STORAGE_SHA="$(json_string_field "$MANIFEST" storage_sha256)"
STORAGE_BYTES="$(json_number_field "$MANIFEST" storage_bytes)"

[ -n "$DB_FILE" ] && [ -n "$DB_SHA" ] && [ -n "$STORAGE_FILE" ] && [ -n "$STORAGE_SHA" ] \
  || die "manifest.json 缺少必要字段（database_file / database_sha256 / storage_file / storage_sha256）"

case "$DB_FILE" in
  ''|*/*|.|..) die "manifest.json 中 database_file 非法: $DB_FILE" ;;
esac
case "$STORAGE_FILE" in
  ''|*/*|.|..) die "manifest.json 中 storage_file 非法: $STORAGE_FILE" ;;
esac

for sha in "$DB_SHA" "$STORAGE_SHA"; do
  case "$sha" in
    *[!0-9a-fA-F]*) die "manifest.json 中 sha256 格式非法: $sha" ;;
  esac
  [ "${#sha}" -eq 64 ] || die "manifest.json 中 sha256 长度非法: $sha"
done

DB_PATH="$FROM_DIR/$DB_FILE"
STORAGE_PATH="$FROM_DIR/$STORAGE_FILE"
[ -f "$DB_PATH" ] || die "缺少数据库备份文件: $DB_PATH"
[ -f "$STORAGE_PATH" ] || die "缺少存储备份文件: $STORAGE_PATH"

verify_file() {
  local path="$1"
  local expected_sha="$2"
  local expected_bytes="$3"
  local label="$4"
  local actual_sha actual_bytes
  actual_sha="$(sha256_file "$path")"
  if [ "$actual_sha" != "$expected_sha" ]; then
    echo "[restore] 错误: $label sha256 不匹配（期望 ${expected_sha}，实际 ${actual_sha}）" >&2
    exit 1
  fi
  if [ -n "$expected_bytes" ]; then
    actual_bytes="$(file_bytes "$path")"
    if [ "$actual_bytes" != "$expected_bytes" ]; then
      echo "[restore] 错误: $label 字节数不匹配（期望 ${expected_bytes}，实际 ${actual_bytes}）" >&2
      exit 1
    fi
  fi
  echo "[restore] 校验通过: $label sha256=$actual_sha"
}

verify_file "$DB_PATH" "$DB_SHA" "$DB_BYTES" "$DB_FILE"
verify_file "$STORAGE_PATH" "$STORAGE_SHA" "$STORAGE_BYTES" "$STORAGE_FILE"

normalize_db_url() {
  printf '%s' "$1" | sed -E 's#^postgresql\+[A-Za-z0-9_]+://#postgresql://#'
}

url_database_name() {
  local url="${1%%\?*}"
  local rest="${url#*://}"
  case "$rest" in
    */*)
      rest="${rest#*/}"
      printf '%s' "${rest%%/*}"
      ;;
    *)
      printf '%s' ""
      ;;
  esac
}

url_with_database() {
  local url="$1"
  local newdb="$2"
  local query=""
  case "$url" in
    *\?*)
      query="?${url#*\?}"
      url="${url%%\?*}"
      ;;
  esac
  case "$url" in
    *://*/*) printf '%s/%s%s' "${url%/*}" "$newdb" "$query" ;;
    *) printf '%s/%s%s' "${url%/}" "$newdb" "$query" ;;
  esac
}

DB_URL_BASE=""
ADMIN_URL=""
TARGET_URL=""
CURRENT_DB=""
if [ -n "${DATABASE_URL:-}" ]; then
  DB_URL_BASE="$(normalize_db_url "$DATABASE_URL")"
  CURRENT_DB="$(url_database_name "$DB_URL_BASE")"
  [ -n "$CURRENT_DB" ] || die "无法从 DATABASE_URL 解析当前数据库名，拒绝继续"
  ADMIN_URL="$(url_with_database "$DB_URL_BASE" "postgres")"
  TARGET_URL="$(url_with_database "$DB_URL_BASE" "$TARGET_DB")"
elif [ -n "${PGDATABASE:-}" ]; then
  case "$PGDATABASE" in
    *://*) CURRENT_DB="$(url_database_name "$(normalize_db_url "$PGDATABASE")")" ;;
    *) CURRENT_DB="$PGDATABASE" ;;
  esac
fi

if [ -n "$CURRENT_DB" ] && [ "$TARGET_DB" = "$CURRENT_DB" ]; then
  if [ "$FORCE" -ne 1 ]; then
    echo "[restore] 拒绝: 目标库 '$TARGET_DB' 与当前 DATABASE_URL/PGDATABASE 指向的库同名；恢复必须使用隔离库（确需覆盖请显式加 --force）" >&2
    exit 1
  fi
  echo "[restore] 警告: 已传 --force，将覆盖当前库同名目标: $TARGET_DB" >&2
fi

if [ -e "$TARGET_STORAGE" ]; then
  if [ "$FORCE" -ne 1 ]; then
    echo "[restore] 拒绝: 目标存储目录已存在: ${TARGET_STORAGE}（请换新目录，或显式加 --force）" >&2
    exit 1
  fi
  echo "[restore] 警告: 目标存储目录已存在，--force 已启用: $TARGET_STORAGE"
fi

command -v psql >/dev/null 2>&1 || die "未找到 psql，请安装 PostgreSQL 客户端（与服务端大版本匹配）"
command -v pg_restore >/dev/null 2>&1 || die "未找到 pg_restore，请安装 PostgreSQL 客户端（与服务端大版本匹配）"
command -v tar >/dev/null 2>&1 || die "未找到 tar"

TMP_STORAGE=""
CREATED_DB=0
DB_RESTORED=0
cleanup() {
  if [ -n "${TMP_STORAGE:-}" ] && [ -e "${TMP_STORAGE:-}" ]; then
    rm -rf "$TMP_STORAGE" || true
  fi
  if [ "${CREATED_DB:-0}" -eq 1 ] && [ "${DB_RESTORED:-0}" -ne 1 ]; then
    if [ -n "${DB_URL_BASE:-}" ]; then
      psql -X -q -tA -v ON_ERROR_STOP=1 -d "$ADMIN_URL" \
        -c "DROP DATABASE IF EXISTS \"$TARGET_DB\" WITH (FORCE)" >/dev/null 2>&1 || true
    else
      psql -X -q -tA -v ON_ERROR_STOP=1 -d postgres \
        -c "DROP DATABASE IF EXISTS \"$TARGET_DB\" WITH (FORCE)" >/dev/null 2>&1 || true
    fi
    echo "[restore] 已清理本次新建的未完成目标库: $TARGET_DB" >&2
  fi
}
trap cleanup EXIT

admin_sql() {
  local sql="$1"
  if [ -n "$DB_URL_BASE" ]; then
    psql -X -q -tA -v ON_ERROR_STOP=1 -d "$ADMIN_URL" -c "$sql"
  else
    psql -X -q -tA -v ON_ERROR_STOP=1 -d postgres -c "$sql"
  fi
}

target_sql() {
  local sql="$1"
  if [ -n "$DB_URL_BASE" ]; then
    psql -X -q -tA -v ON_ERROR_STOP=1 -d "$TARGET_URL" -c "$sql"
  else
    psql -X -q -tA -v ON_ERROR_STOP=1 -d "$TARGET_DB" -c "$sql"
  fi
}

echo "[restore] 备份批次: ${FROM_DIR}（created_at=${CREATED_AT} commit=${COMMIT}）"

db_exists="$(admin_sql "SELECT 1 FROM pg_database WHERE datname = '$TARGET_DB'")"
if [ "$db_exists" = "1" ]; then
  if [ "$FORCE" -ne 1 ]; then
    echo "[restore] 拒绝: 目标库已存在: ${TARGET_DB}（请换新库名，或显式加 --force 覆盖）" >&2
    exit 1
  fi
  echo "[restore] 目标库已存在，--force 已启用：使用 pg_restore --clean --if-exists 覆盖"
fi

STORAGE_PARENT="$(dirname "$TARGET_STORAGE")"
mkdir -p "$STORAGE_PARENT"
TMP_STORAGE="$STORAGE_PARENT/.restore-storage-$$"
rm -rf "$TMP_STORAGE"
mkdir -p "$TMP_STORAGE"
echo "[restore] 解包存储归档到临时目录"
if ! COPYFILE_DISABLE=1 tar -xzf "$STORAGE_PATH" -C "$TMP_STORAGE"; then
  die "解包存储归档失败: $STORAGE_PATH"
fi

if [ "$db_exists" != "1" ]; then
  echo "[restore] 创建隔离目标库: $TARGET_DB"
  if ! admin_sql "CREATE DATABASE \"$TARGET_DB\"" >/dev/null; then
    die "创建目标库失败: $TARGET_DB"
  fi
  CREATED_DB=1
fi

echo "[restore] 恢复数据库到隔离目标库: $TARGET_DB"
if [ -n "$DB_URL_BASE" ]; then
  if ! pg_restore --clean --if-exists --no-owner --no-privileges --single-transaction \
    --dbname="$TARGET_URL" "$DB_PATH"; then
    die "pg_restore 失败（目标库: ${TARGET_DB}）"
  fi
else
  if ! pg_restore --clean --if-exists --no-owner --no-privileges --single-transaction \
    --dbname="$TARGET_DB" "$DB_PATH"; then
    die "pg_restore 失败（目标库: ${TARGET_DB}）"
  fi
fi
DB_RESTORED=1

if [ -e "$TARGET_STORAGE" ]; then
  OLD_STORAGE="$TARGET_STORAGE.replaced-$(date -u +%Y%m%d%H%M%S)"
  suffix=1
  while [ -e "$OLD_STORAGE" ]; do
    OLD_STORAGE="$TARGET_STORAGE.replaced-$(date -u +%Y%m%d%H%M%S)-$suffix"
    suffix=$((suffix + 1))
  done
  mv "$TARGET_STORAGE" "$OLD_STORAGE"
  if ! mv "$TMP_STORAGE" "$TARGET_STORAGE"; then
    mv "$OLD_STORAGE" "$TARGET_STORAGE" || true
    die "无法写入目标存储目录: $TARGET_STORAGE"
  fi
  TMP_STORAGE=""
  echo "[restore] 旧存储目录已改名保留: $OLD_STORAGE"
else
  if ! mv "$TMP_STORAGE" "$TARGET_STORAGE"; then
    die "无法写入目标存储目录: $TARGET_STORAGE"
  fi
  TMP_STORAGE=""
fi
echo "[restore] 存储已恢复到: $TARGET_STORAGE"

check_table_rows() {
  local table="$1"
  local present rows
  present="$(target_sql "SELECT to_regclass('public.$table') IS NOT NULL")"
  if [ "$present" = "t" ]; then
    rows="$(target_sql "SELECT count(*) FROM \"$table\"")"
    echo "[restore] row check: SELECT count(*) FROM $table; -> $rows"
  else
    echo "[restore] row check: 表 $table 不存在，跳过"
  fi
}

check_table_rows "orders"
check_table_rows "entitlements"

present="$(target_sql "SELECT to_regclass('public.alembic_version') IS NOT NULL")"
if [ "$present" = "t" ]; then
  revision="$(target_sql "SELECT version_num FROM alembic_version LIMIT 1")"
  echo "[restore] alembic revision: $revision"
fi

echo "[restore] 完成: target_db=$TARGET_DB target_storage=$TARGET_STORAGE backup_created_at=$CREATED_AT commit=$COMMIT"
