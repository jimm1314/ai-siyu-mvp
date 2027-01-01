import Link from "next/link";

import { loadCatalog, loadDraft, loadPublication, type DraftDetail } from "@/lib/admin";

import styles from "../review.module.css";

import DraftWorkbench from "./DraftWorkbench";

export const dynamic = "force-dynamic";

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

function slidesOf(draft: DraftDetail) {
  const byIndex = new Map<number, { heading: string; text: string }>();
  for (const slide of draft.content.slides ?? []) {
    if (slide && typeof slide.index === "number") {
      byIndex.set(slide.index, { heading: slide.heading ?? "", text: slide.text ?? "" });
    }
  }
  return [1, 2, 3, 4].map((index) => ({
    index,
    heading: byIndex.get(index)?.heading ?? "",
    text: byIndex.get(index)?.text ?? "",
  }));
}

function BackLink() {
  return (
    <nav className={styles.nav}>
      <Link className={styles.navLink} href="/review">
        ← 返回待审队列
      </Link>
      <Link className={styles.navLink} href="/metrics">
        指标导入与汇总
      </Link>
    </nav>
  );
}

export default async function DraftDetailPage({
  params,
  searchParams,
}: {
  params: Promise<{ draftId: string }>;
  searchParams: Promise<{ publication?: string }>;
}) {
  const { draftId } = await params;
  const { publication: publicationId } = await searchParams;

  const draftResult = await loadDraft(draftId);
  if (!draftResult.ok) {
    return (
      <main className={styles.page}>
        <div className={styles.banner}>
          本地模拟环境 · 真实发布与真实收款保持关闭 · 不发送外部消息
        </div>
        <div className={styles.head}>
          <div>
            <h1 className={styles.title}>草稿详情</h1>
            <p className={styles.sub}>
              草稿 <span className={styles.mono}>{draftId}</span>
            </p>
          </div>
          <BackLink />
        </div>
        <section className={styles.section}>
          <div className={styles.noticeErr}>
            无法读取草稿：{draftResult.message}（<span className={styles.mono}>{draftResult.code}</span>
            ，HTTP {draftResult.status}）。请确认草稿 ID 正确且 api 服务已启动。
          </div>
        </section>
      </main>
    );
  }

  const draft = draftResult.data;
  const catalog = await loadCatalog();
  const entry = catalog.get(draft.product_version_id);
  const publicationResult = publicationId ? await loadPublication(publicationId) : null;
  const initialPublication = publicationResult && publicationResult.ok ? publicationResult.data : null;
  const slides = slidesOf(draft);
  const titles = draft.content.titles ?? [];
  const tags = draft.content.tags ?? [];
  const claims = draft.content.claims ?? [];
  const agentReview = draft.content.review;
  const findings = agentReview?.findings ?? [];

  return (
    <main className={styles.page}>
      <div className={styles.banner}>
        本地模拟环境 · 真实发布与真实收款保持关闭 · 不发送外部消息
      </div>

      <div className={styles.head}>
        <div>
          <h1 className={styles.title}>草稿详情与审核</h1>
          <p className={styles.sub}>
            逐页预览 → 审核人批准 / 驳回 → 运营修订或导出发布包 → 回填提交结果。时间均为北京时间。
          </p>
        </div>
        <BackLink />
      </div>

      <section className={styles.section}>
        <div className={styles.card}>
          <div className={styles.metaGrid}>
            <div>
              <div className={styles.metaLabel}>状态</div>
              <div className={styles.metaValue}>
                <span className={STATUS_CLASS[draft.status] ?? styles.badgeNeutral}>
                  {STATUS_LABELS[draft.status] ?? draft.status}
                </span>
              </div>
            </div>
            <div>
              <div className={styles.metaLabel}>当前修订 / 批准修订</div>
              <div className={styles.metaValue}>
                r{draft.revision} / {draft.approved_revision === null ? "—" : `r${draft.approved_revision}`}
              </div>
            </div>
            <div>
              <div className={styles.metaLabel}>商品 / 版本</div>
              <div className={styles.metaValue}>
                {entry ? `${entry.productTitle} · 第 ${entry.versionRevision} 版（${entry.versionStatus}）` : draft.product_version_id}
              </div>
            </div>
            <div>
              <div className={styles.metaLabel}>创建时间</div>
              <div className={styles.metaValue}>{formatTime(draft.created_at)}</div>
            </div>
            <div>
              <div className={styles.metaLabel}>草稿 ID</div>
              <div className={styles.metaValue}>
                <span className={styles.mono}>{draft.draft_id}</span>
              </div>
            </div>
            <div>
              <div className={styles.metaLabel}>运行 ID</div>
              <div className={styles.metaValue}>
                <span className={styles.mono}>{draft.run_id}</span>
              </div>
            </div>
            <div>
              <div className={styles.metaLabel}>内容哈希</div>
              <div className={styles.metaValue}>
                <span className={styles.mono}>{draft.content_hash}</span>
              </div>
            </div>
          </div>
        </div>

        {draft.warnings.length > 0 ? (
          <div className={styles.noticeInfo} style={{ marginTop: 12 }}>
            <strong>生成告警（{draft.warnings.length} 条）：</strong>
            <ul className={styles.claims}>
              {draft.warnings.map((warning, index) => (
                <li key={index}>{String(warning)}</li>
              ))}
            </ul>
          </div>
        ) : null}
      </section>

      <section className={styles.section}>
        <div className={styles.sectionHead}>
          <h2 className={styles.sectionTitle}>逐页预览</h2>
        </div>

        <div className={styles.form}>
          <div className={styles.card}>
            <h3 className={styles.sectionTitle}>标题候选</h3>
            {titles.length === 0 ? (
              <p className={styles.hint}>（无标题）</p>
            ) : (
              <ul className={styles.titles}>
                {titles.map((title, index) => (
                  <li key={index} className={styles.titleItem}>
                    {title}
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className={styles.card}>
            <h3 className={styles.sectionTitle}>正文</h3>
            <pre className={styles.bodyText}>{draft.content.body ?? ""}</pre>
          </div>

          <div className={styles.slides}>
            {slides.map((slide) => (
              <div key={slide.index} className={styles.slide}>
                <div className={styles.slideHead}>
                  <span className={styles.slideIndex}>{slide.index}</span>
                  <span>{slide.heading || "（未填写小标题）"}</span>
                </div>
                <div className={styles.slideText}>{slide.text || "（未填写文案）"}</div>
              </div>
            ))}
          </div>

          <div className={styles.card}>
            <h3 className={styles.sectionTitle}>标签</h3>
            {tags.length === 0 ? (
              <p className={styles.hint}>（无标签）</p>
            ) : (
              <div className={styles.chips}>
                {tags.map((tag, index) => (
                  <span key={index} className={styles.chip}>
                    {tag}
                  </span>
                ))}
              </div>
            )}
          </div>

          <div className={styles.card}>
            <h3 className={styles.sectionTitle}>来源引用（claims，不可修订）</h3>
            {claims.length === 0 ? (
              <p className={styles.hint}>（无引用）</p>
            ) : (
              <ul className={styles.claims}>
                {claims.map((claim, index) => (
                  <li key={index}>
                    {claim.page !== undefined ? `第 ${claim.page} 页：` : ""}
                    {claim.text ?? ""}
                    {claim.source_id ? (
                      <>
                        {" "}
                        <span className={styles.mono}>{claim.source_id.slice(0, 8)}</span>
                      </>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className={styles.card}>
            <h3 className={styles.sectionTitle}>Agent 复核结论（不可修订）</h3>
            <p className={styles.hint}>
              decision：{agentReview?.decision ?? "—"} · findings：{findings.length} 条
            </p>
            {findings.length > 0 ? (
              <ul className={styles.claims}>
                {findings.map((finding, index) => (
                  <li key={index}>{typeof finding === "string" ? finding : JSON.stringify(finding)}</li>
                ))}
              </ul>
            ) : null}
          </div>
        </div>
      </section>

      {publicationResult && !publicationResult.ok ? (
        <section className={styles.section}>
          <div className={styles.noticeErr}>
            无法读取发布记录 {publicationId}：{publicationResult.message}（{publicationResult.code}）
          </div>
        </section>
      ) : null}

      <DraftWorkbench draft={draft} initialPublication={initialPublication} />
    </main>
  );
}
