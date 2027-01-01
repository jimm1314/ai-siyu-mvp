---
id: architecture
type: architecture-design
status: draft
title: 系统架构与工程约定
parent: goal-and-requirements
---

# 系统架构

## 拓扑

浏览器（Next.js 管理台与测试买家页）→ FastAPI → PostgreSQL。API 只做鉴权、校验、事务提交与查询；长任务写入 `jobs`，独立 worker 调模型、解析文件、渲染图片与打包。文件写私有卷，数据库只存对象键与摘要；浏览器不能直接列出存储目录。web / api / worker / db 由 Docker Compose 编排，api 与 worker 共用业务模块与同一份 Alembic 迁移历史。

## 关键决策

- **模块化单体**：`apps/web`、`apps/api`、`apps/worker` 三个进程；`packages/domain` 放纯规则（状态机、版本、审批、权限、错误码），`packages/application` 放用例与事务边界，`packages/persistence` 放 SQLAlchemy 模型与 repository。依赖方向只能是 apps → application → domain，persistence 与 adapters 被 application 调用。
- **队列用 PostgreSQL**：`jobs` 表带 `next_attempt_at`、`lease_until`、`lease_version`；单事务 `FOR UPDATE SKIP LOCKED` 领取并写入租约后提交，模型调用不持有数据库锁；写回时以任务 ID、running 状态、租约版本与有效期做条件更新，影响 0 行则丢弃迟到结果。
- **重试与失败边界**：queued → running → succeeded；暂时失败进 retry_wait（10 秒、60 秒各一次），第三次 failed；输入损坏、授权异常或人工暂停不自动重试。租约 90 秒、30 秒续约，过期回收只针对可重复执行步骤。
- **先按来源页和关键词检索**，只有评测证明召回不足才引入向量检索；模板负责数字与中文排版，生成模型只处理语言与可选装饰图。
- **模型适配器**：`adapters/` 隔离 model、storage、payment、publish、extract；默认 mock / 本地私有目录 / 仅导出。`async def generate(self, request: GenerationInput) -> DraftOutput`，Pydantic 校验页数、引用编号与字段长度。
- **数据约定**：UUID、UTC、金额整数分并单列币种；对外更新传 `version`，条件更新影响 0 行返回 409；`workspace_id` 从已认证身份派生，所有跨表关联校验同一工作空间。
- **幂等**：写请求带 `Idempotency-Key`；同工作空间同路由同键同请求体返回原结果，同键不同参返回 409。
- **文件**：先写临时对象并校验摘要再引用正式对象；开发期私有目录，试运营私有 OSS。
- **直接交付正式架构**：不依赖外部单进程 SQLite 教学示例（分册 10 提及的 starter 压缩包已确认不存在），全部能力直接在 `apps/` 与 `packages/` 中实现与测试。
- **买家测试页取数**：浏览器只访问同源 `/gateway/*`，由 Next.js Route Handler 注入本地演示令牌（`API_TOKEN`，默认 operator）转发 FastAPI，只在 `NEXT_PUBLIC_APP_ENV=local|test` 生效，只放行买家流程路径。路径避开 `/api/*`：`next.config.ts` 的 `/api/:path*` 重写在动态路由之前匹配，且重写目标在构建期固定。
- **运营管理台取数**：统一导航壳覆盖 `/`（总览）、`/assets`（资料上传与授权）、`/products`（商品与版本锁定）、`/runs`（生成任务与费用）、`/review` 与 `/review/[draftId]`（逐页审核、修订、中文图卡预览与发布回填）、`/orders`（脱敏订单、补发与退款）、`/metrics`（指标导入与汇总）、`/settings`（角色与审计日志）。浏览器端请求走同源 `/review-gateway/*`，由 Route Handler 按 `x-demo-role`（operator / reviewer / support / finance / admin）注入对应演示令牌转发 FastAPI，只在 `NEXT_PUBLIC_APP_ENV=local|test` 生效。
## 数据模型边界

`assets`（sha256、object_key、rights、expires_at、evidence_key）↔ `product_assets` ↔ `product_versions`（revision、file_hash、status）；`runs` → `steps`；`drafts` → `reviews`；发布唯一键为工作空间、渠道、账号、草稿与修订号；`orders` / `order_items` / `payment_events` / `entitlements` / `deliveries` / `metrics` 各自按渠道、事件号、权益类型与观察窗口去重。支付状态与交付状态分开存储。

## 未确认

- M01 的 Python 依赖管理采用 uv workspace 还是 requirements（本次实现采用 uv + `pyproject.toml`，待负责人确认）。
- 真实模型适配器的首选提供方（DSH / Pi / 直接模型）。
- 分册 10 规划用 PyMuPDF 提取 PDF；M02 因本机下载 PyMuPDF 轮子超时改用 pypdf，接口隔离在 `adapters/siyu_adapters/parser.py`，待负责人确认是否接受。
