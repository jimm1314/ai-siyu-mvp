"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import type { DraftDetail, PublicationDetail } from "@/lib/admin";
import { callAdmin, type AdminRole } from "@/lib/admin-client";

import styles from "../review.module.css";

type Props = {
  draft: DraftDetail;
  role: AdminRole;
  initialPublication: PublicationDetail | null;
};

const PUBLICATION_STATUS: Record<string, string> = {
  prepared: "已生成发布包（待回填）",
  submitted: "已提交",
  pending_verification: "待核对",
  unknown: "结果未知（需人工核对）",
  confirmed: "已确认",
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

export default function PublicationPanel({ draft, role, initialPublication }: Props) {
  const router = useRouter();
  const [publication, setPublication] = useState<PublicationDetail | null>(initialPublication);
  const [channel, setChannel] = useState(initialPublication?.channel ?? "xiaohongshu");
  const [accountAlias, setAccountAlias] = useState(initialPublication?.account_alias ?? "主号");
  const [outcome, setOutcome] = useState<"submitted" | "timeout">("submitted");
  const [artifactUrl, setArtifactUrl] = useState("");
  const [receipt, setReceipt] = useState("");
  const [manualVerified, setManualVerified] = useState(false);
  const [busy, setBusy] = useState<"prepare" | "confirm" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);

  const isOperator = role === "operator";
  const approved = draft.status === "approved" && draft.approved_revision === draft.revision;

  // 服务端刷新（例如地址栏 publication 参数变化）后同步发布记录。
  useEffect(() => {
    if (initialPublication) {
      setPublication(initialPublication);
    }
  }, [initialPublication?.publication_id, initialPublication?.version]);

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
      setError(`${result.message}（${result.code}）`);
      return;
    }
    setPublication(result.data);
    setInfo(
      result.data.reused
        ? "复用已有发布包（同渠道、同账号、同草稿修订，不重复打包）。"
        : "发布包已生成：ZIP 内含 manifest.json、title/body/tags 文本与 4 张 PNG 卡片。",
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
      setError(`${result.message}（${result.code}）`);
      return;
    }
    setPublication(result.data);
    setInfo(`回填已保存：${PUBLICATION_STATUS[result.data.status] ?? result.data.status}`);
    router.refresh();
  }

  const files = publication?.manifest?.files ?? {};

  return (
    <div className={styles.card}>
      <h3 className={styles.sectionTitle}>发布包与回填（运营 operator）</h3>
      <p className={styles.hint}>
        {approved
          ? "草稿已通过当前修订审核：可导出发布包（导出前会复查销售授权），再回填提交结果。"
          : "草稿未通过当前修订的审核，暂不能导出发布包；先由审核人批准当前修订。"}
      </p>
      {!isOperator ? (
        <p className={styles.hint}>当前是审核人身份：切换到「运营 operator」后才能导出与回填。</p>
      ) : null}

      {error ? (
        <div className={styles.noticeErr} style={{ marginBottom: 10 }}>
          {error}
          {conflict ? (
            <>
              {" "}
              <button type="button" className={styles.buttonGhost} onClick={() => router.refresh()}>
                刷新最新状态
              </button>
            </>
          ) : null}
        </div>
      ) : null}
      {info ? (
        <div className={styles.noticeOk} style={{ marginBottom: 10 }}>
          {info}
        </div>
      ) : null}

      <div className={styles.form}>
        <div className={styles.row}>
          <label className={styles.field}>
            <span className={styles.label}>渠道</span>
            <input
              className={styles.input}
              value={channel}
              onChange={(event) => setChannel(event.target.value)}
              disabled={!isOperator || !approved || busy !== null}
              placeholder="xiaohongshu"
            />
          </label>
          <label className={styles.field}>
            <span className={styles.label}>账号别名</span>
            <input
              className={styles.input}
              value={accountAlias}
              onChange={(event) => setAccountAlias(event.target.value)}
              disabled={!isOperator || !approved || busy !== null}
              placeholder="主号"
            />
          </label>
        </div>
        <div className={styles.actions}>
          <button
            type="button"
            className={styles.buttonPrimary}
            onClick={prepare}
            disabled={!isOperator || !approved || busy !== null}
          >
            {busy === "prepare" ? "生成中…" : "生成 / 复用发布包"}
          </button>
        </div>

        {publication ? (
          <div className={styles.card}>
            <h4 className={styles.sectionTitle}>发布记录</h4>
            <dl className={styles.kv}>
              <dt>状态</dt>
              <dd>
                {PUBLICATION_STATUS[publication.status] ?? publication.status}（
                <span className={styles.mono}>{publication.status}</span>）
              </dd>
              <dt>发布记录 ID</dt>
              <dd>
                <span className={styles.mono}>{publication.publication_id}</span>
              </dd>
              <dt>草稿修订</dt>
              <dd>r{publication.draft_revision}</dd>
              <dt>渠道 / 账号</dt>
              <dd>
                {publication.channel} · {publication.account_alias}
              </dd>
              <dt>记录版本</dt>
              <dd>v{publication.version}</dd>
              <dt>包 SHA-256</dt>
              <dd>
                <span className={styles.mono}>{publication.package_sha256 ?? "—"}</span>
              </dd>
              <dt>包内文件</dt>
              <dd>
                {Object.keys(files).length === 0 ? (
                  "—"
                ) : (
                  <ul className={styles.fileList}>
                    {Object.entries(files).map(([name, hash]) => (
                      <li key={name}>
                        {name} · <span className={styles.mono}>{String(hash).slice(0, 12)}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </dd>
              <dt>artifact_url</dt>
              <dd>{publication.artifact_url ?? "—"}</dd>
              <dt>回执 receipt</dt>
              <dd>{publication.receipt ?? "—"}</dd>
              <dt>提交时间</dt>
              <dd>{formatTime(publication.submitted_at)}</dd>
              <dt>确认时间</dt>
              <dd>{formatTime(publication.confirmed_at)}</dd>
            </dl>
          </div>
        ) : (
          <p className={styles.hint}>尚未生成发布包：填写渠道与账号别名后点击「生成 / 复用发布包」。</p>
        )}

        {publication && publication.status !== "confirmed" ? (
          <div className={styles.card}>
            <h4 className={styles.sectionTitle}>回填提交结果</h4>
            <p className={styles.hint}>
              提交成功需同时填写 artifact_url 与回执；结果未知（timeout）会置为 unknown、不自动重试，
              之后只有勾选人工核对并补齐 artifact_url 与回执才能转为已确认。
            </p>
            <div className={styles.form}>
              <div className={styles.row}>
                <label className={styles.field}>
                  <span className={styles.label}>结果</span>
                  <select
                    className={styles.select}
                    value={outcome}
                    onChange={(event) => setOutcome(event.target.value as "submitted" | "timeout")}
                    disabled={!isOperator || busy !== null}
                  >
                    <option value="submitted">submitted（已提交）</option>
                    <option value="timeout">timeout（结果未知）</option>
                  </select>
                </label>
                <label className={styles.field}>
                  <span className={styles.label}>artifact_url</span>
                  <input
                    className={styles.input}
                    value={artifactUrl}
                    onChange={(event) => setArtifactUrl(event.target.value)}
                    disabled={!isOperator || busy !== null}
                    placeholder="https://example.invalid/note/123"
                  />
                </label>
              </div>
              <label className={styles.field}>
                <span className={styles.label}>回执 receipt</span>
                <input
                  className={styles.input}
                  value={receipt}
                  onChange={(event) => setReceipt(event.target.value)}
                  disabled={!isOperator || busy !== null}
                  placeholder="平台回执或人工核对记录"
                />
              </label>
              <label className={styles.inline}>
                <input
                  type="checkbox"
                  checked={manualVerified}
                  onChange={(event) => setManualVerified(event.target.checked)}
                  disabled={!isOperator || busy !== null}
                />
                已人工核对（unknown → confirmed 必须勾选）
              </label>
              <div className={styles.actions}>
                <button
                  type="button"
                  className={styles.buttonPrimary}
                  onClick={confirm}
                  disabled={!isOperator || busy !== null}
                >
                  {busy === "confirm" ? "提交中…" : "提交回填"}
                </button>
              </div>
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}
