"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { Badge } from "@/components/Badge";
import type { DraftDetail, Slide } from "@/lib/admin";
import { callAdmin, type AdminRole } from "@/lib/admin-client";

type Props = { draft: DraftDetail; role: AdminRole };

type SlideDraft = { heading: string; text: string };

type ReviseResponse = {
  draft_id: string;
  revision: number;
  status: string;
  approved_revision: number | null;
  content_hash: string;
};

function initialSlides(draft: DraftDetail): SlideDraft[] {
  const byIndex = new Map<number, Slide>();
  for (const slide of draft.content.slides ?? []) {
    if (slide && typeof slide.index === "number") {
      byIndex.set(slide.index, slide);
    }
  }
  return [1, 2, 3, 4].map((index) => ({
    heading: byIndex.get(index)?.heading ?? "",
    text: byIndex.get(index)?.text ?? "",
  }));
}

export default function RevisePanel({ draft, role }: Props) {
  const router = useRouter();
  const [titlesText, setTitlesText] = useState((draft.content.titles ?? []).join("\n"));
  const [body, setBody] = useState(draft.content.body ?? "");
  const [slides, setSlides] = useState<SlideDraft[]>(() => initialSlides(draft));
  const [tagsText, setTagsText] = useState((draft.content.tags ?? []).join("，"));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);
  const [latestDraft, setLatestDraft] = useState<DraftDetail | null>(null);
  const [loadingLatest, setLoadingLatest] = useState(false);
  const [savedNote, setSavedNote] = useState<{ revision: number; message: string } | null>(null);
  const preserveOnConflict = useRef(false);

  const isOperator = role === "operator";

  // 当服务端修订号或内容哈希变化，且非冲突保留模式时，回填最新草稿
  useEffect(() => {
    if (preserveOnConflict.current) {
      return;
    }
    setTitlesText((draft.content.titles ?? []).join("\n"));
    setBody(draft.content.body ?? "");
    setSlides(initialSlides(draft));
    setTagsText((draft.content.tags ?? []).join("，"));
    setError(null);
    setConflict(false);
    setLatestDraft(null);
  }, [draft.draft_id, draft.revision, draft.content_hash]);

  const okMessage = savedNote && savedNote.revision === draft.revision ? savedNote.message : null;

  function updateSlide(index: number, patch: Partial<SlideDraft>) {
    setSlides((current) =>
      current.map((slide, position) => (position === index ? { ...slide, ...patch } : slide)),
    );
  }

  async function inspectLatest() {
    setLoadingLatest(true);
    const res = await callAdmin<DraftDetail>(`api/v1/drafts/${draft.draft_id}`, role);
    setLoadingLatest(false);
    if (res.ok) {
      setLatestDraft(res.data);
    }
  }

  function applyLatestAndRefresh() {
    preserveOnConflict.current = false;
    if (latestDraft) {
      setTitlesText((latestDraft.content.titles ?? []).join("\n"));
      setBody(latestDraft.content.body ?? "");
      setSlides(initialSlides(latestDraft));
      setTagsText((latestDraft.content.tags ?? []).join("，"));
    }
    setConflict(false);
    setError(null);
    setLatestDraft(null);
    router.refresh();
  }

  async function submit() {
    if (!isOperator) {
      return;
    }
    const titles = titlesText
      .split("\n")
      .map((title) => title.trim())
      .filter((title) => title.length > 0);
    if (titles.length < 1 || titles.length > 5) {
      setError("标题需要 1–5 个（每行一个）");
      return;
    }
    const tags = tagsText
      .split(/[,，]/)
      .map((tag) => tag.trim())
      .filter((tag) => tag.length > 0);
    const payloadSlides = slides.map((slide, position) => ({
      index: position + 1,
      heading: slide.heading.trim(),
      text: slide.text.trim(),
    }));

    setBusy(true);
    setError(null);
    setConflict(false);
    const result = await callAdmin<ReviseResponse>(
      `api/v1/drafts/${draft.draft_id}/revise`,
      role,
      {
        method: "POST",
        body: {
          revision: draft.revision,
          content: { titles, body, slides: payloadSlides, tags },
        },
      },
    );
    setBusy(false);
    if (!result.ok) {
      if (result.status === 409) {
        preserveOnConflict.current = true;
        setConflict(true);
        await inspectLatest();
      }
      setError(`${result.message}（${result.code}，HTTP ${result.status}）`);
      return;
    }
    preserveOnConflict.current = false;
    setLatestDraft(null);
    setSavedNote({
      revision: result.data.revision,
      message: `已保存修订 r${result.data.revision}：旧审批自动失效，草稿回到待审，请由审核人重新批准。`,
    });
    router.refresh();
  }

  return (
    <div className="form-stack">
      <div>
        <h3 className="section-title" style={{ fontSize: 15 }}>
          修订文案（仅运营 operator）
        </h3>
        <p className="hint" style={{ marginTop: 4 }}>
          保存后修订号递增（r{draft.revision} → r{draft.revision + 1}），草稿回到待审且旧审批失效；
          <code>claims</code> 与 <code>review</code> 受系统保护不可修改。
        </p>
      </div>

      {!isOperator ? (
        <div className="notice notice-info">
          当前是审核人身份：请在上方角色栏切换至「运营 operator」后再编辑与保存修订。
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
                  {loadingLatest ? "拉取中…" : "拉取最新对比"}
                </button>
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  onClick={applyLatestAndRefresh}
                >
                  采用新版并刷新
                </button>
              </div>
            ) : null}
          </div>

          {conflict ? (
            <span className="small" style={{ color: "inherit" }}>
              检测到并发修订冲突（409）：您在下方编辑的所有内容均已保留，可先对照服务端最新版合并后再提交。
            </span>
          ) : null}

          {conflict && latestDraft ? (
            <div className="conflict-compare">
              <div className="conflict-col">
                <div className="actions-row" style={{ gap: 6 }}>
                  <span className="field-label">我的未保存草稿</span>
                  <Badge tone="warn">基于 r{draft.revision}</Badge>
                </div>
                <pre className="conflict-pre">
                  标题：{"\n"}
                  {titlesText}
                  {"\n\n"}正文：{"\n"}
                  {body}
                </pre>
              </div>
              <div className="conflict-col">
                <div className="actions-row" style={{ gap: 6 }}>
                  <span className="field-label">服务端最新草稿</span>
                  <Badge tone="accent">r{latestDraft.revision}</Badge>
                </div>
                <pre className="conflict-pre">
                  标题：{"\n"}
                  {(latestDraft.content.titles ?? []).join("\n")}
                  {"\n\n"}正文：{"\n"}
                  {latestDraft.content.body ?? ""}
                </pre>
              </div>
            </div>
          ) : null}
        </div>
      ) : null}

      {okMessage ? (
        <div className="notice notice-ok" role="status">
          {okMessage}
        </div>
      ) : null}

      <label className="field">
        <span className="field-label">标题候选（每行一个，1–5 个）</span>
        <textarea
          className="textarea"
          value={titlesText}
          onChange={(event) => setTitlesText(event.target.value)}
          disabled={!isOperator || busy}
        />
      </label>

      <label className="field">
        <span className="field-label">笔记正文</span>
        <textarea
          className="textarea"
          style={{ minHeight: 120 }}
          value={body}
          onChange={(event) => setBody(event.target.value)}
          disabled={!isOperator || busy}
        />
      </label>

      <div className="form-grid-2">
        {slides.map((slide, position) => (
          <div key={position} className="card-warm card-compact form-stack" style={{ gap: 8 }}>
            <strong className="small tabular">第 {position + 1} 页图卡</strong>
            <label className="field">
              <span className="field-label">小标题</span>
              <input
                className="input"
                value={slide.heading}
                onChange={(event) => updateSlide(position, { heading: event.target.value })}
                disabled={!isOperator || busy}
                maxLength={200}
              />
            </label>
            <label className="field">
              <span className="field-label">卡片正文</span>
              <textarea
                className="textarea"
                style={{ minHeight: 76 }}
                value={slide.text}
                onChange={(event) => updateSlide(position, { text: event.target.value })}
                disabled={!isOperator || busy}
                maxLength={5000}
              />
            </label>
          </div>
        ))}
      </div>

      <label className="field">
        <span className="field-label">标签（中英文逗号分隔）</span>
        <input
          className="input"
          value={tagsText}
          onChange={(event) => setTagsText(event.target.value)}
          disabled={!isOperator || busy}
        />
      </label>

      <div className="actions-row">
        <button
          type="button"
          className="btn btn-primary"
          onClick={submit}
          disabled={!isOperator || busy}
        >
          {busy ? "保存中…" : `保存修订（r${draft.revision} → r${draft.revision + 1}）`}
        </button>
      </div>
    </div>
  );
}
