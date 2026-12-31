# M05 模拟交易 · 验收摘要

- 构建：`20261231-m05`　运行：`run-01`
- 迁移：`0005_m05_trade`（orders / order_items / payment_events / entitlements / deliveries）
- 环境：`APP_ENV=local`、`PAYMENT_PROVIDER=mock`、`ALLOW_EXTERNAL_SEND=false`

## 结论

**通过（M05 范围内）。** 测试下单、支付事件去重、金额校验、退款乱序、授权下载、交付恢复与版本固定均已实测；容器内 `pytest -q` 为 **129 passed, 2 skipped**。

## 已通过（13 条断言）

| 用例 | 期望 | 结果 |
| --- | --- | --- |
| M05-A01 | 测试下单创建 pending 订单与明细（引用固定版本） | pass |
| M05-A02 | 同 `external_order_id` 复用订单 | pass |
| M05-A03 | 未锁定版本下单 → 422 | pass |
| M05-A04 | **T07** 同事件并发 10 次 → 1 事件 / 1 权益 / 1 成功交付 | pass |
| M05-A05 | **T07** 不同 event_id 同订单 paid → `already_paid`，仍 1 权益 | pass |
| M05-A06 | **T08** 金额/币种不符 → `reconciliation_required`，权益 0，禁止自动补差 | pass |
| M05-A07 | **T09** 未付款 / 他人 buyer / 缺 buyer 下载 → 403 且无文件字节 | pass |
| M05-A08 | **T10** 退款后重放 paid → 订单仍 refunded，权益 revoked，下载 403 | pass |
| M05-A09 | **T12** 交付失败可重试且订单保持 paid；金额与事件数不变 | pass |
| M05-A10 | **T13** 买 v1 后建 v2，下载仍为 v1 文件 | pass |
| M05-A11 | 财务退款接口（`REFUND_CONFIRM`），重复退款 `already_refunded` | pass |
| M05-A12 | 订单详情脱敏（buyer 前 4 位 + `***`），日志不含凭证 | pass |
| M05-A13 | 容器内 `pytest -q` | 129 passed, 2 skipped |

## 交付物

- `packages/application/siyu_application/{orders,payments,delivery}.py`
- `apps/api/app/routers/orders.py`（`POST/GET /api/v1/test/orders` 之外的下单/订单/交付/退款/下载路由）
- `apps/api/app/routers/test_payments.py`（`POST /api/v1/test/orders`、`POST /api/v1/test/payments`，**仅 local/test 环境注册**，另有路由内自检双保险）
- 测试：`tests/integration/test_m05_{orders,payments,delivery}.py`（20 项）

## 实现要点

- 同订单支付事件用 `SELECT ... FOR UPDATE` 行锁串行化，锁内按 `(workspace, channel, merchant, event_id)` 查重；`payment_events` 唯一约束兜底并发。
- 权益唯一约束 `(order_item_id, type)` + 复用；交付重试 `attempt = max + 1`，不改支付状态、不改金额、不新建支付事件。
- `POST /orders/{id}/deliveries` 使用 `Idempotency-Key`：同键回放上次结果，重试交付需换新键。
