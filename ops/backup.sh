#!/usr/bin/env bash
# ops/backup.sh — 开发期每日备份：数据库（pg_dump custom）+ 私有存储目录（tar.gz）+ manifest.json。
#
# 用法: ops/backup.sh [--out DIR]
#
# 环境变量:
#   BACKUP_DIR          备份根目录（默认 ./var/backups；--out 优先）
#   BACKUP_KEEP_DAYS    保留最近多少个日版本（默认 7）
#   DATABASE_URL        数据库连接串（支持 postgresql+psycopg://，内部转换为 postgresql://）
#   PGHOST/PGPORT/PGUSER/PGPASSWORD/PGDATABASE
#                       未设置 DATABASE_URL 时由 pg_dump 直接读取
#   STORAGE_DIR         私有文件目录（默认 /data/private）
#
# 行为:
#   - 每次备份写入 $BACKUP_DIR/YYYYMMDD/（UTC 日期），同一天重复执行会原子替换当日快照。
#   - 目录内固定为 db.dump、storage.tar.gz、manifest.json，文件与数据库属于同一批次。
#   - 只保留最近 BACKUP_KEEP_DAYS 个日期目录，更早的自动删除。
#   - 不打印密码或完整连接串；兼容 macOS bash 3.2。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

usage() {
  cat <<'EOF'
用法: ops/backup.sh [--out DIR]

在 DIR（默认 $BACKUP_DIR 或 ./var/backups）下生成一个日版本备份目录 YYYYMMDD/：
  - db.dump         pg_dump --format=custom 导出的数据库
  - storage.tar.gz  STORAGE_DIR（默认 /data/private）的内容包
  - manifest.json   时间、git 提交号、文件名、sha256、字节数

选项:
  --out DIR    覆盖备份根目录（等价于设置 BACKUP_DIR）
  -h, --help   显示本帮助并退出

环境变量:
  BACKUP_DIR          备份根目录，默认 ./var/backups
  BACKUP_KEEP_DAYS    保留最近多少个日版本，默认 7
  DATABASE_URL        数据库连接串；未设置时使用 PG* 环境变量
  STORAGE_DIR         私有文件目录，默认 /data/private

示例:
  ops/backup.sh
  ops/backup.sh --out /tmp/ai-siyu-backups
  BACKUP_DIR=./var/backups DATABASE_URL="postgresql+psycopg://ai_siyu:***@127.0.0.1:55433/ai_siyu" STORAGE_DIR=./var/private ops/backup.sh
EOF
}

die() {
  echo "[backup] 错误: $*" >&2
  exit 1
}

OUT=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --out)
      [ "$#" -ge 2 ] || die "--out 需要一个目录参数"
      OUT="$2"
      shift 2
      ;;
    --out=*)
      OUT="${1#--out=}"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "[backup] 错误: 未知参数: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

OUT="${OUT:-${BACKUP_DIR:-./var/backups}}"
while [ "${OUT%/}" != "$OUT" ]; do OUT="${OUT%/}"; done
[ -n "$OUT" ] || die "备份根目录不能为空或 /"

KEEP_DAYS="${BACKUP_KEEP_DAYS:-7}"
case "$KEEP_DAYS" in
  ''|*[!0-9]*) die "BACKUP_KEEP_DAYS 必须是正整数: $KEEP_DAYS" ;;
esac
[ "$KEEP_DAYS" -ge 1 ] || die "BACKUP_KEEP_DAYS 必须 >= 1"

STORAGE_DIR="${STORAGE_DIR:-/data/private}"
while [ "${STORAGE_DIR%/}" != "$STORAGE_DIR" ]; do STORAGE_DIR="${STORAGE_DIR%/}"; done
[ -n "$STORAGE_DIR" ] || die "STORAGE_DIR 不能为空或 /"

command -v pg_dump >/dev/null 2>&1 || die "未找到 pg_dump，请安装 PostgreSQL 客户端（与服务端大版本匹配）"
command -v tar >/dev/null 2>&1 || die "未找到 tar"
[ -d "$STORAGE_DIR" ] || die "STORAGE_DIR 不存在或不是目录: $STORAGE_DIR"

sha256_file() {
  local file="$1"
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$file" | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$file" | awk '{print $1}'
  elif command -v openssl >/dev/null 2>&1; then
    openssl dgst -sha256 "$file" | awk '{print $NF}'
  else
    echo "[backup] 错误: 找不到 sha256 工具（sha256sum / shasum / openssl）" >&2
    exit 1
  fi
}

file_bytes() {
  wc -c < "$1" | tr -d '[:space:]'
}

mkdir -p "$OUT"

DATE_DIR="$(date -u +%Y%m%d)"
CREATED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

TMP_DIR="$(mktemp -d "$OUT/.tmp-$DATE_DIR.XXXXXX")"
PRUNE_LIST=""
cleanup() {
  if [ -n "${TMP_DIR:-}" ] && [ -d "${TMP_DIR:-}" ]; then
    rm -rf "$TMP_DIR" || true
  fi
  if [ -n "${PRUNE_LIST:-}" ] && [ -f "${PRUNE_LIST:-}" ]; then
    rm -f "$PRUNE_LIST" || true
  fi
}
trap cleanup EXIT

DB_DUMP="$TMP_DIR/db.dump"
STORAGE_ARCHIVE="$TMP_DIR/storage.tar.gz"
MANIFEST="$TMP_DIR/manifest.json"

echo "[backup] 导出数据库（pg_dump --format=custom）"
if [ -n "${DATABASE_URL:-}" ]; then
  # 只做驱动前缀转换；连接串仅作为参数传给 pg_dump，不回显
  db_url="$(printf '%s' "$DATABASE_URL" | sed -E 's#^postgresql\+[A-Za-z0-9_]+://#postgresql://#')"
  if ! pg_dump --format=custom --no-owner --no-privileges --file="$DB_DUMP" --dbname="$db_url"; then
    die "pg_dump 失败（请检查 DATABASE_URL 指向的数据库是否可连接）"
  fi
else
  if ! pg_dump --format=custom --no-owner --no-privileges --file="$DB_DUMP"; then
    die "pg_dump 失败（请检查 PG* 环境变量）"
  fi
fi

echo "[backup] 打包存储目录: $STORAGE_DIR"
if ! COPYFILE_DISABLE=1 tar -czf "$STORAGE_ARCHIVE" -C "$STORAGE_DIR" .; then
  die "打包存储目录失败: $STORAGE_DIR"
fi

db_sha="$(sha256_file "$DB_DUMP")"
db_bytes="$(file_bytes "$DB_DUMP")"
storage_sha="$(sha256_file "$STORAGE_ARCHIVE")"
storage_bytes="$(file_bytes "$STORAGE_ARCHIVE")"

commit="$(git -C "$REPO_ROOT" rev-parse --short HEAD 2>/dev/null || echo unknown)"
commit="$(printf '%s' "$commit" | tr -cd 'A-Za-z0-9_-')"
[ -n "$commit" ] || commit="unknown"

cat > "$MANIFEST" <<EOF
{
  "schema": 1,
  "created_at": "$CREATED_AT",
  "date": "$DATE_DIR",
  "commit": "$commit",
  "database_file": "db.dump",
  "database_sha256": "$db_sha",
  "database_bytes": $db_bytes,
  "storage_file": "storage.tar.gz",
  "storage_sha256": "$storage_sha",
  "storage_bytes": $storage_bytes
}
EOF

FINAL_DIR="$OUT/$DATE_DIR"
if [ -e "$FINAL_DIR" ]; then
  # 同一天重复执行：原子替换当日快照，失败时保留旧目录
  OLD_DIR="$OUT/.old-$DATE_DIR.$$"
  rm -rf "$OLD_DIR"
  mv "$FINAL_DIR" "$OLD_DIR"
  if ! mv "$TMP_DIR" "$FINAL_DIR"; then
    mv "$OLD_DIR" "$FINAL_DIR" || true
    die "无法替换当日备份目录: $FINAL_DIR"
  fi
  TMP_DIR=""
  rm -rf "$OLD_DIR"
else
  if ! mv "$TMP_DIR" "$FINAL_DIR"; then
    die "无法写入备份目录: $FINAL_DIR"
  fi
  TMP_DIR=""
fi

# 保留最近 KEEP_DAYS 个日版本（YYYYMMDD 目录按名称倒序即时间倒序）
PRUNE_LIST="$OUT/.prune-list.$$"
find "$OUT" -mindepth 1 -maxdepth 1 -type d -name '[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]' -print \
  | LC_ALL=C sort -r > "$PRUNE_LIST"
count=0
while IFS= read -r dir; do
  [ -n "$dir" ] || continue
  count=$((count + 1))
  if [ "$count" -gt "$KEEP_DAYS" ]; then
    rm -rf "$dir"
    echo "[backup] 已清理过期备份: $(basename "$dir")"
  fi
done < "$PRUNE_LIST"
rm -f "$PRUNE_LIST"
PRUNE_LIST=""

echo "[backup] 完成: $FINAL_DIR"
echo "[backup]   manifest: $FINAL_DIR/manifest.json"
echo "[backup]   database: db.dump ($db_bytes bytes, sha256=$db_sha)"
echo "[backup]   storage:  storage.tar.gz ($storage_bytes bytes, sha256=$storage_sha)"
echo "[backup]   commit: $commit, created_at: $CREATED_AT"
