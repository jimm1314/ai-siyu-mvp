"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { Badge } from "@/components/Badge";
import type { DraftDetail } from "@/lib/admin";
import { callAdmin, type AdminRole } from "@/lib/admin-client";
import { DRAFT_STATUS_META } from "@/lib/format";

type Props = { draft: DraftDetail; role: AdminRole };

type ReviewResponse = {
  review_id: string;
  draft_id: string;
  revision: number;
  decision: string;
  status: string;
  approved_revision: number | null;
  reason: string;
};

export default function ReviewPanel({ draft, role }: Props) {
  const router = useRouter();
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState<"approve" | "reject" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);
  const [latestDraft, setLatestDraft] = useState<DraftDetail | null>(null);
  const [loadingLatest, setLoadingLatest] = useState(false);

  const isReviewer = role === "reviewer";
  const pending = draft.status === "draft";

  async function inspectLatest() {
    setLoadingLatest(true);
    const res = await callAdmin<DraftDetail>(`api/v1/drafts/${draft.draft_id}`, role);
    setLoadingLatest(false);
    if (res.ok) {
      setLatestDraft(res.data);
    }
  }

  async function submit(decision: "approve" | "reject") {
    if (!isReviewer || !pending) {
      return;
    }
    const trimmed = reason.trim();
    if (decision === "reject" && !trimmed) {
      setError("驳回必须填写原因");
      return;
    }
    setBusy(decision);
    setError(null);
    setOk(null);
    setConflict(false);
    const result = await callAdmin<ReviewResponse>(
      `api/v1/drafts/${draft.draft_id}/review`,
      role,
      { method: "POST", body: { revision: draft.revision, decision, reason: trimmed } },
    );
    setBusy(null);
    if (!result.ok) {
      if (result.status === 409) {
        setConflict(true);
        // 409 冲突时保留审核意见输入，同时自动拉取服务端最新修订供对比
        await inspectLatest();
      }
      setError(`${result.message}（${result.code}，HTTP ${result.status}）`);
      return;
    }
    setLatestDraft(null);
    setOk(
      decision === "approve"
        ? `已批准修订 r${result.data.revision}：现在可切换为「运营 operator」导出含 4 张中文图卡的发布包。`
        : `已驳回修订 r${result.data.revision}：运营可依据意见修订文案并重新提审。`,
    );
    setReason("");
    router.refresh();
  }

  return (
    <div className="form-stack">
      <div>
        <h3 className="section-title" style={{ fontSize: 15 }}>
          修订评审（仅审核人 reviewer）
        </h3>
        <p className="hint" style={{ marginTop: 4 }}>
          {pending
            ? `当前修订 r${draft.revision} 待审：批准后运营才能导出发布包；驳回必须填写原因。`
            : `当前修订 r${draft.revision} 已评审（${
                DRAFT_STATUS_META[draft.status]?.label ?? draft.status
              }）；运营修订产生新修订号后才能再次评审。`}
        </p>
      </div>

      {!isReviewer ? (
        <div className="notice notice-info">
          当前是运营身份：请在上方角色栏切换至「审核人 reviewer」后再执行批准或驳回。
        </div>
      ) : null}

      {error ? (
        <div className="notice notice-err" role="alert">
          <div className="notice-row">
            <span>{error}</span>
            {conflict ? (
              <div className="actions-row">
                <button
                  type="button"
                  className="btn btn-sm btn-ghost"
                  onClick={inspectLatest}
                  disabled={loadingLatest}
                >
                  {loadingLatest ? "对比中…" : "重新对比新版"}
                </button>
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  onClick={() => {
                    setConflict(false);
                    setError(null);
                    setLatestDraft(null);
                    router.refresh();
                  }}
                >
                  刷新页面同步新版
                </button>
              </div>
            ) : null}
          </div>

          {conflict ? (
            <span className="small" style={{ color: "inherit" }}>
              您的审核意见已保留，不会被覆盖。请先核对服务端最新修订状态后再决定是否重新提交。
            </span>
          ) : null}

          {conflict && latestDraft ? (
            <div className="conflict-compare">
              <div className="conflict-col">
                <div className="field-label">当前页面快照（提交时）</div>
                <div className="actions-row" style={{ gap: 6 }}>
                  <Badge tone="muted">r{draft.revision}</Badge>
                  <Badge tone={DRAFT_STATUS_META[draft.status]?.tone ?? "muted"}>
                    {DRAFT_STATUS_META[draft.status]?.label ?? draft.status}
                  </Badge>
                </div>
                <pre className="conflict-pre">
                  首标题：{draft.content.titles?.[0] ?? "—"}
                  {"\n"}我的待提交意见：{reason || "（空）"}
                </pre>
              </div>
              <div className="conflict-col">
                <div className="field-label">服务端最新修订</div>
                <div className="actions-row" style={{ gap: 6 }}>
                  <Badge tone="accent">r{latestDraft.revision}</Badge>
                  <Badge tone={DRAFT_STATUS_META[latestDraft.status]?.tone ?? "muted"}>
                    {DRAFT_STATUS_META[latestDraft.status]?.label ?? latestDraft.status}
                  </Badge>
                </div>
                <pre className="conflict-pre">
                  首标题：{latestDraft.content.titles?.[0] ?? "—"}
                  {"\n"}正文预览：{(latestDraft.content.body ?? "").slice(0, 180)}
                </pre>
              </div>
            </div>
          ) : null}
        </div>
      ) : null}

      {ok ? (
        <div className="notice notice-ok" role="status">
          {ok}
        </div>
      ) : null}

      <label className="field">
        <span className="field-label">审核意见（驳回必填，批准选填）</span>
        <textarea
          className="textarea"
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          placeholder="例如：四页图文要点均与来源页一致，无夸大承诺，批准发布；或：第 2 页表述需按原稿修正"
          disabled={!isReviewer || !pending || busy !== null}
        />
      </label>

      <div className="actions-row">
        <button
          type="button"
          className="btn btn-ok"
          onClick={() => submit("approve")}
          disabled={!isReviewer || !pending || busy !== null}
        >
          {busy === "approve" ? "提交中…" : `批准修订 r${draft.revision}`}
        </button>
        <button
          type="button"
          className="btn btn-danger-solid"
          onClick={() => submit("reject")}
          disabled={!isReviewer || !pending || busy !== null}
        >
          {busy === "reject" ? "提交中…" : `驳回修订 r${draft.revision}`}
        </button>
      </div>
    </div>
  );
}
