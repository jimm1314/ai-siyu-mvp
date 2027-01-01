"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { Badge } from "@/components/Badge";
import type { DraftDetail, PublicationDetail } from "@/lib/admin";
import { callAdmin, type AdminRole } from "@/lib/admin-client";
import { PUBLICATION_STATUS_META, formatTime, shortId } from "@/lib/format";

type Props = {
  draft: DraftDetail;
  role: AdminRole;
  initialPublication: PublicationDetail | null;
  initialPublications: PublicationDetail[];
};

const CARD_INDICES = [1, 2, 3, 4] as const;

export default function PublicationPanel({
  draft,
  role,
  initialPublication,
  initialPublications,
}: Props) {
  const router = useRouter();
  const [publications, setPublications] = useState<PublicationDetail[]>(initialPublications);
  const [publication, setPublication] = useState<PublicationDetail | null>(initialPublication);
  const [channel, setChannel] = useState(initialPublication?.channel ?? "xiaohongshu");
  const [accountAlias, setAccountAlias] = useState(initialPublication?.account_alias ?? "主号");
  const [outcome, setOutcome] = useState<"submitted" | "timeout">("submitted");
  const [artifactUrl, setArtifactUrl] = useState(initialPublication?.artifact_url ?? "");
  const [receipt, setReceipt] = useState(initialPublication?.receipt ?? "");
  const [manualVerified, setManualVerified] = useState(false);
  const [busy, setBusy] = useState<"prepare" | "confirm" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);
  const [lightboxCard, setLightboxCard] = useState<number | null>(null);
  const [failedCards, setFailedCards] = useState<Record<string, boolean>>({});

  const isOperator = role === "operator";
  const approved = draft.status === "approved" && draft.approved_revision === draft.revision;

  useEffect(() => {
    setPublications(initialPublications);
    if (initialPublication) {
      setPublication(initialPublication);
    }
  }, [initialPublication?.publication_id, initialPublication?.version, initialPublications.length]);

  // 灯箱键盘导航（ESC 关闭、左右方向键切换 1..4）
  useEffect(() => {
    if (lightboxCard === null) {
      return;
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setLightboxCard(null);
      } else if (event.key === "ArrowLeft") {
        setLightboxCard((prev) => (prev === null ? null : prev <= 1 ? 4 : prev - 1));
      } else if (event.key === "ArrowRight") {
        setLightboxCard((prev) => (prev === null ? null : prev >= 4 ? 1 : prev + 1));
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [lightboxCard]);

  function selectPublication(next: PublicationDetail) {
    setPublication(next);
    setChannel(next.channel);
    setAccountAlias(next.account_alias);
    setArtifactUrl(next.artifact_url ?? "");
    setReceipt(next.receipt ?? "");
    setManualVerified(false);
    setError(null);
  }

  async function prepare() {
    if (!isOperator) {
      return;
    }
    const trimmedChannel = channel.trim();
    const trimmedAlias = accountAlias.trim();
    if (!trimmedChannel || !trimmedAlias) {
      setError("渠道与账号别名不能为空");
      return;
    }
    setBusy("prepare");
    setError(null);
    setInfo(null);
    setConflict(false);
    const result = await callAdmin<PublicationDetail & { reused?: boolean }>(
      "api/v1/publications/prepare",
      role,
      {
        method: "POST",
        body: {
          draft_id: draft.draft_id,
          product_version_id: draft.product_version_id,
          channel: trimmedChannel,
          account_alias: trimmedAlias,
        },
      },
    );
    setBusy(null);
    if (!result.ok) {
      if (result.status === 409) {
        setConflict(true);
      }
      setError(`${result.message}（${result.code}，HTTP ${result.status}）`);
      return;
    }
    setPublication(result.data);
    setPublications((prev) => {
      const rest = prev.filter((item) => item.publication_id !== result.data.publication_id);
      return [result.data, ...rest];
    });
    setFailedCards({});
    setInfo(
      result.data.reused
        ? "已复用同渠道、同账号、同修订的发布包（含 4 张中文排版 PNG 图卡）。"
        : "发布包已生成：ZIP 内含 manifest.json、文案文本与 4 张 1080×1440 Pillow 中文图卡。",
    );
    router.replace(`/review/${draft.draft_id}?publication=${result.data.publication_id}`, {
      scroll: false,
    });
  }

  async function confirm() {
    if (!isOperator || !publication) {
      return;
    }
    setBusy("confirm");
    setError(null);
    setInfo(null);
    setConflict(false);
    const result = await callAdmin<PublicationDetail>(
      `api/v1/publications/${publication.publication_id}/confirm`,
      role,
      {
        method: "POST",
        body: {
          outcome,
          artifact_url: artifactUrl.trim() || null,
          receipt: receipt.trim() || null,
          manual_verified: manualVerified,
          version: publication.version,
        },
      },
    );
    setBusy(null);
    if (!result.ok) {
      if (result.status === 409) {
        setConflict(true);
      }
      setError(`${result.message}（${result.code}，HTTP ${result.status}）`);
      return;
    }
    setPublication(result.data);
    setPublications((prev) =>
      prev.map((item) =>
        item.publication_id === result.data.publication_id ? result.data : item,
      ),
    );
    const statusLabel =
      PUBLICATION_STATUS_META[result.data.status]?.label ?? result.data.status;
    setInfo(`回填已保存：当前状态「${statusLabel}」。`);
    router.refresh();
  }

  const pubMeta = publication
    ? (PUBLICATION_STATUS_META[publication.status] ?? {
        label: publication.status,
        tone: "muted" as const,
      })
    : null;
  const files = publication?.manifest?.files ?? {};
  const cacheBust = publication
    ? encodeURIComponent(publication.package_sha256?.slice(0, 10) ?? String(publication.version))
    : "";

  return (
    <div className="form-stack">
      <div>
        <h3 className="section-title" style={{ fontSize: 15 }}>
          发布包导出、中文图卡与回填（仅运营 operator）
        </h3>
        <p className="hint" style={{ marginTop: 4 }}>
          {approved
            ? "当前修订已通过审核：导出前自动复查销售授权，生成含 4 张中文图卡的 ZIP 发布包；随后按 T06 规范回填结果。"
            : "当前修订尚未通过审核，暂不可导出发布包；请先由审核人（reviewer）批准当前修订。"}
        </p>
      </div>

      {!isOperator ? (
        <div className="notice notice-info">
          当前是审核人身份：图卡与发布记录可只读预览；如需导出新发布包或回填状态，请切至「运营 operator」。
        </div>
      ) : null}

      {error ? (
        <div className="notice notice-err" role="alert">
          <div className="notice-row">
            <span>{error}</span>
            {conflict ? (
              <button
                type="button"
                className="btn btn-sm btn-ghost"
                onClick={() => router.refresh()}
              >
                刷新最新状态
              </button>
            ) : null}
          </div>
        </div>
      ) : null}
      {info ? (
        <div className="notice notice-ok" role="status">
          {info}
        </div>
      ) : null}

      {/* 导出发布包表单 */}
      <div className="card-warm card-compact form-stack">
        <div className="form-grid-2">
          <label className="field">
            <span className="field-label">渠道 channel</span>
            <input
              className="input"
              value={channel}
              onChange={(event) => setChannel(event.target.value)}
              disabled={!isOperator || !approved || busy !== null}
              placeholder="xiaohongshu"
            />
          </label>
          <label className="field">
            <span className="field-label">账号别名 account_alias</span>
            <input
              className="input"
              value={accountAlias}
              onChange={(event) => setAccountAlias(event.target.value)}
              disabled={!isOperator || !approved || busy !== null}
              placeholder="主号"
            />
          </label>
        </div>

        <div className="actions-row">
          <button
            type="button"
            className="btn btn-primary"
            onClick={prepare}
            disabled={!isOperator || !approved || busy !== null}
          >
            {busy === "prepare" ? "生成发布包与中文图卡中…" : "生成 / 复用发布包"}
          </button>

          {publications.length > 1 ? (
            <label className="actions-row" style={{ gap: 6 }}>
              <span className="small">历史发布记录：</span>
              <select
                className="select"
                style={{ width: "auto", minHeight: 32, padding: "4px 8px", fontSize: 12 }}
                value={publication?.publication_id ?? ""}
                onChange={(event) => {
                  const found = publications.find((p) => p.publication_id === event.target.value);
                  if (found) {
                    selectPublication(found);
                  }
                }}
              >
                {publications.map((p) => (
                  <option key={p.publication_id} value={p.publication_id}>
                    r{p.draft_revision} · {p.channel}/{p.account_alias} ·{" "}
                    {PUBLICATION_STATUS_META[p.status]?.label ?? p.status}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
        </div>
      </div>

      {/* 发布记录 + 实时中文 PNG 图卡墙 + ZIP 下载 */}
      {publication ? (
        <div className="card card-compact form-stack">
          <div className="section-head" style={{ marginBottom: 0 }}>
            <div className="actions-row" style={{ gap: 8 }}>
              <strong style={{ fontSize: 14 }}>发布记录 · {shortId(publication.publication_id)}</strong>
              {pubMeta ? <Badge tone={pubMeta.tone}>{pubMeta.label}</Badge> : null}
              <Badge tone="muted">
                r{publication.draft_revision} · v{publication.version}
              </Badge>
            </div>

            <a
              href={`/review-gateway/api/v1/publications/${publication.publication_id}/package`}
              download={`publication-${shortId(publication.publication_id)}.zip`}
              className="btn btn-sm btn-accent"
            >
              下载发布包 ZIP ↓
            </a>
          </div>

          {/* 4 张后端 Pillow 中文 PNG 图卡缩略图 */}
          <div>
            <div className="section-head" style={{ marginBottom: 8 }}>
              <div>
                <div className="field-label">后端实时渲染中文图卡（1080×1440 PNG）</div>
                <span className="small">
                  点击任意图卡放大检视排版；来源渲染器{" "}
                  <code>{String(publication.manifest?.renderer ?? "pillow-cjk")}</code>
                </span>
              </div>
            </div>

            <div className="png-gallery">
              {CARD_INDICES.map((idx) => {
                const cardUrl = `/review-gateway/api/v1/publications/${publication.publication_id}/cards/${idx}?v=${cacheBust}`;
                const cardKey = `${publication.publication_id}:${idx}`;
                const loadFailed = Boolean(failedCards[cardKey]);

                return (
                  <button
                    key={idx}
                    type="button"
                    className="png-card-btn"
                    onClick={() => setLightboxCard(idx)}
                    aria-label={`放大查看第 ${idx} 张中文图卡`}
                  >
                    <div className="png-thumb-wrap">
                      {loadFailed ? (
                        <span className="small">图卡加载失败</span>
                      ) : (
                        <img
                          src={cardUrl}
                          alt={`发布包第 ${idx} 张中文图卡`}
                          className="png-thumb"
                          loading="lazy"
                          onError={() =>
                            setFailedCards((prev) => ({ ...prev, [cardKey]: true }))
                          }
                        />
                      )}
                    </div>
                    <div className="png-caption tabular">
                      <span>0{idx}.png</span>
                      <span>放大 ↗</span>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          <dl className="kv-list">
            <dt>渠道 / 账号</dt>
            <dd>
              {publication.channel} · {publication.account_alias}
            </dd>
            <dt>包 SHA-256</dt>
            <dd>
              <span className="mono">{publication.package_sha256 ?? "—"}</span>
            </dd>
            <dt>作品链接</dt>
            <dd>{publication.artifact_url ?? "—"}</dd>
            <dt>回执 receipt</dt>
            <dd>{publication.receipt ?? "—"}</dd>
            <dt>提交 / 确认时间</dt>
            <dd className="tabular">
              {formatTime(publication.submitted_at)} / {formatTime(publication.confirmed_at)}
            </dd>
          </dl>

          {Object.keys(files).length > 0 ? (
            <details>
              <summary className="small" style={{ cursor: "pointer", fontWeight: 600 }}>
                查看 ZIP 清单（manifest.json 内含 {Object.keys(files).length} 个文件校验哈希）
              </summary>
              <ul
                style={{
                  margin: "8px 0 0",
                  paddingLeft: 18,
                  fontSize: 12,
                  color: "var(--ink-2)",
                }}
              >
                {Object.entries(files).map(([name, hash]) => (
                  <li key={name} className="tabular">
                    {name} · <span className="mono">{String(hash).slice(0, 14)}</span>
                  </li>
                ))}
              </ul>
            </details>
          ) : null}
        </div>
      ) : (
        <div className="empty-box">
          <p className="empty-box-title">尚未导出发布包</p>
          <span>草稿通过当前修订审核后，填写渠道与账号别名点击「生成 / 复用发布包」，此处将展示 4 张中文 PNG 图卡与 ZIP 下载入口。</span>
        </div>
      )}

      {/* T06 回填与人工核对表单 */}
      {publication && publication.status !== "confirmed" ? (
        <div className="card-warm card-compact form-stack">
          <h4 className="section-title" style={{ fontSize: 14 }}>
            回填发布结果（T06 未知态护栏）
          </h4>

          {publication.status === "unknown" ? (
            <div className="notice notice-warn">
              <strong>当前处于结果未知态（unknown）：</strong>
              <span>
                系统不会自动重试外发。请先人工登录渠道核对是否已真实发布，再勾选「已人工核对」并同时补齐作品链接{" "}
                <code>artifact_url</code> 与回执 <code>receipt</code> 后确认。
              </span>
            </div>
          ) : (
            <p className="hint">
              填写 <code>artifact_url</code> 与回执可直接确认；若渠道超时无响应请选择{" "}
              <code>timeout</code> 置为未知态，待人工核对后再确认。
            </p>
          )}

          <div className="form-grid-2">
            <label className="field">
              <span className="field-label">提交结果 outcome</span>
              <select
                className="select"
                value={outcome}
                onChange={(event) => setOutcome(event.target.value as "submitted" | "timeout")}
                disabled={!isOperator || busy !== null}
              >
                <option value="submitted">submitted（已提交 / 人工核对通过）</option>
                <option value="timeout">timeout（超时，置为结果未知）</option>
              </select>
            </label>
            <label className="field">
              <span className="field-label">作品链接 artifact_url</span>
              <input
                className="input"
                value={artifactUrl}
                onChange={(event) => setArtifactUrl(event.target.value)}
                disabled={!isOperator || busy !== null}
                placeholder="https://example.invalid/note/123"
              />
            </label>
          </div>

          <label className="field">
            <span className="field-label">平台回执 / 人工核对记录 receipt</span>
            <input
              className="input"
              value={receipt}
              onChange={(event) => setReceipt(event.target.value)}
              disabled={!isOperator || busy !== null}
              placeholder="例如：xhs-receipt-20260417-01"
            />
          </label>

          <label className="checkbox-inline">
            <input
              type="checkbox"
              checked={manualVerified}
              onChange={(event) => setManualVerified(event.target.checked)}
              disabled={!isOperator || busy !== null}
            />
            <span>已人工核对（从 unknown 转为 confirmed 时必须勾选）</span>
          </label>

          <div className="actions-row">
            <button
              type="button"
              className="btn btn-primary"
              onClick={confirm}
              disabled={!isOperator || busy !== null}
            >
              {busy === "confirm" ? "提交回填中…" : `提交回填（乐观锁 v${publication.version}）`}
            </button>
          </div>
        </div>
      ) : null}

      {/* 灯箱放大检视图卡弹窗 */}
      {publication && lightboxCard !== null ? (
        <div
          className="lightbox-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label={`第 ${lightboxCard} 张中文图卡放大预览`}
          onClick={(event) => {
            if (event.target === event.currentTarget) {
              setLightboxCard(null);
            }
          }}
        >
          <div className="lightbox-dialog">
            <div className="lightbox-head">
              <strong className="tabular">
                中文图卡 0{lightboxCard}.png（{lightboxCard} / 4 · 1080×1440）
              </strong>
              <button
                type="button"
                className="btn btn-sm btn-ghost"
                onClick={() => setLightboxCard(null)}
              >
                关闭 (Esc)
              </button>
            </div>
            <div className="lightbox-body">
              <img
                src={`/review-gateway/api/v1/publications/${publication.publication_id}/cards/${lightboxCard}?v=${cacheBust}`}
                alt={`发布包第 ${lightboxCard} 张中文图卡大图`}
                className="lightbox-img"
              />
            </div>
            <div className="lightbox-foot">
              <div className="actions-row">
                <button
                  type="button"
                  className="btn btn-sm btn-ghost"
                  onClick={() => setLightboxCard((prev) => (prev && prev > 1 ? prev - 1 : 4))}
                >
                  ← 上一张
                </button>
                <button
                  type="button"
                  className="btn btn-sm btn-ghost"
                  onClick={() => setLightboxCard((prev) => (prev && prev < 4 ? prev + 1 : 1))}
                >
                  下一张 →
                </button>
              </div>
              <a
                href={`/review-gateway/api/v1/publications/${publication.publication_id}/cards/${lightboxCard}`}
                download={`card-0${lightboxCard}-${shortId(publication.publication_id)}.png`}
                className="btn btn-sm btn-primary"
              >
                下载此张 PNG
              </a>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
