# CHANGELOG

## Unreleased

### Added

- Web 前端管理台重构与运营闭环补齐（Next.js 15 App Router，13 路由）：
  - 统一 Warm Editorial 设计系统与 `AppShell` 导航壳（收拢原 `review.module.css`，保留常驻本地模拟安全横幅）；重构 `/` 为运营总览 Dashboard（4 张待办 KPI 卡 + 5 步闭环引导 + 健康组件）。
  - 新增 `/assets`（资料上传/授权筛选/逐页预览）、`/products`（商品建版/授权拦截详情/锁定/来源预览）、`/runs`（发起生成/费用预算监控/steps 拆解）、`/orders`（四角色脱敏订单/补发交付/财务退款）、`/settings`（角色乐观锁管理/权限矩阵/审计日志）。
  - 升级 `/review/[draftId]` 为 3:4 手机图文预览、自动回填已导出发布包、实时展示 4 张中文 PNG 图卡缩略图与灯箱放大、一键下载 ZIP 发布包；`/review-gateway/*` 扩展支持五角色与 multipart/ZIP/PNG 透传，并保持仅 `NEXT_PUBLIC_APP_ENV=local|test` 生效。
- 中文图卡渲染与后端运营查询/下载接口：
  - `adapters/siyu_adapters/cards.py` 升级为 `pillow-cjk-v2`（Pillow + CJK 字体，1080×1440 确定性中文排版图卡；Dockerfile 与 CI 同步安装 `fonts-wqy-zenhei`，`pyproject.toml`/`uv.lock`/`requirements.txt` 锁定 `pillow==13.0.0`）。
  - 新增 `GET /api/v1/runs`、`GET /api/v1/publications`、`GET /api/v1/publications/{id}/package`、`GET /api/v1/publications/{id}/cards/{1..4}`、`GET /api/v1/orders` 及对应集成测试 `tests/integration/test_admin_queries_and_cards.py`（全量后端测试 **153 passed**）。
- 清理无效规划项：确认分册 10 提及的 `Agent-Commerce-Starter.zip` 不存在，移除空的 `examples/local-demo/` 并同步更新项目文档与运维手册。
- M06 联调与放行（本地模拟基线）：
  - **T01** 正常链路完整回归与重启持久化测试（`tests/integration/test_m06_e2e_t01.py`）。
  - **T15** PostgreSQL 16.16 样本 A 备份与隔离恢复专项测试（`tests/integration/test_m06_t15_backup_restore.py`）。
  - **T16** 环境隔离专项测试（`tests/integration/test_m06_t16_env_isolation.py`），并加固 `identity.py` / `deps.py` 在非 `local|test` 或 `demo_tokens_enabled=false` 时直接拦截本地演示令牌。
  - 只读成本复盘与 T01–T16 证据汇总脚本 `ops/m06_cost_and_eval_summary.py`。
  - 部署说明、5 步回滚手册与 P0/P1/P2 值班处置卡 `docs/DEPLOYMENT_AND_ROLLBACK.md`，以及 `reports/20261231-m06/run-01/` 证据归档。
- M04 内容审核：草稿审核/驳回（T05 乐观锁 409）、修订（revision+1、旧审批失效）、发布包 ZIP（manifest/title/body/tags/01–04.png，导出前复查授权）、回填与人工核对（T06 timeout→unknown）、指标 upsert 与真实/测试来源隔离（T14）；迁移 `0004_m04_review`。
- M05 模拟交易：测试下单、支付事件并发去重（T07）、金额校验转对账（T08）、退款与乱序重放（T10）、授权下载与越权拦截（T09）、交付恢复（T12）、版本固定（T13）、财务退款；迁移 `0005_m05_trade`。
- 工程化：`.github/workflows/ci.yml`（secret-scan / backend 含 PG16 客户端对齐 / frontend）、`ops/backup.sh`、`ops/restore.sh`（隔离恢复护栏与 sha256 校验）。
- 全量后端测试 **150 passed**（含 PostgreSQL 16.16 真实备份/恢复演练，T01–T16 16/16 模拟基线通过）。
- M03 生成任务：四角色 MockProvider 与 Pydantic 契约（含一次格式修复）、`POST/GET /api/v1/runs`、草稿查询、jobs 租约（90s，FOR UPDATE SKIP LOCKED）、重试 10s/60s、预算上限、T03 缺页标记、T04 输入污染按普通文本处理、T11 旧租约写回丢弃；迁移 `0003_m03_runs`；测试 78 passed。
- M02 商品版本：资料上传（multipart）、PDF 文本解析与页码、同文件去重与存储复用、来源页证据、授权拦截（`sales_not_granted` / `rights_expired` / `evidence_missing`）、商品与版本递增、版本锁定、版本预览；迁移 `0002_m02_catalog`；测试 57 passed。
- M01 基础服务：FastAPI 应用与 `/health/live`、`/health/ready`（数据库、迁移版本、私有目录、worker 心跳分开展示）。
- 身份与角色：5 个业务角色权限矩阵（`packages/domain`），`/api/v1/me`、`/api/v1/users`、`PATCH /api/v1/users/{id}/role`、`/api/v1/audit-logs`。
- 写请求幂等（`Idempotency-Key`：同键同参回放原结果、同键异参 409、缺键 422）与乐观锁版本冲突 409。
- 敏感操作审计日志（操作者、对象、变更前后状态、trace_id）。
- 独立 worker 进程写 `worker_heartbeats` 心跳。
- Alembic 迁移 `0001_m01_base` 与固定 UUID 的幂等种子脚本 `python -m app.seed_demo`。
- Docker Compose（db / api / worker / web）、Dockerfile、`.env.example`、`requirements.txt`。
- Next.js 工作台首页：展示模拟环境标识、四个健康组件状态与角色表。
- 测试 36 项（unit 8 + integration 28）；M01 验收证据 `reports/20261231-m01/run-01/`。
- ThinkRail spec graph：`goal-and-requirements.md`、`ARCHITECTURE.md`。

### Changed

- `.env.example` 补充数据库、存储、端口与心跳阈值配置。

### Removed

- 无。

## 2026-12-31

### Added

- 初始化仓库：目录骨架、`.gitignore`、项目协作文档与 PR 模板。
