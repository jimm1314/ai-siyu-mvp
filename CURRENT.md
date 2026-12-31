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
- **M04 内容审核（已完成）**：审核/驳回、修订（revision 递增 + 旧审批失效）、发布包 ZIP、回填与人工核对、指标导入；T05/T06/T14 通过。
- **M05 模拟交易（已完成）**：测试下单、支付事件去重、金额不符转对账、退款乱序、授权下载、交付恢复、版本固定；T07–T10/T12/T13 通过。
- **工程化**：CI（`.github/workflows/ci.yml`）、`ops/backup.sh`、`ops/restore.sh`；测试 129 passed, 2 skipped（skip 为需 pg_dump 的备份/恢复实测）。
- ThinkRail spec graph：`goal-and-requirements.md`、`ARCHITECTURE.md`（draft）。

## 下一步

1. M06 联调与放行：T15 备份恢复演练（需 pg_dump）、T16 生产配置检查、完整回归与成本复盘。
2. 真实模型适配器接入（当前 `MODEL_PROVIDER=mock`）。
3. PNG 卡片替换为浏览器/模板渲染的中文图卡；`Agent-Commerce-Starter.zip` 仍未入库。

## 阻塞 / 偏差

- 本机 3000/8000 被其他项目容器占用：本地演示用 `API_PORT=8100 WEB_PORT=3100 DB_PORT=55434`。
- 分册 10 规划用 PyMuPDF；本环境 PyMuPDF 轮子下载超时，M02 改用 **pypdf**，待负责人确认是否接受。
- 真实模型提供方未定（当前 `MODEL_PROVIDER=mock`）。
- 首次 GitHub 推送仍需本机登录授权（已成功 push 61b2d92）。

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
