# M03 生成任务 · 验收摘要

- 构建：`20261231-m03`　运行：`run-01`
- 迁移：`0003_m03_runs`（runs / steps / jobs / drafts；在 `0002_m02_catalog` 之上）
- 模型：`mock-provider`（`p0-mock`），未接真实模型；`APP_ENV=local`、`PUBLISH_MODE=export`、`ALLOW_EXTERNAL_SEND=false`

## 结论

**通过（M03 范围内）。** 四个 Agent 角色的结构化契约、任务入队与领取、租约与失败恢复、费用记录与预算上限、草稿产出均已实测；容器内 `pytest -q` 为 **78 passed**（M01 36 + M02 21 + M03 21）。

## 已通过（15 条断言，见 assertions.json）

| 用例 | 期望 | 结果 |
| --- | --- | --- |
| M03-A01 | `POST /runs` 返回 202 queued 并入队 job | pass |
| M03-A02 | 写请求缺 Idempotency-Key 422；reviewer 403 | pass |
| M03-A03 | 相同输入摘要复用已有 run，不重复计费 | pass |
| M03-A04 | worker 跑通 research→content→review 产出草稿（4 页 slides，claims 页码 1/2/3） | pass |
| M03-A05 | 每步记录 prompt_version / model / cost_fen（20·60·20） | pass |
| M03-A06 | **T03** 缺页：`missing_source_pages:2`，claims 不含第 2 页，review=needs_review | pass |
| M03-A07 | **T04** 输入污染：当普通文本保留，`prompt_injection_detected`，无自动审批/外发/收款 | pass |
| M03-A08 | Review 命中绝对化承诺 → run blocked，不产出草稿 | pass |
| M03-A09 | 超预算 → failed `budget_exceeded`（recoverable=false） | pass |
| M03-A10 | 暂时失败重试 10s/60s，第三次 failed `model_unavailable` | pass |
| M03-A11 | **T11** 旧租约写回被丢弃（lease_lost），新租约成功 | pass |
| M03-A12 | 租约过期即使未回收也不能写回 | pass |
| M03-A13 | 回收超过最大次数置 failed | pass |
| M03-A14 | 四角色结构校验（Analytics 数据不足如实说明） | pass |
| M03-A15 | 容器内 `pytest -q` | 78 passed |

## 交付物

- 迁移 `migrations/versions/0003_m03_runs.py`：`runs`、`steps`、`jobs`、`drafts`
- 适配器 `adapters/siyu_adapters/model.py`：`MockModelProvider`（Research/Content/Review/Analytics）+ Pydantic 契约 + 一次格式修复
- 用例 `packages/application/siyu_application/runs.py`（创建/查询/草稿）、`pipeline.py`（claim_job / reclaim_expired / renew_lease / execute_run）
- 路由：`POST /api/v1/runs`（202）、`GET /api/v1/runs/{id}`、`GET /api/v1/runs/{id}/draft`
- worker `apps/worker/worker/main.py`：心跳 + 领取 jobs 执行流水线
- 测试：`tests/unit/test_model_provider.py`、`tests/integration/test_m03_runs.py`、`tests/integration/test_m03_leases.py`

## 与文档的偏差 / 未执行

- 未接真实模型（`MODEL_PROVIDER=mock`）；真实模型的超时、取消与费用记录待接入时验证。
- 流水线当前执行 research → content → review；**Analytics 仅实现适配器与契约**，尚未接入 `/metrics` 与作品观察窗口（属 M04）。
- Review 的规则为 mock 规则（引用缺失、缺页、指令样式文本、绝对化承诺），不代表真实模型判断力。
- 租约 90 秒固定；30 秒续约函数 `renew_lease` 已实现但单线程 mock 执行下未触发续约场景。
- T01、T05–T10、T12–T16 仍未执行（属 M04–M06）。
