# CURRENT

最后更新：2026-12-31

## 本次进度

- M01 基础服务落地：FastAPI 应用（`/health/live`、`/health/ready`、`/api/v1/me`、`/api/v1/users`、`PATCH /api/v1/users/{id}/role`、`/api/v1/audit-logs`）。
- 共享业务层：`packages/domain`（5 个业务角色权限矩阵、错误码、Agent 权限边界）、`packages/application`（健康检查、身份、幂等、角色用例、配置自检）、`packages/persistence`（SQLAlchemy 2 模型与 repository）。
- 独立 worker 进程写 `worker_heartbeats`；`/health/ready` 把 worker 心跳单独展示（ok / stale / missing）。
- Alembic 迁移 `0001_m01_base`（workspaces / users / idempotency_keys / worker_heartbeats / audit_logs / seed_markers）；种子脚本固定 UUID，重复导入数量不变。
- Docker Compose（db / api / worker / web）、Dockerfile、`.env.example`、`requirements.txt`；Next.js 工作台首页展示健康状态与角色表。
- 测试 36 项（unit 8 + integration 28）在容器内 `pytest -q` 通过；证据见 `reports/20261231-m01/run-01/`。
- ThinkRail spec graph 建立：`goal-and-requirements.md`、`ARCHITECTURE.md`（均为 draft）。

## 下一步

1. M02 商品版本：上传、解析、来源证据、版本锁定与预览；A–D 演示授权拦截与缺页处理。
2. 把 `Agent-Commerce-Starter.zip` 放入 `examples/local-demo/`（仍缺该文件）。
3. 补 `.github/workflows` 的 CI（格式、类型、迁移、测试）。

## 阻塞

- 本机 3000/8000 被其他项目容器占用：本地演示用 `API_PORT=8100 WEB_PORT=3100 DB_PORT=55434`。
- 首次 GitHub 推送仍需本机 GitHub 登录授权。
- `Agent-Commerce-Starter.zip` 尚未放入仓库。

## 常用命令

```bash
cp .env.example .env
docker compose up -d db
docker compose run --rm api alembic upgrade head
docker compose run --rm api python -m app.seed_demo
docker compose up -d api worker web
curl http://localhost:8000/health/ready
docker compose run --rm api pytest -q
docker compose stop
```
