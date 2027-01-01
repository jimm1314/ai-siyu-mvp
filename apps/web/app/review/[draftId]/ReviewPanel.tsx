"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import type { DraftDetail } from "@/lib/admin";
import { callAdmin, type AdminRole } from "@/lib/admin-client";

import styles from "../review.module.css";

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

  const isReviewer = role === "reviewer";
  const pending = draft.status === "draft";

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
      }
      setError(`${result.message}（${result.code}）`);
      return;
    }
    setOk(
      decision === "approve"
        ? `已批准修订 r${result.data.revision}`
        : `已驳回修订 r${result.data.revision}`,
    );
    setReason("");
    router.refresh();
  }

  return (
    <div className={styles.card}>
      <h3 className={styles.sectionTitle}>审核（审核人 reviewer）</h3>
      <p className={styles.hint}>
        {pending
          ? `当前修订 r${draft.revision} 待审：批准后运营才能导出发布包；驳回必须填写原因。`
          : `当前修订 r${draft.revision} 已评审（${
              draft.status === "approved" ? "已通过" : "已驳回"
            }）；运营修订产生新修订号后才能再次审核。`}
      </p>
      {!isReviewer ? (
        <p className={styles.hint}>当前是运营身份：切换到「审核人 reviewer」后才能批准或驳回。</p>
      ) : null}

      {error ? (
        <div className={styles.noticeErr} style={{ marginBottom: 10 }}>
          {error}
          {conflict ? (
            <>
              {" "}
              <button
                type="button"
                className={styles.buttonGhost}
                onClick={() => router.refresh()}
              >
                刷新最新草稿
              </button>
            </>
          ) : null}
        </div>
      ) : null}
      {ok ? (
        <div className={styles.noticeOk} style={{ marginBottom: 10 }}>
          {ok}
        </div>
      ) : null}

      <div className={styles.form}>
        <label className={styles.field}>
          <span className={styles.label}>审核意见（驳回必填）</span>
          <textarea
            className={styles.textarea}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            placeholder="例如：四页文案与来源一致，可以发布；或：第 2 页表述需修改"
            disabled={!isReviewer || !pending || busy !== null}
          />
        </label>
        <div className={styles.actions}>
          <button
            type="button"
            className={styles.buttonPrimary}
            onClick={() => submit("approve")}
            disabled={!isReviewer || !pending || busy !== null}
          >
            {busy === "approve" ? "提交中…" : `批准修订 r${draft.revision}`}
          </button>
          <button
            type="button"
            className={styles.buttonDanger}
            onClick={() => submit("reject")}
            disabled={!isReviewer || !pending || busy !== null}
          >
            {busy === "reject" ? "提交中…" : `驳回修订 r${draft.revision}`}
          </button>
        </div>
      </div>
    </div>
  );
}
