# M01 基础服务 · 验收摘要

- 构建：`20261231-m01`　运行：`run-01`
- 提交：`7fbaa5d`（本轮改动在工作区，尚未提交）
- 环境：`APP_ENV=local`、`MODEL_PROVIDER=mock`、`PAYMENT_PROVIDER=mock`、`PUBLISH_MODE=export`、`ALLOW_EXTERNAL_SEND=false`
- 运行时：Python 3.12.13（uv venv）、Node v26.7.0、Docker 29.9.2、Compose v5.6.1
- 宿主机端口：本机 3000/8000 被其他项目容器占用，本轮使用 `API_PORT=8100 / WEB_PORT=3100 / DB_PORT=55434`；compose 默认值仍为 3000/8000/5432

## 结论

**通过（M01 范围内）。** 空环境启动、迁移、种子、健康检查、身份与角色、幂等与版本冲突、重启后数据可查均已实测通过；容器内 `pytest -q` 为 36 passed。

## 已通过（15 条断言，见 assertions.json）

| 用例 | 期望 | 结果 |
| --- | --- | --- |
| M01-A01 | `/health/live` 200 alive | pass |
| M01-A02 | 迁移版本 `0001_m01_base` 与 head 一致 | pass |
| M01-A03 | 私有目录 `/data/private` 可写 | pass |
| M01-A04 | worker 心跳单独展示且未过期 | pass（age 2.7s） |
| M01-A05 | 种子重复导入数量不变 | pass（5 用户 / 1 空间，第二次新增 0） |
| M01-A06 | 未登录 401 + 错误信封 | pass |
| M01-A07 | operator 改角色 403 | pass |
| M01-A08 | 管理员改角色 200 并写审计（before/after + trace_id） | pass |
| M01-A09 | 旧 version 更新 409 | pass |
| M01-A10 | 同键同参回放、同键异参 409、缺键 422 | pass |
| M01-A11 | 重启 api/worker 后数据可查 | pass |
| M01-A12 | 容器内 pytest | 36 passed |
| M01-A13 | Web 工作台 200 且展示模拟标识 | pass |
| M01-A14 | 生产启动自检拒绝 mock 支付/模型/演示令牌 | pass |
| M01-A15 | 跨工作空间操作 404 | pass |

## 交付物

- `apps/api`（FastAPI：健康检查、`/api/v1/me`、`/api/v1/users`、角色变更、审计查询）
- `apps/worker`（独立进程，写 `worker_heartbeats`）
- `apps/web`（Next.js App Router 工作台首页，展示健康状态与角色表）
- `packages/domain`（角色权限矩阵、错误码、Agent 权限边界）
- `packages/application`（健康检查、身份、幂等、用户角色用例、配置自检）
- `packages/persistence`（SQLAlchemy 2 模型与 repository）
- `adapters/siyu_adapters/storage.py`（私有目录存储，临时文件 + 摘要）
- `migrations/versions/0001_m01_base.py`（唯一迁移历史）
- `Dockerfile`、`docker-compose.yml`、`.env.example`、`requirements.txt`
- `tests/`（unit 8 + integration 28）

## 未执行 / 不在 M01 范围

- M02–M06 全部未开始：上传与授权拦截、生成任务与租约、审核与发布包、模拟交易与退款、联调放行。
- 真实模型适配器未接入（`MODEL_PROVIDER=mock`）；T01–T16 验收用例未执行。
- `Agent-Commerce-Starter.zip` 未放入仓库，`examples/local-demo/` 仍为空。
- 备份恢复演练（T15）与生产配置检查（T16）未做。

## 已知问题与外部阻塞

1. 本机 3000/8000 被其他项目容器（sag-web / sag-api）占用，本地演示需改 `API_PORT`/`WEB_PORT`。
2. 仓库尚未推送到 GitHub（`CURRENT.md` 记录首次推送需要本机 GitHub 登录授权）。
3. 真实渠道资格、真实收款与外部发送仍保持关闭，待负责人确认。
