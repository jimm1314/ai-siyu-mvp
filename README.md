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
- [ ] 导入 `Agent-Commerce-Starter.zip` 并跑通示例测试
- [ ] M01 基础服务
- [ ] M02 商品版本
- [ ] M03 生成任务
- [ ] M04 内容审核
- [ ] M05 模拟交易
- [ ] M06 联调与放行
