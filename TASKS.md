# TASKS

状态：未开始 / 进行中 / 已完成 / 阻塞。任务细化自飞书分册 06。

| 任务 | 范围 | 依赖 | 验收与证据 | 状态 |
| --- | --- | --- | --- | --- |
| M01 基础服务 | 仓库目录、环境示例、健康检查、身份与角色、迁移、种子脚本 | — | 空环境启动日志；重启后数据可查 | 已完成（2026-12-31，见 `reports/20261231-m01/run-01/`） |
| M02 商品版本 | 上传、解析、来源证据、版本锁定与预览 | M01 | 授权拦截与缺页处理；示例文件、迁移、接口测试 | 已完成（2026-12-31，见 `reports/20261231-m02/run-01/`） |
| M03 生成任务 | 四个 Agent 角色、结构校验、租约、费用记录、失败恢复 | M02 | 先 mock 再接真实模型；T03、T04、T11 证据 | 已完成（2026-12-31，mock 模型；见 `reports/20261231-m03/run-01/`） |
| M04 内容审核 | 逐页预览、驳回、修订、发布包、回填、指标导入 | M03 | 样包、操作录屏；T05、T06、T14 结果 | 已完成（2026-12-31，T05/T06/T14 通过；见 `reports/20261231-m04/run-01/`） |
| M05 模拟交易 | 买家测试页、事件去重、退款、授权下载 | M02 | 并发测试与对账清单；T07–T10、T12、T13 证据 | 已完成（2026-12-31，T07–T10/T12/T13 通过；见 `reports/20261231-m05/run-01/`） |
| M06 联调与放行 | 完整回归、恢复演练、成本复盘、部署/回滚手册 | M04、M05 | 评测报告、部署说明、回滚记录、已知问题 | 已完成（本地模拟基线 2026-12-31，T01–T16 16/16 模拟通过；真实模型评测/效率验证待外部条件；见 `reports/20261231-m06/run-01/`） |

## M06 证据索引

- `reports/20261231-m06/run-01/summary.md` — M06 模拟基线联调总结、Mock 成本复盘与未执行项声明
- `reports/20261231-m06/run-01/assertions.json` — 10 条断言（含 **T01** 全链路与重启持久化、**T15** PG 16.16 备份恢复演练、**T16** 路由与演示令牌生产隔离）
- `reports/20261231-m06/run-01/logs/cost-eval-summary.md` — `ops/m06_cost_and_eval_summary.py` 输出（T01–T16 16/16 归档 pass）
- `docs/DEPLOYMENT_AND_ROLLBACK.md` — 部署顺序、30 分钟观察窗口、5 步应用回滚、数据库恢复纪律、P0/P1/P2 值班处置卡与验收签收模板
- 全量后端 `pytest -q`（含 PG 16.16 真实备份/恢复）：**150 passed, 0 failed, 0 skipped**

## M04 / M05 证据索引

- `reports/20261231-m04/run-01/` — 审核/修订/发布包/指标（T05、T06、T14），13 条断言
- `reports/20261231-m05/run-01/` — 下单/支付去重/退款/交付/下载（T07–T10、T12、T13），13 条断言
- 前端交互页（`/buyer`、`/review`、`/review/[draftId]`、`/metrics`）与待审队列接口 `GET /api/v1/drafts`（+5 项测试）
## M03 证据索引

- `reports/20261231-m03/run-01/summary.md` — 结论、偏差（Analytics 仅适配器）与未执行项
- `reports/20261231-m03/run-01/assertions.json` — 15 条断言（含 T03 / T04 / T11）
- 容器内 `pytest -q`：78 passed（M01 36 + M02 21 + M03 21）

## M02 证据索引

- `reports/20261231-m02/run-01/summary.md` — 结论、偏差（PyMuPDF→pypdf）与未执行项
- `reports/20261231-m02/run-01/assertions.json` — 14 条断言（含 T02 样本 B/C 拦截）
- 容器内 `pytest -q`：57 passed（M01 36 + M02 21）

## M01 证据索引

- `reports/20261231-m01/run-01/manifest.json` — 提交、环境、运行时、端口说明
- `reports/20261231-m01/run-01/steps.jsonl` — 13 步执行记录
- `reports/20261231-m01/run-01/assertions.json` — 15 条断言（case_id / expected / actual / status / evidence_path）
- `reports/20261231-m01/run-01/summary.md` — 结论、未执行项与阻塞
- 容器内 `pytest -q`：36 passed（unit 8 + integration 28）

每个 PR 的交付格式见 `.github/pull_request_template.md`。
