# AGENTS.md

本仓库中 Agent 的权限边界、协作约定与常用命令。产品与接口约定以 `docs/` 索引的飞书分册为准。

## 权限边界

- 默认只运行本地模拟：`APP_ENV=local`、`MODEL_PROVIDER=mock`、`PAYMENT_PROVIDER=mock`、`PUBLISH_MODE=export`、`ALLOW_EXTERNAL_SEND=false`。
- 不自动公开发帖、不触发真实收款、不发送外部消息；没有渠道权限时继续完成模拟链路。
- 模型工具没有审批、修改角色、支付确认或外发权限。
- 不读取、不打印、不提交密钥、令牌或 `.env`。
- 不自动提升素材授权；展示/销售授权缺失或过期时必须拦截。
- 敏感操作记录操作者、时间、对象、变更前后状态和 `trace_id`。
- 一个 PR 只做一个可独立验收的任务；保留已有工作，不擅自重置数据库。

## 常用命令

```bash
# 本地模拟全链路（首次需复制 .env.example → .env）
docker compose up -d db
docker compose run --rm api alembic upgrade head
docker compose run --rm api python -m app.seed_demo      # 固定编号，重复导入数量不变
docker compose up -d api worker web
curl http://localhost:8000/health/ready                  # 数据库 / 迁移 / 私有目录 / worker 心跳
docker compose run --rm api pytest -q
docker compose stop                                      # 只停服务，保留卷

# 宿主机 3000/8000 被占用时改端口
API_PORT=8100 WEB_PORT=3100 DB_PORT=55434 docker compose up -d

# 宿主机本地跑测试（需先起一个可用的 PostgreSQL）
uv sync --python 3.12
TEST_DATABASE_URL=postgresql+psycopg://ai_siyu:local-dev-password@127.0.0.1:5432/ai_siyu_test uv run pytest -q
```

- 演示令牌仅在 `APP_ENV=local|test` 有效；非 local 启动自检会拒绝 `payment_provider=mock`、`model_provider=mock`（prod）、`allow_external_send=true` 与演示令牌。
- 写请求必须带 `Idempotency-Key`；对外更新传 `version`，影响 0 行返回 409。
