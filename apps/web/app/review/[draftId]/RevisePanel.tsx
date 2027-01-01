"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import type { DraftDetail, Slide } from "@/lib/admin";
import { callAdmin, type AdminRole } from "@/lib/admin-client";

import styles from "../review.module.css";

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
  const [savedNote, setSavedNote] = useState<{ revision: number; message: string } | null>(null);

  const isOperator = role === "operator";

  // 草稿刷新（修订号或内容哈希变化）后，表单回到最新内容，并清掉上一次的冲突/错误。
  useEffect(() => {
    setTitlesText((draft.content.titles ?? []).join("\n"));
    setBody(draft.content.body ?? "");
    setSlides(initialSlides(draft));
    setTagsText((draft.content.tags ?? []).join("，"));
    setError(null);
    setConflict(false);
  }, [draft.draft_id, draft.revision, draft.content_hash]);

  const okMessage = savedNote && savedNote.revision === draft.revision ? savedNote.message : null;

  function updateSlide(index: number, patch: Partial<SlideDraft>) {
    setSlides((current) =>
      current.map((slide, position) => (position === index ? { ...slide, ...patch } : slide)),
    );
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
        setConflict(true);
      }
      setError(`${result.message}（${result.code}）`);
      return;
    }
    setSavedNote({
      revision: result.data.revision,
      message: `已保存修订 r${result.data.revision}：旧审批已失效，需重新审核。`,
    });
    router.refresh();
  }

  return (
    <div className={styles.card}>
      <h3 className={styles.sectionTitle}>修订（运营 operator）</h3>
      <p className={styles.hint}>
        保存后修订号 +1（r{draft.revision} → r{draft.revision + 1}），草稿回到待审、旧审批失效；claims 与
        review 不可修改。
      </p>
      {!isOperator ? (
        <p className={styles.hint}>当前是审核人身份：切换到「运营 operator」后才能修订草稿。</p>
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
      {okMessage ? (
        <div className={styles.noticeOk} style={{ marginBottom: 10 }}>
          {okMessage}
        </div>
      ) : null}

      <div className={styles.form}>
        <label className={styles.field}>
          <span className={styles.label}>标题候选（每行一个，1–5 个）</span>
          <textarea
            className={styles.textarea}
            value={titlesText}
            onChange={(event) => setTitlesText(event.target.value)}
            disabled={!isOperator || busy}
          />
        </label>

        <label className={styles.field}>
          <span className={styles.label}>正文</span>
          <textarea
            className={styles.textarea}
            value={body}
            onChange={(event) => setBody(event.target.value)}
            disabled={!isOperator || busy}
            style={{ minHeight: 140 }}
          />
        </label>

        <div className={styles.row}>
          {slides.map((slide, position) => (
            <div key={position} className={styles.field}>
              <label className={styles.field}>
                <span className={styles.label}>第 {position + 1} 页 · 小标题</span>
                <input
                  className={styles.input}
                  value={slide.heading}
                  onChange={(event) => updateSlide(position, { heading: event.target.value })}
                  disabled={!isOperator || busy}
                  maxLength={200}
                />
              </label>
              <label className={styles.field}>
                <span className={styles.label}>第 {position + 1} 页 · 文案</span>
                <textarea
                  className={styles.textarea}
                  value={slide.text}
                  onChange={(event) => updateSlide(position, { text: event.target.value })}
                  disabled={!isOperator || busy}
                  maxLength={5000}
                />
              </label>
            </div>
          ))}
        </div>

        <label className={styles.field}>
          <span className={styles.label}>标签（逗号分隔）</span>
          <input
            className={styles.input}
            value={tagsText}
            onChange={(event) => setTagsText(event.target.value)}
            disabled={!isOperator || busy}
          />
        </label>

        <div className={styles.actions}>
          <button
            type="button"
            className={styles.buttonPrimary}
            onClick={submit}
            disabled={!isOperator || busy}
          >
            {busy ? "保存中…" : `保存修订（r${draft.revision} → r${draft.revision + 1}）`}
          </button>
        </div>
      </div>
    </div>
  );
}
