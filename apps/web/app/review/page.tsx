import Link from "next/link";

import { loadDrafts, type DraftSummary } from "@/lib/admin";

import styles from "./review.module.css";

export const dynamic = "force-dynamic";

export const metadata = { title: "审核工作台 · 运营管理台" };

const STATUS_LABELS: Record<string, string> = {
  draft: "待审",
  approved: "已通过",
  rejected: "已驳回",
};

const STATUS_CLASS: Record<string, string> = {
  draft: styles.badgeDraft,
  approved: styles.badgeApproved,
  rejected: styles.badgeRejected,
};

const FILTERS = [
  { key: "all", label: "全部" },
  { key: "draft", label: "待审" },
  { key: "approved", label: "已通过" },
  { key: "rejected", label: "已驳回" },
] as const;

type FilterKey = (typeof FILTERS)[number]["key"];

function formatTime(value: string | null): string {
  if (!value) {
    return "—";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return date.toLocaleString("zh-CN", { timeZone: "Asia/Shanghai", hour12: false });
}

function StatusBadge({ status }: { status: string }) {
  return (
    <span className={STATUS_CLASS[status] ?? styles.badgeNeutral}>
      {STATUS_LABELS[status] ?? status}
    </span>
  );
}

function DraftTable({ items }: { items: DraftSummary[] }) {
  if (items.length === 0) {
    return (
      <div className={styles.card}>
        <p className={styles.hint}>
          暂无草稿。运营在生成任务产出草稿后，待审草稿会出现在这里；也可以切换筛选条件查看其它状态。
        </p>
      </div>
    );
  }
  return (
    <table className={styles.table}>
      <thead>
        <tr>
          <th>标题</th>
          <th>状态</th>
          <th>修订</th>
          <th>批准修订</th>
          <th>告警</th>
          <th>创建时间</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        {items.map((item) => (
          <tr key={item.draft_id}>
            <td>
              <div>{item.title || "（无标题）"}</div>
              <div>
                <span className={styles.mono}>{item.draft_id.slice(0, 8)}</span>
              </div>
            </td>
            <td>
              <StatusBadge status={item.status} />
            </td>
            <td>r{item.revision}</td>
            <td>{item.approved_revision === null ? "—" : `r${item.approved_revision}`}</td>
            <td>{item.warnings.length > 0 ? `${item.warnings.length} 条` : "—"}</td>
            <td>{formatTime(item.created_at)}</td>
            <td>
              <Link className={styles.navLink} href={`/review/${item.draft_id}`}>
                查看与审核 →
              </Link>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export default async function ReviewQueuePage({
  searchParams,
}: {
  searchParams: Promise<{ status?: string }>;
}) {
  const { status } = await searchParams;
  const activeFilter: FilterKey = FILTERS.some((entry) => entry.key === status)
    ? (status as FilterKey)
    : "all";
  const result = await loadDrafts();

  return (
    <main className={styles.page}>
      <div className={styles.banner}>
        本地模拟环境 · 真实发布与真实收款保持关闭 · 不发送外部消息
      </div>

      <div className={styles.head}>
        <div>
          <h1 className={styles.title}>审核工作台</h1>
          <p className={styles.sub}>
            M04 内容审核：逐页预览、批准/驳回、修订（旧审批失效）、发布包导出、回填与指标导入。
          </p>
        </div>
        <nav className={styles.nav}>
          <Link className={styles.navLink} href="/">
            运营工作台
          </Link>
          <Link className={styles.navLink} href="/metrics">
            指标导入与汇总
          </Link>
        </nav>
      </div>

      {!result.ok ? (
        <section className={styles.section}>
          <div className={styles.noticeErr}>
            无法读取草稿列表：{result.message}（<span className={styles.mono}>{result.code}</span>，HTTP{" "}
            {result.status}）。请确认 api 服务已启动且迁移已执行。
          </div>
        </section>
      ) : (
        <section className={styles.section}>
          <div className={styles.sectionHead}>
            <h2 className={styles.sectionTitle}>待审队列</h2>
            <div className={styles.filters}>
              {FILTERS.map((filter) => {
                const count =
                  filter.key === "all"
                    ? result.data.items.length
                    : result.data.items.filter((item) => item.status === filter.key).length;
                const className =
                  filter.key === activeFilter ? styles.filterActive : styles.filter;
                const href = filter.key === "all" ? "/review" : `/review?status=${filter.key}`;
                return (
                  <Link key={filter.key} className={className} href={href}>
                    {filter.label}（{count}）
                  </Link>
                );
              })}
            </div>
          </div>
          <p className={styles.hint}>
            共 {result.data.items.length} 份草稿，时间均为北京时间。审核人（reviewer）批准或驳回，运营（operator）修订与导出。
          </p>
          <DraftTable
            items={
              activeFilter === "all"
                ? result.data.items
                : result.data.items.filter((item) => item.status === activeFilter)
            }
          />
        </section>
      )}
    </main>
  );
}
