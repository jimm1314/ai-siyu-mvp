import Link from "next/link";

import { Badge } from "@/components/Badge";
import { loadCatalog, loadDrafts, loadPublications, type PublicationDetail } from "@/lib/admin";
import {
  DRAFT_STATUS_META,
  PUBLICATION_STATUS_META,
  formatTime,
  shortId,
} from "@/lib/format";

export const dynamic = "force-dynamic";

export const metadata = { title: "审核与发布队列" };

const FILTERS = [
  { key: "all", label: "全部" },
  { key: "draft", label: "待审" },
  { key: "approved", label: "已通过" },
  { key: "rejected", label: "已驳回" },
] as const;

type FilterKey = (typeof FILTERS)[number]["key"];

export default async function ReviewQueuePage({
  searchParams,
}: {
  searchParams: Promise<{ status?: string }>;
}) {
  const { status } = await searchParams;
  const activeFilter: FilterKey = FILTERS.some((entry) => entry.key === status)
    ? (status as FilterKey)
    : "all";

  const [draftsRes, catalog, pubsRes] = await Promise.all([
    loadDrafts(),
    loadCatalog(),
    loadPublications({ limit: 100 }),
  ]);

  const latestPubByDraft = new Map<string, PublicationDetail>();
  if (pubsRes.ok) {
    for (const pub of pubsRes.data.items) {
      if (!latestPubByDraft.has(pub.draft_id)) {
        latestPubByDraft.set(pub.draft_id, pub);
      }
    }
  }

  const allItems = draftsRes.ok ? draftsRes.data.items : [];
  const filteredItems =
    activeFilter === "all" ? allItems : allItems.filter((item) => item.status === activeFilter);

  return (
    <>
      <header className="page-head">
        <div>
          <p className="page-eyebrow">Step 04 · Human Review & Publishing</p>
          <h1 className="page-title">审核与发布工作台</h1>
          <p className="page-sub">
            审核人（reviewer）逐页校验来源并批准/驳回修订；运营（operator）修订文案、导出含 4 张中文图卡的 ZIP 发布包并完成 T06 回填核对。
          </p>
        </div>
        <div className="page-actions">
          <Link href="/runs" className="btn btn-ghost">
            发起新生成任务
          </Link>
          <Link href="/metrics" className="btn btn-ghost">
            转化复盘 →
          </Link>
        </div>
      </header>

      {!draftsRes.ok ? (
        <div className="notice notice-err" role="alert">
          无法读取草稿列表：{draftsRes.message}（<span className="mono">{draftsRes.code}</span>，HTTP{" "}
          {draftsRes.status}）。请确认 api 服务已启动且迁移已执行。
        </div>
      ) : (
        <section className="form-stack" aria-labelledby="queue-title">
          <div className="filter-bar">
            <div>
              <h2 id="queue-title" className="section-title">
                草稿队列（<span className="tabular">{filteredItems.length}</span>）
              </h2>
              <p className="section-sub">
                共 {allItems.length} 份草稿，时间均为北京时间；点击任意草稿进入 3:4 图文审核与图卡导出台。
              </p>
            </div>
            <div className="filter-pills" role="navigation" aria-label="草稿状态筛选">
              {FILTERS.map((filter) => {
                const count =
                  filter.key === "all"
                    ? allItems.length
                    : allItems.filter((item) => item.status === filter.key).length;
                const href = filter.key === "all" ? "/review" : `/review?status=${filter.key}`;
                return (
                  <Link
                    key={filter.key}
                    href={href}
                    className={filter.key === activeFilter ? "pill pill-active" : "pill"}
                  >
                    {filter.label}
                    <span className="tabular">({count})</span>
                  </Link>
                );
              })}
            </div>
          </div>

          {filteredItems.length === 0 ? (
            <div className="empty-box">
              <p className="empty-box-title">当前筛选下暂无草稿</p>
              <span>
                前往「生成任务」发起 dry_run 产出草稿后，待审内容会自动进入此队列。
              </span>
            </div>
          ) : (
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>草稿标题与商品版本</th>
                    <th>审核状态</th>
                    <th>修订 / 批准</th>
                    <th>告警</th>
                    <th>最新发布包</th>
                    <th>创建时间</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredItems.map((item) => {
                    const statusMeta = DRAFT_STATUS_META[item.status] ?? {
                      label: item.status,
                      tone: "muted" as const,
                    };
                    const entry = catalog.get(item.product_version_id);
                    const latestPub = latestPubByDraft.get(item.draft_id);
                    const pubMeta = latestPub
                      ? (PUBLICATION_STATUS_META[latestPub.status] ?? {
                          label: latestPub.status,
                          tone: "muted" as const,
                        })
                      : null;

                    return (
                      <tr key={item.draft_id}>
                        <td>
                          <div className="cell-title">{item.title || "（无标题）"}</div>
                          <div className="cell-meta">
                            <span className="mono">{shortId(item.draft_id)}</span>
                            {entry ? ` · ${entry.productTitle} v${entry.versionRevision}` : ""}
                          </div>
                        </td>
                        <td>
                          <Badge tone={statusMeta.tone}>{statusMeta.label}</Badge>
                        </td>
                        <td className="tabular">
                          r{item.revision} /{" "}
                          {item.approved_revision === null ? "—" : `r${item.approved_revision}`}
                        </td>
                        <td>
                          {item.warnings.length > 0 ? (
                            <Badge tone="warn">{item.warnings.length} 条告警</Badge>
                          ) : (
                            <span className="small">—</span>
                          )}
                        </td>
                        <td>
                          {latestPub && pubMeta ? (
                            <div>
                              <Badge tone={pubMeta.tone}>{pubMeta.label}</Badge>
                              <div className="cell-meta">
                                {latestPub.channel} · {latestPub.account_alias} (r
                                {latestPub.draft_revision})
                              </div>
                            </div>
                          ) : (
                            <span className="small">未导出</span>
                          )}
                        </td>
                        <td className="small tabular">{formatTime(item.created_at)}</td>
                        <td>
                          <Link
                            href={`/review/${item.draft_id}`}
                            className="btn btn-sm btn-primary"
                          >
                            进入工作台 →
                          </Link>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
    </>
  );
}
