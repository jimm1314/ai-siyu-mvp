# ai-siyu-mvp

> 小红书、抖音等平台的备考资料运营 MVP。

当前状态：**V0.1 设计基线已完成，代码从 M01 开始实现。真实发布和真实收款保持关闭。**

## 项目简介

一个人借助 Agent 持续经营备考资料：上传原创资料 → 生成商品草稿与图文 → 人工审核 → 导出发布包 → 模拟付款与交付 → 退款与运营复盘。

首版只做一个工作空间、一个渠道（小红书，仅导出素材）、一个模拟店铺。产品方案、接口约定、验收用例与运营 SOP 以飞书知识库为准：

- [AI 备考资料运营平台｜MVP 开发、发布与商业验证方案](https://bcnq7hk3oks4.feishu.cn/wiki/FviDwMiYCihyVPkh3YocZaSenoh)

## 目标技术栈

- 正式前端：Next.js App Router + TypeScript
- 正式后端：Python 3.12 + FastAPI + Pydantic v2 + SQLAlchemy 2 + Alembic + PostgreSQL
- 任务：独立 Python worker + PostgreSQL jobs（租约）
- 本地示例：Agent-Commerce-Starter（单进程 FastAPI + SQLite + 原生 HTML/JS）
- 部署：Docker Compose（web / api / worker / db）

## 仓库结构

```text
apps/web                  # Next.js 管理后台与买家测试页
apps/api                  # FastAPI 路由、输入校验、响应
apps/worker               # 独立进程：领取任务、租约、调用模型、渲染与打包
packages/domain           # 纯业务规则：状态机、版本、审批、权限、错误码
packages/application      # 用例编排与事务边界（api 与 worker 共用）
packages/persistence      # SQLAlchemy models / repositories / session
adapters                  # 模型、存储、支付、发布、文件解析的可替换实现
prompts                   # Research / Content / Review / Analytics 提示词版本
migrations                # Alembic 唯一迁移历史
evals                     # A–E 样例、模型质量评分器、基线
tests                     # 跨服务集成与 T01–T16 验收测试
reports                   # 构建/运行证据（manifest、summary、assertions、steps）
ops                       # 备份、恢复、发布与回滚脚本
examples/local-demo       # Agent-Commerce-Starter 示例（待导入）
docs                      # 工程约定与飞书文档索引
```

## 当前进度

- [x] 仓库初始化与目录骨架
- [x] M01 基础服务（健康检查、身份与角色、迁移、种子、worker 心跳、Compose 与 Web 工作台）
- [ ] 导入 `Agent-Commerce-Starter.zip` 并跑通示例测试（仓库内仍缺该文件）
- [x] M02 商品版本（上传/解析/去重、授权拦截 T02、版本递增与锁定、版本预览）
- [x] M03 生成任务（四角色 mock 适配器、jobs 租约、重试、预算、T03/T04/T11）
- [x] M04 内容审核（审核/驳回、修订版本递增、发布包 ZIP、T05/T06/T14）
- [x] M05 模拟交易（下单、支付去重、退款、授权下载、T07–T10/T12/T13）
- [ ] M06 联调与放行

## 快速开始（本地模拟）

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

本机 3000/8000 被占用时：`API_PORT=8100 WEB_PORT=3100 DB_PORT=55434 docker compose up -d`。
演示令牌仅本地有效（`local-demo-<role>-token`，role ∈ operator/reviewer/support/finance/admin），非 local 环境启动自检会拒绝。

验收证据：M01 `reports/20261231-m01/run-01/summary.md`；M02 `reports/20261231-m02/run-01/summary.md`；M03 `reports/20261231-m03/run-01/summary.md`；M04 `reports/20261231-m04/run-01/summary.md`；M05 `reports/20261231-m05/run-01/summary.md`。
