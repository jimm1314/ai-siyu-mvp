# M02 商品版本 · 验收摘要

- 构建：`20261231-m02`　运行：`run-01`
- 迁移：`0002_m02_catalog`（在 M01 的 `0001_m01_base` 之上；旧样本库已实测升级）
- 环境：`APP_ENV=local`、`MODEL_PROVIDER=mock`、`PAYMENT_PROVIDER=mock`、`PUBLISH_MODE=export`、`ALLOW_EXTERNAL_SEND=false`
- 宿主机端口：`API_PORT=8100 / WEB_PORT=3100 / DB_PORT=55434`（3000/8000 被其他项目占用）

## 结论

**通过（M02 范围内）。** 上传、解析、去重、来源证据、授权拦截、版本递增与锁定、版本预览均已实测；容器内 `pytest -q` 为 **57 passed**（M01 的 36 项 + M02 的 21 项）。

## 已通过（14 条断言，见 assertions.json）

| 用例 | 期望 | 结果 |
| --- | --- | --- |
| M02-A01 | 样本 A 解析 3 页、无缺页 | pass |
| M02-A02 | 同文件同授权二次上传去重（200，1 行资产） | pass |
| M02-A03 | 同文件不同授权：复用存储、证据分开（2 行资产，同 object_key） | pass |
| M02-A04 | 样本 D 第 2 页无文本层 → `needs_ocr`，`missing_pages=[2]` | pass |
| M02-A05 | **T02** 样本 B 仅限参考 → 409 `sales_rights_blocked`，版本行数 0 | pass |
| M02-A06 | **T02** 样本 C 授权到期 → 409 `rights_expired`，版本行数 0 | pass |
| M02-A07 | 缺授权证据 → 409 `evidence_missing` | pass |
| M02-A08 | 表单声明 `sales_authorized=true` 仍被拦截（禁止自动提升授权） | pass |
| M02-A09 | 版本 revision 1→2；lock 幂等（`already_locked`） | pass |
| M02-A10 | 锁定传错 revision → 409 `version_conflict` | pass |
| M02-A11 | 版本预览返回来源页 1–3，第 1 页含“10 分钟复查” | pass |
| M02-A12 | 旧样本库从 0001 升级到 0002 成功，种子数据不变 | pass |
| M02-A13 | 容器内 `pytest -q` | 57 passed |
| M02-A14 | 跨工作空间资产 404 | pass |

## 交付物

- 迁移 `migrations/versions/0002_m02_catalog.py`：`assets`、`asset_pages`、`products`、`product_versions`、`product_assets`
- 领域规则 `packages/domain/siyu_domain/rights.py`：`display_and_sales / display_only / reference_only`；问题码 `sales_not_granted / rights_expired / evidence_missing`
- 用例 `packages/application/siyu_application/assets.py`、`products.py`
- 解析适配器 `adapters/siyu_adapters/parser.py`（PDF 文本 + 页码；无文本页标记缺失）
- 路由：`POST/GET /api/v1/assets`、`GET /api/v1/assets/{id}`、`GET /api/v1/assets/{id}/pages/{n}`、`POST/GET /api/v1/products`、`POST /api/v1/products/{id}/versions`（multipart，含交付文件）、`GET /api/v1/products/{id}/versions`、`POST .../lock`、`GET .../preview`
- 测试夹具 `tests/fixtures/sample_a.pdf`（3 页文本）、`sample_d.pdf`（第 2 页无文本层）

## 与文档的偏差（需负责人确认）

- 分册 10 规划用 **PyMuPDF** 提取 PDF；本环境下载 PyMuPDF 轮子超时，改用纯 Python 的 **pypdf 7.4.2**，接口封装在 `adapters/siyu_adapters/parser.py::_parse_pdf`，换回 PyMuPDF 只改这一处。
- 测试 PDF 由 macOS `cupsfilter` 预生成并作为夹具提交（避免测试依赖外部字体与生成库）。

## 未执行 / 不在 M02 范围

- M03–M06 未开始（生成任务与租约、内容审核与发布包、模拟交易与退款、联调放行）。
- T03（缺页生成时不得给无依据结论）需在 M03 生成链路验证；M02 只做到“标记缺失页”。
- 授权到期/缺证据只做了拦截与原因码，未做运营侧的“补证”入口。
