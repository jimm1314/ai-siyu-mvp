# ARCHITECTURE

## 当前决策

- **模块化单体**：`apps/web`（Next.js）、`apps/api`（FastAPI）、`apps/worker`（独立 Python 进程）由 Docker Compose 编排；api 与 worker 共用业务模块和数据库迁移。
- **共享业务层**：`packages/domain` 放纯规则；`packages/application` 放用例与事务边界；`packages/persistence` 放 SQLAlchemy 模型与 repository。
- **队列**：首版使用 PostgreSQL `jobs` 表；单事务领取并写入 `lease_version` / `lease_until`，模型调用不持有数据库锁。
- **适配器**：`adapters/` 隔离 model、storage、payment、publish、extract 的真实实现；默认 mock / 本地私有目录 / 仅导出。
- **数据与版本**：UUID、UTC、金额整数分；对外更新传 `version`，条件更新影响 0 行返回 409；迁移只维护一份 Alembic 历史。
- **文件**：开发期使用私有目录，试运营用私有 OSS；数据库只存对象键、摘要与版本号。
- **本地示例与正式系统分离**：starter 放 `examples/local-demo/`，使用独立依赖与 SQLite；正式系统不依赖它的数据或模块。

## 待定

- starter 引入方式与 M01 的 Python 依赖管理（uv workspace 或 requirements）。
- 真实模型适配器的首选提供方（DSH / Pi / 直接模型）。
