"use client";

import { useState } from "react";

import { Badge } from "@/components/Badge";
import type { DraftDetail, PublicationDetail } from "@/lib/admin";

import PublicationPanel from "./PublicationPanel";
import ReviewPanel from "./ReviewPanel";
import RevisePanel from "./RevisePanel";

type ReviewRole = "reviewer" | "operator";
type WorkbenchTab = "review" | "revise" | "publication";

type Props = {
  draft: DraftDetail;
  initialPublication: PublicationDetail | null;
  initialPublications: PublicationDetail[];
};

export default function DraftWorkbench({
  draft,
  initialPublication,
  initialPublications,
}: Props) {
  const defaultTab: WorkbenchTab =
    draft.status === "approved"
      ? "publication"
      : draft.status === "rejected"
        ? "revise"
        : "review";

  const [role, setRole] = useState<ReviewRole>(
    draft.status === "draft" ? "reviewer" : "operator",
  );
  const [activeTab, setActiveTab] = useState<WorkbenchTab>(defaultTab);

  return (
    <section className="card" aria-label="审核、修订与发布操作">
      {/* 角色切换条 */}
      <div className="role-bar" style={{ marginBottom: 16 }}>
        <div>
          <div style={{ fontWeight: 700, fontSize: 13 }}>当前演示身份</div>
          <div className="small">
            {role === "reviewer"
              ? "审核人 reviewer · 可批准或驳回当前待审修订"
              : "运营 operator · 可修订文案、导出发布包与回填发布结果"}
          </div>
        </div>

        <div className="role-switch" role="group" aria-label="审核台演示角色切换">
          <button
            type="button"
            className={role === "reviewer" ? "role-btn role-btn-active" : "role-btn"}
            onClick={() => setRole("reviewer")}
            aria-pressed={role === "reviewer"}
          >
            审核人 reviewer
          </button>
          <button
            type="button"
            className={role === "operator" ? "role-btn role-btn-active" : "role-btn"}
            onClick={() => setRole("operator")}
            aria-pressed={role === "operator"}
          >
            运营 operator
          </button>
        </div>
      </div>

      {/* 三段式工作标签（保持子面板挂载，切换不丢失输入） */}
      <div className="tabs" role="tablist" aria-label="操作面板">
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "review"}
          className={activeTab === "review" ? "tab-btn tab-btn-active" : "tab-btn"}
          onClick={() => setActiveTab("review")}
        >
          <span>1. 审核评审</span>
          <Badge tone={draft.status === "draft" ? "warn" : draft.status === "approved" ? "ok" : "err"}>
            {draft.status === "draft" ? "待审" : draft.status === "approved" ? "已通过" : "已驳回"}
          </Badge>
        </button>

        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "revise"}
          className={activeTab === "revise" ? "tab-btn tab-btn-active" : "tab-btn"}
          onClick={() => setActiveTab("revise")}
        >
          <span>2. 修订文案</span>
          <Badge tone="muted">r{draft.revision}</Badge>
        </button>

        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "publication"}
          className={activeTab === "publication" ? "tab-btn tab-btn-active" : "tab-btn"}
          onClick={() => setActiveTab("publication")}
        >
          <span>3. 发布包与中文图卡</span>
          {initialPublication ? (
            <Badge tone={initialPublication.status === "confirmed" ? "ok" : "accent"}>
              已导出
            </Badge>
          ) : null}
        </button>
      </div>

      <div hidden={activeTab !== "review"}>
        <ReviewPanel draft={draft} role={role} />
      </div>

      <div hidden={activeTab !== "revise"}>
        <RevisePanel draft={draft} role={role} />
      </div>

      <div hidden={activeTab !== "publication"}>
        <PublicationPanel
          draft={draft}
          role={role}
          initialPublication={initialPublication}
          initialPublications={initialPublications}
        />
      </div>
    </section>
  );
}
