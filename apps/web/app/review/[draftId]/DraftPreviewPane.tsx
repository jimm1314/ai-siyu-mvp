"use client";

import { useState, type CSSProperties } from "react";

import type { DraftDetail } from "@/lib/admin";
import { SLIDE_THEMES } from "@/lib/format";

function normalizedSlides(draft: DraftDetail) {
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

function splitBullets(text: string): string[] {
  const cleaned = text.replace(/\r\n/g, "\n").trim();
  if (!cleaned) {
    return ["（本页暂未填写文案）"];
  }
  const lines = cleaned
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
  if (lines.length === 1 && lines[0].length > 36) {
    const parts = lines[0]
      .split(/(?<=[。；;！？])/)
      .map((p) => p.trim())
      .filter(Boolean);
    if (parts.length >= 2) {
      return parts.slice(0, 6);
    }
  }
  return lines.slice(0, 6);
}

export default function DraftPreviewPane({ draft }: { draft: DraftDetail }) {
  const slides = normalizedSlides(draft);
  const [activeIndex, setActiveIndex] = useState<number>(0);

  const current = slides[activeIndex] ?? slides[0];
  const theme = SLIDE_THEMES[activeIndex % SLIDE_THEMES.length];
  const bullets = splitBullets(current.text);
  const titles = draft.content.titles ?? [];
  const tags = draft.content.tags ?? [];

  const stageVars = {
    "--slide-bg": theme.bg,
    "--slide-band": theme.band,
    "--slide-accent": theme.accent,
    "--slide-accent-soft": theme.accentSoft,
    "--slide-border": theme.border,
    "--slide-ink": theme.ink,
  } as CSSProperties;

  return (
    <>
      {/* 3:4 手机图文卡片容器 */}
      <section className="phone-card-shell" aria-label="手机图文 3:4 逐页预览">
        <div className="section-head" style={{ marginBottom: 0 }}>
          <div>
            <h2 className="section-title" style={{ fontSize: 15 }}>
              手机图文 3:4 预览
            </h2>
            <p className="small" style={{ margin: "2px 0 0" }}>
              与导出 PNG 图卡同源配色，切换查看全部 4 页草稿内容
            </p>
          </div>
          <span className="small tabular">
            第 {current.index} / 4 页
          </span>
        </div>

        <div className="phone-stage" style={stageVars}>
          <div className="phone-band">
            <span className="phone-band-pill">备考干货 · 笔记卡</span>
            <span className="phone-band-page">0{current.index} / 04</span>
          </div>

          <div className="phone-body">
            <div className="phone-heading-wrap">
              <span className="phone-heading-bar" aria-hidden="true" />
              <h3 className="phone-heading">
                {current.heading || `第 ${current.index} 页重点`}
              </h3>
            </div>

            <div className="phone-white-panel">
              <span className="phone-stage-badge">{theme.badge}</span>
              <ul className="phone-bullets">
                {bullets.map((line, idx) => (
                  <li key={idx}>
                    <span className="phone-bullet-dot" aria-hidden="true" />
                    <span>{line}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>

          <div className="phone-foot">
            <div className="phone-progress" aria-hidden="true">
              {[0, 1, 2, 3].map((idx) => (
                <span
                  key={idx}
                  className={
                    idx === activeIndex
                      ? "phone-progress-seg phone-progress-seg-active"
                      : "phone-progress-seg"
                  }
                />
              ))}
            </div>
            <span className="small tabular" style={{ fontSize: 10 }}>
              SLIDE 0{current.index} / 04
            </span>
          </div>
        </div>

        {/* 分页切换器 */}
        <div className="slide-pager">
          <button
            type="button"
            className="btn btn-sm btn-ghost"
            onClick={() => setActiveIndex((prev) => (prev - 1 + 4) % 4)}
            aria-label="上一页"
          >
            ← 上一页
          </button>

          <div className="slide-dots" role="tablist" aria-label="图卡页码">
            {slides.map((slide, idx) => (
              <button
                key={slide.index}
                type="button"
                role="tab"
                aria-selected={idx === activeIndex}
                className={
                  idx === activeIndex ? "slide-dot-btn slide-dot-btn-active" : "slide-dot-btn"
                }
                onClick={() => setActiveIndex(idx)}
              >
                P{slide.index}
              </button>
            ))}
          </div>

          <button
            type="button"
            className="btn btn-sm btn-ghost"
            onClick={() => setActiveIndex((prev) => (prev + 1) % 4)}
            aria-label="下一页"
          >
            下一页 →
          </button>
        </div>
      </section>

      {/* 标题候选、正文、标签 */}
      <section className="card card-compact form-stack" aria-label="标题、正文与标签">
        <div>
          <h3 className="section-title" style={{ fontSize: 14, marginBottom: 6 }}>
            标题候选（{titles.length}）
          </h3>
          {titles.length === 0 ? (
            <p className="hint">（无标题）</p>
          ) : (
            <ol style={{ margin: 0, paddingLeft: 18, display: "flex", flexDirection: "column", gap: 4 }}>
              {titles.map((t, idx) => (
                <li key={idx} style={{ fontWeight: idx === 0 ? 600 : 400 }}>
                  {t}
                </li>
              ))}
            </ol>
          )}
        </div>

        <div>
          <h3 className="section-title" style={{ fontSize: 14, marginBottom: 6 }}>
            笔记正文
          </h3>
          <pre className="page-text">{draft.content.body || "（无正文）"}</pre>
        </div>

        <div>
          <h3 className="section-title" style={{ fontSize: 14, marginBottom: 6 }}>
            话题标签
          </h3>
          {tags.length === 0 ? (
            <p className="hint">（无标签）</p>
          ) : (
            <div className="tag-list">
              {tags.map((tag, idx) => (
                <span key={idx} className="tag-chip">
                  #{tag.replace(/^#/, "")}
                </span>
              ))}
            </div>
          )}
        </div>
      </section>
    </>
  );
}
