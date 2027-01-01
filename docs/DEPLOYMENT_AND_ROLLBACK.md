# 部署说明、回滚手册与值班处置卡（M06）

本文档整理自飞书分册 **04（评测方案与验收标准）**、**05（环境、上线与故障处理 SOP）**、**06（开发任务单与最终验收记录）** 及本仓库当前实现，供发布、回滚、备份恢复演练与值班处置直接执行。

---

## 1. 环境边界与启动自检（05.1）

### 1.1 `local` / `staging` / `prod` 配置差异

> **铁律**：不同环境严禁复用数据库/订单表、账号令牌与私有文件目录；模型工具（Agent）不拥有审批、修改角色、支付确认或外发权限；所有敏感操作必须写入 `audit_logs`（操作者、UTC 时间、对象、变更前后状态、`trace_id`）。

| 配置项 / 边界 | `local`（本地模拟；`test` 同属本地集） | `staging`（隔离预发） | `prod`（生产，未获批前保持关闭） |
| --- | --- | --- | --- |
| `APP_ENV` | `local`（自动测试使用 `test`） | `staging` | `prod` |
| `DATABASE_URL` | 本机独立库 | 隔离测试库（独立实例/账号） | 生产独立交易库（强口令、最小权限） |
| `STORAGE_DIR` | 本机私有目录（compose 默认 `/data/private`） | 隔离私有存储目录 | 生产私有存储（禁止公开桶/匿名直链） |
| `MODEL_PROVIDER` | `mock` | `mock` 或已批准的测试模型 | 真实模型提供方（**禁止 `mock`**） |
| `PAYMENT_PROVIDER` | `mock` | 真实/沙箱支付适配器（**禁止 `mock`**） | 已获批真实支付渠道（**禁止 `mock`**） |
| `PUBLISH_MODE` | `export`（只导出发布包） | `export`（未获批渠道不自动外发） | 初始 `export`；渠道获批后逐项开启 |
| `ALLOW_EXTERNAL_SEND` | `false` | `false` | `false`（逐项审批放行前禁止设为 `true`） |
| `DEMO_TOKENS_ENABLED` | `true` | `false`（**禁止开启**） | `false`（**禁止开启**） |
| `/api/v1/test/*` 路由 | 已注册（仅模拟下单/支付） | **不注册**（返回 404） | **不注册**（返回 404） |
| Web `/gateway/*`、`/review-gateway/*` | 启用（按白名单转发） | **关闭**（返回 404） | **关闭**（返回 404） |

### 1.2 环境变量说明（全部通过环境注入，严禁提交明文凭据）

参考 `.env.example`、`docker-compose.yml` 与 `packages/application/siyu_application/settings.py`：

| 变量名 | 默认值（代码/模板） | 适用服务 | 说明 |
| --- | --- | --- | --- |
| `APP_ENV` | `local` | api / worker / web | 运行环境标识（`local` / `test` / `staging` / `prod`） |
| `DATABASE_URL` | 本机默认串 | api / worker / ops | PostgreSQL 16 连接串，格式 `postgresql+psycopg://<user>:<password>@<host>:<port>/<db>` |
| `STORAGE_DIR` | `/data/private`（compose） | api / worker / ops | 私有文件目录；数据库仅存对象键与 sha256 |
| `ALEMBIC_INI` | 仓库根 `alembic.ini` | api | 健康检查比对迁移 `head` 所用配置路径 |
| `WORKER_HEARTBEAT_STALE_SECONDS` | `30` | api | Worker 心跳超过该秒数视为 `stale` |
| `MODEL_PROVIDER` | `mock` | api / worker | 模型适配器类型；`prod` 禁止 `mock` |
| `MODEL_API_KEY` | 空（`repr=False`） | api / worker | 真实模型凭据，仅服务端安全注入，严禁入库或打印 |
| `MODEL_BASE_URL` | 空 | api / worker | 真实模型服务地址 |
| `PAYMENT_PROVIDER` | `mock` | api | 支付渠道标识；非本地环境禁止 `mock` |
| `PUBLISH_MODE` | `export` | api | 发布模式，默认仅导出发布包 |
| `ALLOW_EXTERNAL_SEND` | `false` | api / worker | 外部发送总开关，默认关闭 |
| `DEMO_TOKENS_ENABLED` | `true`（代码默认） | api | 演示令牌开关；非本地环境必须显式设为 `false` |
| `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` | 仅本地模板占位 | db / compose | 数据库凭据；非本地环境必须使用独立高强度口令 |
| `API_PORT` / `WEB_PORT` / `DB_PORT` | `8000` / `3000` / `5432` | compose | 宿主机映射端口，冲突时可覆盖 |
| `API_BASE_URL` | `http://api:8000` | web | Next.js 服务端访问 FastAPI 的内网地址 |
| `NEXT_PUBLIC_APP_ENV` | `local` | web | 前端环境标识，决定是否关闭本地演示代理 |
| `API_TOKEN` / `API_TOKEN_REVIEWER` | 仅本地演示使用 | web | 本地演示代理注入令牌；非本地环境代理关闭 |

### 1.3 角色权限矩阵（05.1）

对应 `packages/domain/siyu_domain/roles.py`：

| 角色 | 允许能力 | 明确禁止 |
| --- | --- | --- |
| `operator`（运营） | 编辑草稿、导出已审内容（`draft:edit`、`publication:export`） | 审批草稿、确认退款、改角色 |
| `reviewer`（审核人） | 批准/驳回指定修订（`review:approve`） | 改写内容、确认退款、导出外发 |
| `support`（客服） | 查看本空间脱敏订单、提交补发申请（`order:read_masked`、`delivery:resend_request`） | 查看完整买家明文、确认退款 |
| `finance`（财务） | 对账查询、确认退款（`reconciliation:read`、`refund:confirm`） | 审批内容、修改角色 |
| `admin`（管理员） | 维护角色与配置、审计查询、脱敏订单查看 | 代替财务退款或绕过审核 |
| 模型工具（Agent） | 仅生成草稿与写入步骤产物（`draft:edit`） | **无审批、修改角色、支付确认或外发权限** |

### 1.4 启动自检拦截条件与路由隔离机制（T16）

1. **应用启动自检（`Settings.assert_safe_for_startup()`）**  
   当 `APP_ENV` 不在 `{"local", "test"}` 时，`create_app()` 启动即执行安全校验，命中以下任一条立即抛出 `RuntimeError` 并中止启动：
   - `payment_provider == "mock"`（`staging` 与 `prod` 均禁止）
   - `model_provider == "mock"` 且 `app_env == "prod"`（生产禁止模拟模型）
   - `allow_external_send == true`（外发开关需负责人逐项放行）
   - `demo_tokens_enabled == true`（非本地环境禁止演示令牌）
   - 运维上线前同时人工核验：默认数据库口令已替换、私有存储不可匿名公开访问、已有宿主机端口与磁盘空间无冲突。

2. **测试与演示路由隔离机制**
   - **`/api/v1/test/*`**（`/api/v1/test/orders`、`/api/v1/test/payments`）：
     - 第一层：`apps/api/app/main.py` 仅在 `settings.is_local` 为真时调用 `app.include_router(test_payments.router)`，非本地环境的路由表与 OpenAPI 清单中完全不存在测试支付与测试下单路由。
     - 第二层：`apps/api/app/routers/test_payments.py` 内 `_ensure_local()` 在处理函数入口再次校验 `settings.is_local`，不满足直接返回 `404`。
   - **`/gateway/*`**（买家测试页服务端代理，`apps/web/app/gateway/[...path]/route.ts`）：
     - 仅在 `NEXT_PUBLIC_APP_ENV` 为 `local` 或 `test` 时启用；非本地环境所有请求直接返回 `404`（`not_found`）。
     - 启用期间亦仅按正则白名单转发买家测试链路必需的 7 个端点，其余管理接口返回 `404`。
   - **`/review-gateway/*`**（演示审核工作台代理，`apps/web/app/review-gateway/[...path]/route.ts`）：
     - 仅在 `NEXT_PUBLIC_APP_ENV` 为 `local` 或 `test` 时启用；非本地环境一律返回 `404`，禁用浏览器端 `x-demo-role` 演示角色切换。
     - 启用期间仅按「HTTP 方法 + 路径」白名单放行审核台接口。

---

## 2. 首次部署与升级发布顺序（05.2）

### 2.1 发布前检查清单（任一项未达标则保持测试环境）

- [ ] **发布单要素齐备**：已登记目标镜像标签 / Git 提交号、数据库迁移脚本清单、配置差异、上一稳定回退版本、本次发布负责人。
- [ ] **CI 全绿**（`.github/workflows/ci.yml`）：
  - `secret-scan`：无跟踪的 `.env*`、无疑似密钥/私钥头；
  - `backend`：PostgreSQL 16 空库迁移验证（`upgrade head → current → downgrade base → upgrade head`）、全量 pytest、`ops/backup.sh` 与 `ops/restore.sh` 语法及帮助检查通过；
  - `frontend`：`npm run lint` 与 `npm run build` 通过。
- [ ] **备份与隔离恢复演练通过（T15）**：已在隔离库与隔离存储目录完成还原，核对样本 A 文件 sha256、订单数、权益数与退款状态一致。
- [ ] **回归证据归档（T01–T16）**：完整结果、失败样例与复测记录已归档至 `reports/<构建号>/<运行号>/`，无硬性失败项、无缺失证据（缺证据记为「未测」）。
- [ ] **宿主机 / ECS 与准入检查**：已核查现有服务占用、CPU/内存峰值、磁盘备份空间与端口占用；负责人已核对账号权限、商品类别、展示/销售授权凭证、交付与退款方式及数据处理范围并存档日期与依据。

### 2.2 首次部署（干净环境 / 本地模拟）

```bash
cp .env.example .env
# 按目标环境填写必要环境变量（严禁将 .env 或凭据明文提交到 Git）

docker compose up -d db
docker compose run --rm api alembic upgrade head
# 仅 local / 测试演示环境执行；固定编号可幂等重跑
docker compose run --rm api python -m app.seed_demo
docker compose up -d api worker web

# 核查存活与就绪状态
curl -fsS http://127.0.0.1:${API_PORT:-8000}/health/live
curl -fsS http://127.0.0.1:${API_PORT:-8000}/health/ready
```

### 2.3 升级发布标准顺序（5 步）

1. **先备份数据库与私有存储，并验证备份可读取**：
   ```bash
   BACKUP_DIR=./var/backups \
   DATABASE_URL="postgresql+psycopg://<user>:<password>@<host>:<port>/<db>" \
   STORAGE_DIR=/data/private \
   ops/backup.sh
   ```
   确认当日 `$BACKUP_DIR/YYYYMMDD/` 下生成 `db.dump`、`storage.tar.gz`、`manifest.json`，sha256 与字节数完整；重大变更前先在隔离目标演练一次 `ops/restore.sh` 确认可读。

2. **执行兼容旧版的新增字段/表迁移**：
   迁移脚本须保持向后兼容（先扩后缩，不在旧进程在线时删列或破坏约束）：
   ```bash
   docker compose run --rm api alembic upgrade head
   docker compose run --rm api alembic current
   ```
   确认输出包含 `(head)`。

3. **更新 `api`、`worker`、`web`**：
   ```bash
   docker compose up -d --no-deps api worker web
   ```

4. **核查 `/health/ready` 四组件与日志**：
   ```bash
   curl -fsS http://127.0.0.1:${API_PORT:-8000}/health/ready
   ```
   逐项核验返回的 4 个组件（`packages/application/siyu_application/health.py`）：
   - `components.database.status == "ok"`（数据库连通）
   - `components.migrations.status == "ok"`（`alembic_version` 与代码 `head` 一致）
   - `components.storage.status == "ok"`（`STORAGE_DIR` 私有目录可写探针通过）
   - `components.worker.status == "ok"` 且 `age_seconds <= WORKER_HEARTBEAT_STALE_SECONDS`（默认 30s）
   > **注意**：`worker` 状态单独展示，不会导致 `/health/ready` HTTP 状态码变为 503；发布核查必须人工确认 `components.worker.status` 为 `"ok"`，而不是只看 HTTP 200。同时抽查 `api` / `worker` / `web` 日志无报错与凭据泄露。

5. **隔离测试工作空间只读与导出演练**：
   在隔离测试工作空间先执行只读查询与导出包验证（`PUBLISH_MODE=export`），确认正常后再由负责人按需逐项开放已获批准的能力。

### 2.4 宿主机端口冲突处理

若宿主机默认端口（Web `3000`、API `8000`、DB `5432`）被其他服务或容器占用，可通过环境变量覆写映射端口（见 `docker-compose.yml`）：

```bash
API_PORT=8100 WEB_PORT=3100 DB_PORT=55434 docker compose up -d
curl -fsS http://127.0.0.1:8100/health/ready
```

停机维护时仅停止容器并保留数据卷：

```bash
docker compose stop
```

> 严禁在未审批和未备份的情况下执行 `docker compose down -v` 或手动清空数据库卷 / 私有存储卷。

---

## 3. 30 分钟首轮观察窗口清单（05.2）

- **放行范围**：首轮仅放行 **1 个账号 + 1 个商品**，安排专人连续值守 **30 分钟**。
- **样本口径**：**若观察窗口内无实际业务流量，必须如实填写「无样本」；严禁将“零报错”等同于业务验证通过。**

| 检查项 | 核查来源 | 正常判据 | 异常信号与动作 | 观察实录（无流量填「无样本」） |
| --- | --- | --- | --- | --- |
| 1. 接口 5xx | API 日志 / 网关监控（含 `trace_id`） | 5xx 数为 0 | 出现持续 5xx → 留证并评估回滚 | |
| 2. `jobs` 任务积压 | `SELECT status, count(*) FROM jobs GROUP BY status;` | 无异常增长或长时间 `queued` / `retry_wait` | 持续积压 → 查 worker 日志、租约与下游错误 | |
| 3. Worker 心跳 | `/health/ready` `components.worker`、`worker_heartbeats` | `status == "ok"` 且 `age_seconds <= 30` | `stale` / `missing` → 重启并排查 worker | |
| 4. 重复权益 | `entitlements` 唯一约束冲突日志与同订单权益数抽查 | 每笔已付订单明细仅 1 份有效权益 | 出现重复权益 → **立即按 P0 止损** | |
| 5. 已付未交付 | `orders` 中 `status='paid'` 且 `delivery_status!='delivered'` | 数量为 0 | 超过 5 分钟未交付 → **按 P1 已付未交付处置** | |
| 6. `unknown` 发布 | `publications` 中 `status IN ('unknown','pending_verification')` | 数量为 0 | 出现即冻结重试 → **按 P1 发布结果未知处置** | |
| 7. 模型费用与预算 | `runs.cost_fen`、`steps.cost_fen` 与 `budget_fen` | 费用在单任务与日预算内 | 费用异常飙升或超预算 → **暂停生成（P2）** | |
| 8. 审核状态 | `drafts`、`reviews`、`audit_logs` | 导出/发布均对应最新已审修订，无异常 409/越权 | 发现未审流出或越权审批 → **按 P0 处置** | |

---

## 4. 应用回滚步骤与数据库恢复纪律（05.2）

### 4.1 应用回滚 5 步 SOP

1. **暂停新发布、交付与相关队列，但保留支付通知接收与去重**：停止新任务投递、对外发布与交付触发；保持支付回调接收和 `payment_events` 去重入库可用，避免丢失已支付通知。
2. **完整留证**：导出故障时段 `api` / `worker` / `web` 日志、关联 `trace_id`，以及所有受影响订单编号、发布单编号和任务编号（严禁记录用户原始凭证）。
3. **切换上一稳定镜像**：确认上一稳定版本与当前数据库结构兼容后，回切上一稳定镜像并重启 `api` / `worker` / `web`，核查 `/health/live`、`/health/ready` 与 worker 心跳。
4. **对账补偿（严禁整批重放）**：按受影响订单逐笔核对 `payment_events`、`orders`、`entitlements`、`deliveries`，仅对确认遗漏的条目做幂等补偿；**严禁整批重放外部发布、外发消息或扣款/退款请求**。
5. **复跑验证并逐步恢复**：复跑受影响路径的回归用例，经负责人确认后再逐步恢复发布、交付与队列消费。

### 4.2 数据库恢复纪律

> **核心原则**：**优先向前修复（Forward Fix）；严禁直接用旧备份快照覆盖当前交易库。**

确需恢复备份时，必须严格按以下顺序操作：

1. **审批与审计记录**：由负责人审批，确认停写窗口，并记录操作者、时间、目标对象、变更前后状态与 `trace_id`。
2. **隔离环境还原**（使用 `ops/restore.sh`，不碰当前库）：
   ```bash
   DATABASE_URL="postgresql+psycopg://<user>:<password>@<host>:<port>/<current_db>" \
   ops/restore.sh \
     --from ./var/backups/YYYYMMDD \
     --target-db ai_siyu_restore_YYYYMMDD \
     --target-storage /tmp/ai-siyu-restore-storage
   ```
   `ops/restore.sh` 内置护栏会自动校验 `manifest.json` 中 `db.dump` 与 `storage.tar.gz` 的 sha256 和字节数，默认拒绝覆盖当前 `DATABASE_URL`/`PGDATABASE` 同名库以及已存在的目标库/目录，并在恢复后打印 `orders`、`entitlements` 行数和 `alembic_version`。
3. **增量比对与一致性核验**：
   - 在隔离库与隔离存储目录中抽查关键样本的文件 sha256、订单数、权益数及退款状态（T15 口径）；
   - 比对备份时间点之后至停写时刻之间的交易增量，核对渠道订单、退款与权益状态；
   - 经负责人确认后按增量补齐/切换方案执行，切勿直接覆盖现网交易库。
4. **备份周期与恢复目标（05.3 & `ops/README.md`）**：
   - 开发期：每日运行 `ops/backup.sh`（默认保留 `BACKUP_KEEP_DAYS=7` 个日版本，数据库与私有存储同批次落盘并记录 `manifest.json`），每周执行一次隔离恢复演练。
   - 真实交易上线前：必须补充交易日志持续归档，拟定可接受数据损失窗口 **15 分钟**、恢复时长 **2 小时**，且须经隔离演练实测达标后才可作为正式服务目标。

---

## 5. 值班处置卡（05.3）

### 5.1 P0｜权限泄露或重复交付

- **判定场景**：跨工作空间/未付款/已退款越权下载、非本地环境暴露测试路由或演示令牌、同一订单重复发放有效权益或重复交付。
- **立即止损**：
  1. 立即禁用相关入口或下线受影响路由；
  2. 撤销异常权益，阻断后续下载与交付；
  3. 完整保留 `audit_logs`、访问日志与受影响对象清单。
- **范围定界与通告**：按 `workspace_id`、`trace_id` 和事件时间定位全部影响范围，上报负责人核实影响并安排必要通知。
- **修复与放行前回归**：根因修复后，**至少回归 T07（重复通知去重）、T09（越权下载拦截）、T10（退款乱序与下载撤销）及关联用例**，全部通过并签收后方可恢复服务。

### 5.2 P1｜已付未交付

- **告警阈值**：建议订单 `status='paid'` 且 `delivery_status!='delivered'` 持续超过 **5 分钟** 即触发告警。
- **标准排查链**：按 `order_id` 依次排查：
  `可信支付事件（payment_events） → 订单/队列（orders / outbox） → worker 心跳（worker_heartbeats） → 私有文件存在性与 sha256 → 权益与交付尝试（entitlements / deliveries）`
- **处置动作**：排除底层故障（如存储短暂不可读）后，**仅对确认未交付的同一权益执行补发**（调用 `POST /api/v1/orders/{order_id}/deliveries`，保持原支付状态与既有权益、不重复计款），记录恢复耗时与对账差异（对应 T12）。

### 5.3 P1｜发布结果未知（`unknown`）

- **判定场景**：对外提交超时或网络中断，发布单处于 `unknown` / `pending_verification`。
- **立即止损**：**立即冻结对应账号与该商品/草稿版本的再次提交**（自动重试提交次数保持为 0）。
- **人工核对与收口**：
  1. 运营登录对应渠道后台，按发布时间与内容核对作品列表；
  2. 若作品已实际存在，通过回填接口补录作品 ID 与回执（`POST /api/v1/publications/{id}/confirm`）；
  3. 仅在明确确认渠道侧发布失败时，才允许重建发布任务；
  4. 仍无法明确结果时升级负责人人工决策（对应 T06）。

### 5.4 P2｜生成异常

- **排查顺序**：检查 `steps` / `runs` 中的模型错误码、输入文件大小与缺页标记、费用上限（`cost_fen` / `budget_fen`）和提示词版本。
- **处置动作**：
  - 触发预算上限：立即暂停生成队列并复核调用量；
  - 结构/格式校验失败：按约定最多自动修复一次，仍失败转人工处理；
  - **排障边界**：临时切换 `MODEL_PROVIDER=mock` 仅用于排查流程问题，**模拟生成的草稿严禁进入真实发布**。

### 5.5 故障复盘记录模板

> **脱敏红线**：复盘记录、工单与任何修改说明中，**严禁写入用户原始凭证、买家完整明文标识、API 密钥或数据库口令**。

| 字段 | 记录内容 |
| --- | --- |
| 发现时间（UTC / 本地） | `____` |
| 故障级别与关联 `trace_id` | `____` |
| 影响范围（工作空间 / 订单数 / 账号） | `____` |
| 止损动作与完成时间 | `____` |
| 根因分析 | `____` |
| 恢复证据（日志 / 对账 / 回归路径） | `____` |
| 新增回归用例编号 | `____` |
| 整改项、负责人与期限 | `____` |

---

## 6. 当前已知问题与未决阻塞清单

以下为截至当前版本已核实的客观事实与未决项，放行前须逐项确认状态：

1. **真实模型尚未接入**：当前运行配置使用 `MODEL_PROVIDER=mock`；真实模型提供方尚未确定与接入，样本 A–E 各 3 次（共 15 次）真实模型质量评测与单篇真实成本统计尚未执行。
2. **中文图卡渲染已升级（`pillow-cjk-v2`）**：发布包 4 张 1080×1440 图卡现由 Pillow + CJK 字体（macOS 系统字体 / 容器 `fonts-wqy-zenhei`）渲染真实中文标题与要点；正式运营前可按视觉需求继续微调版式或接入品牌字库。
3. **PDF 解析库选型偏差（PyMuPDF → `pypdf`）**：飞书分册 10 原规划采用 PyMuPDF；因构建环境 PyMuPDF 轮子下载超时，M02 改用 `pypdf`（仍支持无文本扫描页标记 `is_missing`），需负责人书面确认是否接受该偏差。
4. **真实渠道、真实收款与外发均未获批且保持关闭**：小红书等真实发布渠道、真实支付商户及外部消息发送均未取得准入审批；默认保持 `PUBLISH_MODE=export`、`ALLOW_EXTERNAL_SEND=false`、`PAYMENT_PROVIDER=mock`（仅限本地/测试环境），严禁自动公开发帖、触发真实收款或对外发送消息。

> 说明：飞书分册 10 提及的 `Agent-Commerce-Starter.zip` 经负责人确认不存在；系统已直接完整实现正式架构，不再视其为阻塞项。
---

## 7. 最终验收签收表模板（06.4 & 04.3）

> **填写纪律**：当前状态为 **未执行 / 待签收**。**不得将预期结果填为实测值**；缺少可追溯证据路径的项一律记为 **未测**。T01–T16 任一失败，或出现外发越权、未授权销售、重复发放、退款后仍可下载、跨用户泄露任一情形，必须立即停止发布。

### 7.1 评测与回归汇总（对应 04.3 报告模板）

| 项目 | 实测填写（留白，禁止填预期值） |
| --- | --- |
| 构建号 | `____` |
| Git 提交号 | `____` |
| 数据集版本 | `____` |
| 模型及提示词版本 | `____` |
| 执行人 | `____` |
| T01–T16 统计（通过 / 失败 / 未测） | `____ / ____ / ____` |
| 生成质量均分（仅计真实模型应生成样例；建议 ≥ 85） | `____` |
| 每篇平均费用 | `____` |
| 证据目录（`reports/<构建号>/<运行号>/`） | `____` |
| 缺陷清单与复测结果 | `____` |
| 发布结论（放行 / 暂缓 / 保持测试环境） | `____` |

### 7.2 最终验收签收表（对应 06.4 最终验收记录）

| 签收项 | 填写 / 签字（留白） |
| --- | --- |
| 发布版本（Tag / Commit） | `____` |
| 技术负责人（签字与日期） | `____` |
| 运营负责人（签字与日期） | `____` |
| 评测报告链接 / 路径 | `____` |
| 备份恢复记录（T15 演练日期、批次、证据路径） | `____` |
| 渠道准入依据（账号权限、类目、授权凭证核查日期与依据） | `____` |
| 已知问题与风险接受说明 | `____` |
| 批准放行范围（例如：仅测试环境 / 单账号单商品观察） | `____` |
| 复查日期 | `____` |
