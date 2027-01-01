import Link from "next/link";

import { loadMetricsSummary } from "@/lib/admin";

import styles from "../review/review.module.css";

import MetricsForm from "./MetricsForm";

export const dynamic = "force-dynamic";

export const metadata = { title: "指标导入与汇总 · 运营管理台" };

export default async function MetricsPage({
  searchParams,
}: {
  searchParams: Promise<{ work_id?: string }>;
}) {
  const { work_id: rawWorkId } = await searchParams;
  const workId = (rawWorkId ?? "").trim();
  const summaryResult = workId ? await loadMetricsSummary(workId) : null;

  return (
    <main className={styles.page}>
      <div className={styles.banner}>
        本地模拟环境 · 真实发布与真实收款保持关闭 · 不发送外部消息
      </div>

      <div className={styles.head}>
        <div>
          <h1 className={styles.title}>指标导入与汇总</h1>
          <p className={styles.sub}>
            M04 运营复盘：按 work_id 导入窗口指标（24h / 72h / 7d），汇总只统计非测试来源。
          </p>
        </div>
        <nav className={styles.nav}>
          <Link className={styles.navLink} href="/review">
            审核工作台
          </Link>
          <Link className={styles.navLink} href="/">
            运营工作台
          </Link>
        </nav>
      </div>

      <section className={styles.section}>
        <MetricsForm initialWorkId={workId} />
      </section>

      <section className={styles.section}>
        <div className={styles.sectionHead}>
          <h2 className={styles.sectionTitle}>指标汇总</h2>
        </div>

        {!workId ? (
          <div className={styles.card}>
            <p className={styles.hint}>
              输入 work_id 导入指标后，这里会显示该作品的窗口汇总；也可以直接访问
              <span className={styles.mono}> /metrics?work_id=work-1</span> 查看已有数据。
            </p>
          </div>
        ) : !summaryResult || !summaryResult.ok ? (
          <div className={styles.noticeErr}>
            无法读取指标汇总：{summaryResult && !summaryResult.ok ? summaryResult.message : "未知错误"}
            {summaryResult && !summaryResult.ok ? (
              <>
                （<span className={styles.mono}>{summaryResult.code}</span>，HTTP {summaryResult.status}）
              </>
            ) : null}
          </div>
        ) : summaryResult.data.windows.length === 0 ? (
          <div className={styles.card}>
            <p className={styles.hint}>
              work_id <span className={styles.mono}>{workId}</span> 暂无指标数据：请先在上方导入。
            </p>
          </div>
        ) : (
          <table className={styles.table}>
            <thead>
              <tr>
                <th>观察窗口</th>
                <th>访客数</th>
                <th>订单数</th>
                <th>真实来源</th>
                <th>仅测试数据</th>
                <th>已排除测试行</th>
              </tr>
            </thead>
            <tbody>
              {summaryResult.data.windows.map((entry) => (
                <tr key={entry.window}>
                  <td>
                    <span className={styles.mono}>{entry.window}</span>
                  </td>
                  <td>{entry.visitors}</td>
                  <td>{entry.orders}</td>
                  <td>{entry.real_sources.length === 0 ? "—" : entry.real_sources.join(" / ")}</td>
                  <td>{entry.only_test_data ? "是（真实转化记为 0）" : "否"}</td>
                  <td>{entry.test_rows_excluded}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </main>
  );
}
