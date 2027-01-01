import Link from "next/link";

import { Badge } from "@/components/Badge";
import { loadMetricsSummary } from "@/lib/admin";

import MetricsForm from "./MetricsForm";

export const dynamic = "force-dynamic";

export const metadata = { title: "转化复盘" };

function conversionRate(visitors: number, orders: number): string {
  if (visitors <= 0) {
    return "0.00%";
  }
  return `${((orders / visitors) * 100).toFixed(2)}%`;
}

export default async function MetricsPage({
  searchParams,
}: {
  searchParams: Promise<{ work_id?: string }>;
}) {
  const { work_id: rawWorkId } = await searchParams;
  const workId = (rawWorkId ?? "").trim();
  const summaryResult = workId ? await loadMetricsSummary(workId) : null;

  const windows = summaryResult && summaryResult.ok ? summaryResult.data.windows : [];
  const totalRealVisitors = windows.reduce((sum, w) => sum + w.visitors, 0);
  const totalRealOrders = windows.reduce((sum, w) => sum + w.orders, 0);
  const totalExcludedTest = windows.reduce((sum, w) => sum + w.test_rows_excluded, 0);
  const hasOnlyTest = windows.some((w) => w.only_test_data);

  return (
    <>
      <header className="page-head">
        <div>
          <p className="page-eyebrow">Metrics & Attribution · T14 Test Data Isolation</p>
          <h1 className="page-title">转化复盘与指标汇总</h1>
          <p className="page-sub">
            按 <code>work_id</code> 导入 24h / 72h / 7d 窗口访客与订单数（重复导入自动 upsert）。
            汇总严格隔离 <code>source=test</code> 测试行，仅含测试数据的窗口将明确标注{" "}
            <code>only_test_data</code> 且真实转化记为 0。
          </p>
        </div>
        <div className="page-actions">
          <Link className="btn btn-ghost" href="/review">
            审核与发布 →
          </Link>
        </div>
      </header>

      <MetricsForm initialWorkId={workId} />

      <section className="form-stack" aria-labelledby="metrics-summary-title">
        <div className="filter-bar">
          <div>
            <h2 id="metrics-summary-title" className="section-title">
              窗口汇总{workId ? ` · ${workId}` : ""}
            </h2>
            <p className="section-sub">
              汇总口径：仅统计 <code>channel</code> 与 <code>manual</code> 真实来源
            </p>
          </div>

          <form method="GET" action="/metrics" className="actions-row">
            <input
              name="work_id"
              defaultValue={workId}
              className="input"
              style={{ width: 220, minHeight: 34 }}
              placeholder="输入 work_id 查询汇总"
              aria-label="查询 work_id"
            />
            <button type="submit" className="btn btn-sm btn-ghost">
              查询汇总
            </button>
          </form>
        </div>

        {!workId ? (
          <div className="empty-box">
            <p className="empty-box-title">尚未选择作品标识 work_id</p>
            <span>
              在上方导入指标后自动跳转查看，或在右上角输入已有 <code>work_id</code>（例如{" "}
              <code>work-1</code>）查询 24h / 72h / 7d 汇总。
            </span>
          </div>
        ) : !summaryResult || !summaryResult.ok ? (
          <div className="notice notice-err" role="alert">
            无法读取指标汇总：
            {summaryResult && !summaryResult.ok ? summaryResult.message : "未知错误"}
            {summaryResult && !summaryResult.ok ? (
              <>
                （<span className="mono">{summaryResult.code}</span>，HTTP {summaryResult.status}）
              </>
            ) : null}
          </div>
        ) : windows.length === 0 ? (
          <div className="empty-box">
            <p className="empty-box-title">
              作品 <span className="mono">{workId}</span> 暂无指标数据
            </p>
            <span>可在上方表单录入 24h / 72h / 7d 任意来源数据后立即查看汇总与隔离效果。</span>
          </div>
        ) : (
          <>
            {hasOnlyTest ? (
              <div className="notice notice-warn" role="note">
                <strong>测试数据隔离提醒（only_test_data）：</strong>
                <span>
                  该作品存在仅含 <code>source=test</code>{" "}
                  测试记录的观察窗口。为防止沙盒演练污染真实经营数据，这些窗口的真实访客与订单均记为{" "}
                  <strong>0</strong>。
                </span>
              </div>
            ) : null}

            <div className="kpi-grid" style={{ gridTemplateColumns: "repeat(3, minmax(0, 1fr))" }}>
              <div className="card card-compact">
                <div className="kv-label">累计真实访客（已排除测试）</div>
                <div className="kpi-value" style={{ fontSize: 26 }}>
                  {totalRealVisitors}
                </div>
              </div>
              <div className="card card-compact">
                <div className="kv-label">累计真实订单 / 转化率</div>
                <div className="kpi-value" style={{ fontSize: 26 }}>
                  {totalRealOrders}{" "}
                  <span className="small" style={{ fontWeight: 500 }}>
                    ({conversionRate(totalRealVisitors, totalRealOrders)})
                  </span>
                </div>
              </div>
              <div className="card card-compact">
                <div className="kv-label">已隔离 source=test 记录行数</div>
                <div className="kpi-value" style={{ fontSize: 26, color: "var(--accent)" }}>
                  {totalExcludedTest}
                </div>
              </div>
            </div>

            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>观察窗口</th>
                    <th>真实访客数</th>
                    <th>真实订单数</th>
                    <th>估算转化率</th>
                    <th>真实来源</th>
                    <th>测试数据隔离状态</th>
                    <th>已排除 test 行</th>
                  </tr>
                </thead>
                <tbody>
                  {windows.map((entry) => (
                    <tr key={entry.window}>
                      <td>
                        <span className="mono">{entry.window}</span>
                      </td>
                      <td className="tabular" style={{ fontWeight: 600 }}>
                        {entry.visitors}
                      </td>
                      <td className="tabular" style={{ fontWeight: 600 }}>
                        {entry.orders}
                      </td>
                      <td className="tabular">
                        {entry.only_test_data
                          ? "—"
                          : conversionRate(entry.visitors, entry.orders)}
                      </td>
                      <td>
                        {entry.real_sources.length === 0 ? (
                          <span className="small">—</span>
                        ) : (
                          <div className="actions-row" style={{ gap: 4 }}>
                            {entry.real_sources.map((src) => (
                              <Badge key={src} tone="info">
                                {src}
                              </Badge>
                            ))}
                          </div>
                        )}
                      </td>
                      <td>
                        {entry.only_test_data ? (
                          <Badge tone="warn">only_test_data · 真实转化记为 0</Badge>
                        ) : entry.test_rows_excluded > 0 ? (
                          <Badge tone="ok">已隔离测试行 · 统计真实数据</Badge>
                        ) : (
                          <Badge tone="ok">纯真实数据</Badge>
                        )}
                      </td>
                      <td className="tabular">
                        {entry.test_rows_excluded > 0 ? (
                          <Badge tone="accent">
                            source=test × {entry.test_rows_excluded}
                          </Badge>
                        ) : (
                          <span className="small">0</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </section>
    </>
  );
}
