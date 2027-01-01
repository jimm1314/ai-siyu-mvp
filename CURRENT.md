# CURRENT

最后更新：2026-12-31

## 本次进度

- **M01 基础服务（已完成，commit 61b2d92）**：健康检查、身份与角色、幂等与版本冲突、审计、worker 心跳、Compose、Next.js 工作台。
- **M02 商品版本（已完成）**：资料上传/解析/去重、来源页证据、授权拦截（T02 口径）、商品与版本递增、版本锁定、版本预览。
  - 迁移 `0002_m02_catalog`（assets / asset_pages / products / product_versions / product_assets）
  - 授权规则 `packages/domain/siyu_domain/rights.py`：`sales_not_granted / rights_expired / evidence_missing`
  - 解析适配器 `adapters/siyu_adapters/parser.py`（pypdf；无文本页标记缺失）
  - 测试 **57 passed**（M01 36 + M02 21）；证据 `reports/20261231-m02/run-01/`
- **M03 生成任务（已完成，mock 模型）**：四角色适配器与结构校验、`POST /api/v1/runs` 入队、worker 领取与租约、重试 10s/60s、预算上限、草稿产出；T03 缺页标记、T04 输入污染、T11 旧租约写回丢弃已覆盖。
  - 迁移 `0003_m03_runs`（runs / steps / jobs / drafts）
  - 测试 **78 passed**（M01 36 + M02 21 + M03 21）；证据 `reports/20261231-m03/run-01/`
- **M04 内容审核（已完成，commit d34e4e4）**：审核/驳回、修订（revision 递增 + 旧审批失效）、发布包 ZIP、回填与人工核对、指标导入；T05/T06/T14 通过；后续补充前端审核工作台 `/review`、`/metrics` 与 `GET /api/v1/drafts`（commit `3e838f0`）。
- **M05 模拟交易（已完成，commit d34e4e4）**：测试下单、支付事件去重、金额不符转对账、退款乱序、授权下载、交付恢复、版本固定；T07–T10/T12/T13 通过；后续补充买家测试页 `/buyer` 与仅 `local|test` 生效的代理路由（commit `3e838f0`）。
- **M06 联调与放行（本地模拟基线已完成）**：
  - CI（`.github/workflows/ci.yml`，已对齐 `postgresql-client-16` 16.16，GitHub Actions 全绿）与 `ops/backup.sh` / `ops/restore.sh`。
  - **T01** 全链路串行与重启持久化测试（`tests/integration/test_m06_e2e_t01.py`）。
  - **T15** PostgreSQL 16.16 备份与隔离恢复专项演练（`tests/integration/test_m06_t15_backup_restore.py`，样本 A 订单/权益/退款/交付文件 sha256 及隔离 API 下载实测一致）。
  - **T16** 环境隔离专项验证（`tests/integration/test_m06_t16_env_isolation.py`）并补齐 `identity.py` / `deps.py` 在非 `local|test` 或 `demo_tokens_enabled=false` 时直接拒绝 `DEMO_TOKENS` 的守卫。
  - 成本复盘与证据汇总脚本 `ops/m06_cost_and_eval_summary.py`、部署/回滚/值班手册 `docs/DEPLOYMENT_AND_ROLLBACK.md`。
  - 全量后端测试 **150 passed**（带 PG 16.16 工具链，0 failed / 0 skipped）；T01–T16 模拟基线 **16 / 16 全部归档 pass**；证据 `reports/20261231-m06/run-01/`。
- ThinkRail spec graph：`goal-and-requirements.md`、`ARCHITECTURE.md`（draft）。

## 下一步（依赖外部条件或负责人确认）

1. 确认真实模型提供方并接入真实模型适配器（当前 `MODEL_PROVIDER=mock`），随后执行 A–E × 3 = 15 次真实模型评测、生成质量评分（>=85）与 5 组人工效率对比。
2. 将纯 Python PNG 占位图卡（`template-block-v1`）替换为支持中文字形排版的浏览器/模板渲染。
3. 放入 `Agent-Commerce-Starter.zip` 至 `examples/local-demo/` 并跑通示例 8 项测试。
4. 负责人确认技术偏差（`PyMuPDF → pypdf`、`uv + uv.lock`）与真实渠道准入；确认前真实发布、真实收款、外部发送保持关闭。

## 阻塞 / 偏差

- 本机 3000/8000 被其他项目容器占用：本地演示用 `API_PORT=8100 WEB_PORT=3100 DB_PORT=55434`。
- 分册 10 规划用 PyMuPDF；本环境 PyMuPDF 轮子下载超时，M02 改用 **pypdf 7.4.2**（接口隔离在 `adapters/siyu_adapters/parser.py`），待负责人确认是否接受。
- 真实模型提供方未定（当前 `MODEL_PROVIDER=mock`）。
- `Agent-Commerce-Starter.zip` 未提供，`examples/local-demo/` 仍为空。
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
