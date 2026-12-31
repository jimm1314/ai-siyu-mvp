# ops — 备份与恢复（开发期）

本目录提供开发期每日备份与隔离恢复脚本，对应飞书 05.2 / 05.3 与 M06 恢复演练（T15）：

| 文件 | 作用 |
| --- | --- |
| `backup.sh` | 同一批次导出数据库（`pg_dump --format=custom`）与私有存储目录（`tar.gz`），写入 `manifest.json`，保留最近 7 个日版本 |
| `restore.sh` | 校验 `manifest.json` 中的 sha256 后，在**隔离目标库/目录**中恢复，并打印行数抽查 |

两个脚本都严格 `set -euo pipefail`，不打印密码或完整连接串，兼容 macOS 自带 bash 3.2（不使用 `mapfile`、关联数组等 bash 4 特性）。

## 依赖

- `bash` 3.2+、`tar`、`gzip`
- PostgreSQL 客户端：`pg_dump`、`pg_restore`、`psql`（建议与服务端同为 16）
- sha256 工具：`sha256sum`（Linux）或 `shasum -a 256`（macOS），二者脚本会自动选择

## 备份 `ops/backup.sh`

### 用法

```bash
# 默认输出到 ./var/backups，读取 DATABASE_URL 或 PG* 环境变量，打包 STORAGE_DIR（默认 /data/private）
ops/backup.sh

# 指定备份根目录
ops/backup.sh --out /var/backups/ai-siyu

# 本地 compose 常用写法（注意宿主机端口）
BACKUP_DIR=./var/backups \
DATABASE_URL="postgresql+psycopg://ai_siyu:<password>@127.0.0.1:55433/ai_siyu" \
STORAGE_DIR=./var/private \
ops/backup.sh

# 或使用 PG* 环境变量
PGHOST=127.0.0.1 PGPORT=55433 PGUSER=ai_siyu PGPASSWORD=<password> PGDATABASE=ai_siyu \
STORAGE_DIR=./var/private ops/backup.sh
```

`DATABASE_URL` 支持 `postgresql+psycopg://` 前缀（脚本内部转换为 `postgresql://` 再交给 `pg_dump`）；未设置 `DATABASE_URL` 时由 libpq 直接读取 `PGHOST` / `PGPORT` / `PGUSER` / `PGPASSWORD` / `PGDATABASE`。

### 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `BACKUP_DIR` | `./var/backups` | 备份根目录；`--out DIR` 优先 |
| `BACKUP_KEEP_DAYS` | `7` | 保留最近多少个日版本（`YYYYMMDD` 目录），更早的自动删除 |
| `DATABASE_URL` | 无 | 数据库连接串；未设置时使用 `PG*` |
| `PGHOST` / `PGPORT` / `PGUSER` / `PGPASSWORD` / `PGDATABASE` | libpq 默认 | 未设置 `DATABASE_URL` 时使用 |
| `STORAGE_DIR` | `/data/private` | 私有文件目录，必须存在；内容打包为 `storage.tar.gz` |

### 产物布局与 manifest

每次备份写入 `$BACKUP_DIR/YYYYMMDD/`（日期取 UTC），目录内三个文件属于同一批次：

```
var/backups/
  20261231/
    db.dump           # pg_dump --format=custom --no-owner --no-privileges
    storage.tar.gz    # STORAGE_DIR 的内容包（归档根为 STORAGE_DIR 的内容）
    manifest.json
  20261230/
  ...
```

`manifest.json` 示例：

```json
{
  "schema": 1,
  "created_at": "2026-12-31T15:05:42Z",
  "date": "20261231",
  "commit": "3f42db9",
  "database_file": "db.dump",
  "database_sha256": "c9e97ef7…",
  "database_bytes": 51808,
  "storage_file": "storage.tar.gz",
  "storage_sha256": "3c9e2d84…",
  "storage_bytes": 201
}
```

- `commit` 取 `git rev-parse --short HEAD`（不在 git 仓库时为 `unknown`）。
- 同一天重复执行会先写入临时目录，成功后原子替换当日 `YYYYMMDD/`，失败时保留旧快照。
- 保留策略：只保留按名称倒序最近的 `BACKUP_KEEP_DAYS`（默认 7）个 `YYYYMMDD` 目录，其余删除。

## 恢复 `ops/restore.sh`

> **警告：不得直接用旧快照覆盖当前交易库。** 恢复必须在隔离环境（独立目标库 + 独立存储目录）进行；不要对 `DATABASE_URL` 指向的当前库执行恢复，也不要为了图省事在隔离目标之外加 `--force`。生产环境恢复需要负责人审批、先停写并记录操作者、时间、对象、变更前后状态与 `trace_id`（见 `AGENTS.md`）。

### 用法

```bash
ops/restore.sh \
  --from var/backups/20261231 \
  --target-db ai_siyu_restore \
  --target-storage /tmp/ai-siyu-restore-storage
```

`--from DIR`、`--target-db NAME`、`--target-storage DIR` 都必须显式指定，脚本不提供默认目标。

### 安全护栏

1. **完整性校验**：恢复前读取 `manifest.json`，校验 `db.dump` 与 `storage.tar.gz` 的 sha256（及字节数），不一致立即退出；文件名字段只允许 basename，拒绝路径穿越。
2. **禁止默认覆盖当前库**：`--target-db` 与 `DATABASE_URL`（或 `PGDATABASE`）指向的当前库同名时默认拒绝，除非显式传 `--force`（会打印警告）。
3. **目标已存在默认拒绝**：目标库已存在或目标存储目录已存在时默认拒绝，除非 `--force`：
   - 目标库：`--force` 时使用 `pg_restore --clean --if-exists --no-owner --no-privileges --single-transaction` 覆盖；
   - 目标存储目录：`--force` 时旧目录会被改名为 `<dir>.replaced-<UTC时间戳>` 保留，不会直接删除。
4. **新建目标库失败回滚**：目标库不存在时脚本会 `CREATE DATABASE`；若随后恢复失败，会自动清理本次新建的未完成目标库。
5. **恢复后抽查**：打印 `orders`、`entitlements` 表行数（表不存在则跳过）以及 `alembic_version` 当前修订号。
6. 全程不打印密码或完整连接串。

### 恢复示例（隔离库）

```bash
# 当前 DATABASE_URL 指向 ai_siyu；恢复到独立的 ai_siyu_restore 与 /tmp 目录
DATABASE_URL="postgresql+psycopg://ai_siyu:<password>@127.0.0.1:55433/ai_siyu" \
ops/restore.sh \
  --from var/backups/20261231 \
  --target-db ai_siyu_restore \
  --target-storage /tmp/ai-siyu-restore-storage
```

若目标库/目录已存在且确认要重建，显式追加 `--force`。

## 恢复演练步骤（对应 T15 / M06）

1. **记录现场**：确认 `DATABASE_URL` 当前库名（例如 `ai_siyu`），演练全过程不得把 `--target-db` 设成它；记录操作者、时间、备份批次 `commit` 与 `created_at`。
2. **准备备份**：执行 `ops/backup.sh --out /tmp/ai-siyu-drill-backups`（或使用当日 `var/backups/YYYYMMDD`），确认 `manifest.json` 中数据库与存储文件 sha256 已生成。
3. **准备隔离目标**：选定新库名（如 `ai_siyu_restore`）与全新目录（如 `/tmp/ai-siyu-restore-storage`），确认二者均不存在。
4. **执行恢复**：运行 `ops/restore.sh --from <备份批次目录> --target-db ai_siyu_restore --target-storage /tmp/ai-siyu-restore-storage`，确认输出包含两行「校验通过」、`orders` / `entitlements` 行数抽查与 `alembic revision`。
5. **抽查数据与文件**：
   - 对隔离库执行关键查询（如 `alembic_version`、`orders`、`entitlements` 行数，`users` 数量），必要时启动一个指向隔离库的临时 API 实例验证 `/health/ready`；
   - 对隔离存储目录抽样比对文件摘要（与 `STORAGE_DIR` 中同名文件 sha256 对比）。
6. **记录证据**：把演练时间、备份批次 `commit`/`created_at`、耗时、校验与抽查结果写入 `reports/<构建号>/<运行号>/`（`summary.md` / `assertions.json`）。
7. **清理隔离环境**：删除隔离库（`DROP DATABASE ai_siyu_restore WITH (FORCE)`）与隔离目录（`rm -rf /tmp/ai-siyu-restore-storage`），确认当前交易库未被触碰。
8. **失败处理**：任何校验或恢复失败都不得改用手工覆盖当前库的方式「修复」；保留日志与失败批次，重新备份后重试演练。

## 常见问题

- **`pg_dump` 报版本不匹配**：客户端大版本需不低于服务端（compose 使用 `postgres:16-alpine`）。
- **`pg_dump` 无法解析 `DATABASE_URL`**：脚本会把 `postgresql+psycopg://` 转成 `postgresql://`；若使用其他驱动前缀同样会被剥离，但 URL 需符合 libpq URI 格式。
- **备份目录权限**：当日快照目录由 `mktemp -d` 创建（权限 700），仅运行用户可读写；需要共享时请通过 `BACKUP_DIR` 所在目录权限控制。
- **CI**：`.github/workflows/ci.yml` 在 PostgreSQL 16 service 上验证空库迁移（upgrade → downgrade base → upgrade）与全量测试，并检查本目录脚本语法。
