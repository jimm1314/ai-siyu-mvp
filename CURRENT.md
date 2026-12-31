# CURRENT

最后更新：2026-12-31

## 本次进度

- **M01 基础服务（已完成，commit 61b2d92）**：健康检查、身份与角色、幂等与版本冲突、审计、worker 心跳、Compose、Next.js 工作台。
- **M02 商品版本（已完成）**：资料上传/解析/去重、来源页证据、授权拦截（T02 口径）、商品与版本递增、版本锁定、版本预览。
  - 迁移 `0002_m02_catalog`（assets / asset_pages / products / product_versions / product_assets）
  - 授权规则 `packages/domain/siyu_domain/rights.py`：`sales_not_granted / rights_expired / evidence_missing`
  - 解析适配器 `adapters/siyu_adapters/parser.py`（pypdf；无文本页标记缺失）
  - 测试 **57 passed**（M01 36 + M02 21）；证据 `reports/20261231-m02/run-01/`
- ThinkRail spec graph：`goal-and-requirements.md`、`ARCHITECTURE.md`（draft）。

## 下一步

1. M03 生成任务：四个 Agent 角色（Research/Content/Review/Analytics）、结构校验、jobs 租约、费用记录、失败恢复；先 mock 再真实模型；补 T03、T04、T11。
2. M04 内容审核：逐页预览、驳回、修订、发布包导出、回填、指标导入。
3. M05 模拟交易：买家测试页、事件去重、退款、授权下载。
4. 补 `.github/workflows` CI；`Agent-Commerce-Starter.zip` 仍未入库。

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
