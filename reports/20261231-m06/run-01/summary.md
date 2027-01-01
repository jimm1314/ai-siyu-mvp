# M06 联调与放行 · 验收摘要（本地模拟基线）

- 构建：`20261231-m06`　运行：`run-01`
- 数据集：样本 A–E 确定性测试夹具（`tests/fixtures/sample_a.pdf`、`tests/fixtures/sample_d.pdf` 及内存构造样本）
- 模型及提示词：`mock-provider`（`prompt_version=p0-mock`；真实模型未接入）
- 迁移：`0005_m05_trade (head)`（23 张表，空库 `upgrade → current → downgrade base → upgrade` 往返通过）
- 环境：`APP_ENV=local`、`MODEL_PROVIDER=mock`、`PAYMENT_PROVIDER=mock`、`PUBLISH_MODE=export`、`ALLOW_EXTERNAL_SEND=false`

## 结论

**本地模拟基线通过（暂缓生产放行）。**

- **T01–T16 自动化流程验收（本地模拟基线）**：**16 / 16 全部通过**，全量后端回归测试 **150 passed, 0 failed, 0 skipped**（含 PostgreSQL 16.16 真实备份/隔离恢复演练、T01 完整生命周期与重启持久化、T16 路由清单与生产演示令牌拦截）。
- **生产放行结论**：**保持本地/测试模拟模式，暂不开启真实发布、真实收款或外部发送。** 原因：真实模型尚未接入，15 次真实模型评测、生成质量评分（>=85）、5 组人工效率对比、中文图卡渲染、`Agent-Commerce-Starter.zip` 接入与真实渠道准入均未执行。

## 本轮修复的放行前缺陷

- **T16 演示令牌鉴权守卫缺口（P0）**：此前 `packages/application/siyu_application/identity.py::authenticate` 仅按 `token_hash` 查表，若非 local 环境数据库残留 `seed_demo` 用户，本地演示令牌仍可能通过鉴权。现已在 `authenticate(..., allow_demo_tokens=...)` 与 `apps/api/app/deps.py::get_principal` 强制按 `settings.is_local and settings.demo_tokens_enabled` 拒绝全部 `DEMO_TOKENS`，并通过 `test_t16_prod_rejects_demo_tokens_for_orders_and_delivery` 实测拦截返回 401。
- **前端本地代理环境守卫**：`apps/web/app/gateway/[...path]/route.ts` 与 `apps/web/app/review-gateway/[...path]/route.ts` 已强制仅在 `NEXT_PUBLIC_APP_ENV=local|test` 生效，非本地环境直接返回 404。

## 已通过（M06 10 条断言）

| 用例 | 范围 | 结果 | 证据 |
| --- | --- | --- | --- |
| M06-A01 | **T01** 正常链路完整串行回归（样本 A） | pass | `tests/integration/test_m06_e2e_t01.py` |
| M06-A02 | **T01** 服务重启持久化验证 | pass | `tests/integration/test_m06_e2e_t01.py` |
| M06-A03 | **T15** PostgreSQL 16.16 备份与隔离恢复演练（抽查样本 A） | pass | `tests/integration/test_m06_t15_backup_restore.py` |
| M06-A04 | **T16** prod/staging 路由清单不含 `/api/v1/test/*` 及路由内自检 | pass | `tests/integration/test_m06_t16_env_isolation.py` |
| M06-A05 | **T16** prod 拒绝演示令牌访问 `/me`、交付与下载（401） | pass | `tests/integration/test_m06_t16_env_isolation.py` |
| M06-A06 | **T16** 启动自检阻止 7 组危险 prod/staging 配置 | pass | `tests/integration/test_m06_t16_env_isolation.py` |
| M06-A07 | 空库 Alembic `upgrade → current → downgrade base → upgrade` | pass | `logs/migration-roundtrip.log` |
| M06-A08 | 全量后端 pytest（含 PG 16.16 真实备份恢复） | 150 passed | `logs/pytest-m06.log` |
| M06-A09 | Mock 成本复盘与 T01–T16 证据汇总脚本 | pass | `logs/cost-eval-summary.md` |
| M06-A10 | 部署说明、回滚手册与 P0/P1/P2 值班处置卡 | pass | `docs/DEPLOYMENT_AND_ROLLBACK.md` |

## 成本复盘（仅 Mock 占位估算）

- `research`：20 分（¥0.20）
- `content`：60 分（¥0.60）
- `review`：20 分（¥0.20）
- **单篇生成合计**：**100 分（¥1.00/篇）**（`analytics` 10 分占位未接入生成流水线）。
- **重要声明**：上述数值来自 `adapters/siyu_adapters/model.py::ROLE_COST_FEN`（`p0-mock`），仅用于验证费用记账与预算熔断逻辑；**真实单篇成本须在真实模型接入并完成 A–E × 3 = 15 次实测后重新核定**。

## 未执行项与外部阻塞（不计入已完成）

| 项目 | 当前状态 | 原因 / 前置条件 |
| --- | --- | --- |
| 真实模型 15 次评测（A–E × 3）与超时/取消实测 | 未执行 | 真实模型提供方（DSH / Pi / 直接模型）待确认，当前 `MODEL_PROVIDER=mock` |
| 生成质量人工/自动评分（目标均分 >=85） | 未执行 | 依赖真实模型产出 |
| 效率验证（5 组选题手工 vs 辅助，节时 30% 目标） | 未执行 | 需真实模型与运营实操记录 |
| 中文图卡排版渲染 | 未完成 | 当前发布包 PNG 为纯 Python 色块+页码（`template-block-v1`），无中文字形 |
| `Agent-Commerce-Starter.zip` 与示例 8 项测试 | 外部阻塞 | 仓库内未提供压缩包，`examples/local-demo/` 为空 |
| PyMuPDF → `pypdf 7.4.2` 技术选型偏差 | 待确认 | 本环境 PyMuPDF 轮子下载超时，已通过 `adapters/siyu_adapters/parser.py` 隔离 |
| 真实渠道准入与上线签收 | 未执行 | 真实发布、真实收款、外部发送保持关闭；签收表见 `docs/DEPLOYMENT_AND_ROLLBACK.md` |
