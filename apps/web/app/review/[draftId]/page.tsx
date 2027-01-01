import Link from "next/link";

import { Badge } from "@/components/Badge";
import {
  loadCatalog,
  loadDraft,
  loadPublication,
  loadPublications,
  type PublicationDetail,
} from "@/lib/admin";
import { DRAFT_STATUS_META, formatTime, shortId } from "@/lib/format";

import DraftPreviewPane from "./DraftPreviewPane";
import DraftWorkbench from "./DraftWorkbench";

export const dynamic = "force-dynamic";

export const metadata = {
  title: "草稿审核与发布",
};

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
      <>
        <header className="page-head">
          <div>
            <p className="page-eyebrow">Review Workbench</p>
            <h1 className="page-title">草稿详情</h1>
            <p className="page-sub">
              草稿 <span className="mono">{draftId}</span>
            </p>
          </div>
          <div className="page-actions">
            <Link className="btn btn-ghost" href="/review">
              ← 返回待审队列
            </Link>
          </div>
        </header>

        <div className="notice notice-err" role="alert">
          无法读取草稿：{draftResult.message}（<span className="mono">{draftResult.code}</span>，HTTP{" "}
          {draftResult.status}）。请确认草稿 ID 正确且 api 服务已启动。
        </div>
      </>
    );
  }

  const draft = draftResult.data;
  const [catalog, draftPubsRes, explicitPubRes] = await Promise.all([
    loadCatalog(),
    loadPublications({ draftId: draft.draft_id, limit: 20 }),
    publicationId ? loadPublication(publicationId) : Promise.resolve(null),
  ]);

  const entry = catalog.get(draft.product_version_id);
  const draftPublications: PublicationDetail[] = draftPubsRes.ok ? draftPubsRes.data.items : [];

  // 优先地址栏指定的 publication，否则自动加载该草稿最新一次已导出的发布记录（刷新不丢失）
  const initialPublication: PublicationDetail | null =
    explicitPubRes && explicitPubRes.ok
      ? explicitPubRes.data
      : (draftPublications[0] ?? null);

  const statusMeta = DRAFT_STATUS_META[draft.status] ?? {
    label: draft.status,
    tone: "muted" as const,
  };
  const claims = draft.content.claims ?? [];
  const agentReview = draft.content.review;
  const findings = agentReview?.findings ?? [];

  return (
    <>
      <header className="page-head">
        <div>
          <p className="page-eyebrow">Review & Export Studio · 北京时间</p>
          <div className="actions-row" style={{ gap: 10 }}>
            <h1 className="page-title">{draft.content.titles?.[0] || "草稿审核与发布"}</h1>
            <Badge tone={statusMeta.tone}>{statusMeta.label}</Badge>
            <Badge tone="muted">
              r{draft.revision}
              {draft.approved_revision !== null ? ` · 已批 r${draft.approved_revision}` : ""}
            </Badge>
          </div>
          <p className="page-sub">
            {entry
              ? `${entry.productTitle} · 第 ${entry.versionRevision} 版（${entry.versionStatus}）`
              : `商品版本 ${shortId(draft.product_version_id)}`}
            {" · "}创建于 <span className="tabular">{formatTime(draft.created_at)}</span>
          </p>
        </div>
        <div className="page-actions">
          <Link className="btn btn-ghost" href="/review">
            ← 返回待审队列
          </Link>
          <Link className="btn btn-ghost" href="/metrics">
            转化复盘
          </Link>
        </div>
      </header>

      {/* 元数据摘要条 */}
      <section className="card card-compact" aria-label="草稿元数据">
        <div className="kv-grid">
          <div>
            <div className="kv-label">草稿 ID</div>
            <div className="kv-value">
              <span className="mono">{draft.draft_id}</span>
            </div>
          </div>
          <div>
            <div className="kv-label">来源任务 run_id</div>
            <div className="kv-value">
              <span className="mono">{draft.run_id}</span>
            </div>
          </div>
          <div>
            <div className="kv-label">当前修订 / 批准修订</div>
            <div className="kv-value tabular">
              r{draft.revision} / {draft.approved_revision === null ? "未批准" : `r${draft.approved_revision}`}
            </div>
          </div>
          <div>
            <div className="kv-label">内容哈希 content_hash</div>
            <div className="kv-value">
              <span className="mono">{shortId(draft.content_hash, 16)}</span>
            </div>
          </div>
        </div>
      </section>

      {explicitPubRes && !explicitPubRes.ok ? (
        <div className="notice notice-err" role="alert">
          无法读取指定发布记录 {publicationId}：{explicitPubRes.message}（{explicitPubRes.code}）
        </div>
      ) : null}

      {/* 双栏工作台：左侧 3:4 手机图文预览 + 右侧来源引用/告警/审批修订发布 */}
      <div className="workbench-grid">
        <div className="workbench-left">
          <DraftPreviewPane draft={draft} />
        </div>

        <div className="workbench-right">
          {/* 告警提示 */}
          {draft.warnings.length > 0 ? (
            <div className="notice notice-warn" role="note">
              <strong>生成告警（{draft.warnings.length} 条）</strong>
              <ul style={{ margin: 0, paddingLeft: 18 }}>
                {draft.warnings.map((warning, idx) => (
                  <li key={idx}>{String(warning)}</li>
                ))}
              </ul>
            </div>
          ) : null}

          {/* 来源引用 claims（不可修订） */}
          <section className="card card-compact" aria-labelledby="claims-heading">
            <div className="section-head" style={{ marginBottom: 10 }}>
              <h2 id="claims-heading" className="section-title" style={{ fontSize: 15 }}>
                来源引用（claims）
              </h2>
              <Badge tone="muted">系统溯源 · 不可修订</Badge>
            </div>
            {claims.length === 0 ? (
              <p className="hint">暂无引用记录。</p>
            ) : (
              <ul className="claim-list">
                {claims.map((claim, idx) => (
                  <li key={idx} className="claim-item">
                    <div>
                      {claim.page !== undefined ? (
                        <strong className="tabular">第 {claim.page} 页：</strong>
                      ) : null}
                      <span>{claim.text ?? "—"}</span>
                    </div>
                    {claim.source_id ? (
                      <span className="mono" style={{ flexShrink: 0 }}>
                        {shortId(claim.source_id)}
                      </span>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}

            <div
              style={{
                marginTop: 12,
                paddingTop: 10,
                borderTop: "1px solid var(--border)",
                display: "flex",
                flexDirection: "column",
                gap: 6,
              }}
            >
              <div className="actions-row" style={{ justifyContent: "space-between" }}>
                <span className="small" style={{ fontWeight: 600 }}>
                  Agent 复核结论（不可修订）
                </span>
                <Badge tone={agentReview?.decision === "pass" ? "ok" : "info"}>
                  decision: {agentReview?.decision ?? "—"} · {findings.length} 条发现
                </Badge>
              </div>
              {findings.length > 0 ? (
                <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12, color: "var(--ink-2)" }}>
                  {findings.map((finding, idx) => (
                    <li key={idx}>
                      {typeof finding === "string" ? finding : JSON.stringify(finding)}
                    </li>
                  ))}
                </ul>
              ) : null}
            </div>
          </section>

          {/* 审核、修订、发布与图卡工作区 */}
          <DraftWorkbench
            draft={draft}
            initialPublication={initialPublication}
            initialPublications={draftPublications}
          />
        </div>
      </div>
    </>
  );
}
