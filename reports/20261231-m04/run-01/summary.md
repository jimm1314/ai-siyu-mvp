# M04 内容审核 · 验收摘要

- 构建：`20261231-m04`　运行：`run-01`
- 迁移：`0004_m04_review`（reviews / publications / metrics；drafts 增加 `approved_revision`）
- 环境：`APP_ENV=local`、`MODEL_PROVIDER=mock`、`PUBLISH_MODE=export`、`ALLOW_EXTERNAL_SEND=false`

## 结论

**通过（M04 范围内）。** 草稿审核、驳回、修订（版本递增 + 旧审批失效）、发布包导出、回填与人工核对、指标导入均已实测；容器内 `pytest -q` 为 **129 passed, 2 skipped**（2 个 skip 是需 `pg_dump` 的备份/恢复实测，本机无 pg_dump）。

## 已通过（13 条断言）

| 用例 | 期望 | 结果 |
| --- | --- | --- |
| M04-A01 | 审核通过写入 `approved_revision` | pass |
| M04-A02 | 驳回必须填写 reason | pass |
| M04-A03 | **T05** 修订 2 后批准修订 1 → 409，修订 2 仍 draft | pass |
| M04-A04 | 修订使旧审批失效（status→draft、approved_revision 清空、hash 变化） | pass |
| M04-A05 | 未审批草稿导出 → 409 `draft_not_approved` | pass |
| M04-A06 | 导出前复查授权（过期/缺失 → 409 `sales_rights_blocked`，无 publication） | pass |
| M04-A07 | 发布包 ZIP：manifest.json / title.txt / body.txt / tags.txt / 01–04.png（PNG 1080×1440） | pass |
| M04-A08 | manifest 不含授权凭证、审核人、用户信息 | pass |
| M04-A09 | 同 scope 重复 prepare 返回 200 `reused:true` | pass |
| M04-A10 | **T06** 提交超时 → `unknown`；仅 `manual_verified:true` 才可 `confirmed` | pass |
| M04-A11 | **T14** 指标重复导入只保留一行并更新快照 | pass |
| M04-A12 | **T14** `source=test` 不进入真实转化；仅 test 时 `only_test_data:true` | pass |
| M04-A13 | 容器内 `pytest -q` | 129 passed, 2 skipped |

## 交付物

- `adapters/siyu_adapters/cards.py`：纯 Python PNG 卡片渲染（`template-block-v1`，无 Pillow 依赖）
- `packages/application/siyu_application/{review,publications,metrics}.py`
- `apps/api/app/routers/{review,publications,metrics}.py`：
  - `POST /api/v1/drafts/{id}/review`、`POST /api/v1/drafts/{id}/revise`、`GET /api/v1/drafts/{id}`
  - `POST /api/v1/publications/prepare`、`POST /api/v1/publications/{id}/confirm`、`GET /api/v1/publications/{id}`
  - `POST /api/v1/metrics`、`GET /api/v1/metrics/summary`
- 测试：`tests/integration/test_m04_{review,publications,metrics}.py`（22 项）

## 已知限制

- PNG 卡片为模板色块 + 页码（无中文字形渲染），正式版应由浏览器/模板渲染中文图卡；`manifest.json` 标注 `renderer: template-block-v1`。
- 发布包 ZIP 固定 1980-01-01 时间戳以保证可复现。
- T15 备份恢复实测需 `pg_dump`（本机未安装，测试 skip）。
