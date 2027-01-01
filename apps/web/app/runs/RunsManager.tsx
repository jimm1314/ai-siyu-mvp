"use client";

import Link from "next/link";
import { Fragment, useState } from "react";

import { Badge } from "@/components/Badge";
import type { CatalogEntry, ProductWithVersions, RunDetail, RunSummary } from "@/lib/admin";
import { callAdmin } from "@/lib/admin-client";
import {
  CHANNEL_LABELS,
  RUN_STATUS_META,
  formatPrice,
  formatTime,
  shortId,
} from "@/lib/format";

type Props = {
  initialRuns: RunSummary[];
  initialError: string | null;
  products: ProductWithVersions[];
  catalog: Record<string, CatalogEntry>;
  defaultVersionId: string;
  initialStatusFilter: string;
};

const STATUS_FILTERS = [
  { key: "all", label: "全部" },
  { key: "queued", label: "排队中" },
  { key: "running", label: "运行中" },
  { key: "succeeded", label: "已完成" },
  { key: "failed", label: "失败" },
  { key: "blocked", label: "已拦截" },
] as const;

const AUDIENCE_PRESETS = [
  "考研英语二在职冲刺考生",
  "法考客观题一战备考学生",
  "公考行测提速刷题人群",
];

const CHANNELS = [
  { value: "xiaohongshu", label: "小红书 (xiaohongshu)" },
  { value: "wechat_mp", label: "微信公众号 (wechat_mp)" },
  { value: "zhihu", label: "知乎 (zhihu)" },
] as const;

const STEP_LABELS: Record<string, string> = {
  research: "research · 资料研究与提炼",
  content: "content · 图文草稿撰写",
  review: "review · 规则与合规自查",
};

export default function RunsManager({
  initialRuns,
  initialError,
  products,
  catalog,
  defaultVersionId,
  initialStatusFilter,
}: Props) {
  const versionOptions = products.flatMap((product) =>
    product.versions.map((version) => ({
      productTitle: product.title,
      version,
    })),
  );

  const resolvedDefaultVersion =
    defaultVersionId && versionOptions.some((o) => o.version.product_version_id === defaultVersionId)
      ? defaultVersionId
      : (versionOptions.find((o) => o.version.status === "locked")?.version.product_version_id ??
        versionOptions[0]?.version.product_version_id ??
        "");

  const [runs, setRuns] = useState<RunSummary[]>(initialRuns);
  const [loadError, setLoadError] = useState<string | null>(initialError);
  const [statusFilter, setStatusFilter] = useState<string>(initialStatusFilter || "all");
  const [refreshing, setRefreshing] = useState(false);

  // 发起任务表单
  const [productVersionId, setProductVersionId] = useState(resolvedDefaultVersion);
  const [audience, setAudience] = useState(AUDIENCE_PRESETS[0]);
  const [channel, setChannel] = useState<string>("xiaohongshu");
  const [submitting, setSubmitting] = useState(false);
  const [submitErr, setSubmitErr] = useState<string | null>(null);
  const [submitNotice, setSubmitNotice] = useState<string | null>(null);

  // 步骤详情展开
  const [expandedRunId, setExpandedRunId] = useState<string | null>(null);
  const [runDetails, setRunDetails] = useState<Record<string, RunDetail>>({});
  const [detailLoadingId, setDetailLoadingId] = useState<string | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);

  async function refreshRuns(nextStatus?: string) {
    const active = nextStatus ?? statusFilter;
    setRefreshing(true);
    setLoadError(null);
    const qs = active === "all" ? "?limit=50" : `?status=${encodeURIComponent(active)}&limit=50`;
    const res = await callAdmin<{ items: RunSummary[] }>(`api/v1/runs${qs}`, "operator");
    setRefreshing(false);
    if (!res.ok) {
      setLoadError(`${res.message}（${res.code}，HTTP ${res.status}）`);
      return;
    }
    setRuns(res.data.items);
    if (expandedRunId) {
      await fetchRunDetail(expandedRunId, true);
    }
  }

  async function handleFilterChange(nextStatus: string) {
    setStatusFilter(nextStatus);
    await refreshRuns(nextStatus);
  }

  async function fetchRunDetail(runId: string, force = false) {
    if (!force && runDetails[runId]) {
      return;
    }
    setDetailLoadingId(runId);
    setDetailError(null);
    const res = await callAdmin<RunDetail>(`api/v1/runs/${runId}`, "operator");
    setDetailLoadingId(null);
    if (!res.ok) {
      setDetailError(`${res.message}（${res.code}）`);
      return;
    }
    setRunDetails((prev) => ({ ...prev, [runId]: res.data }));
  }

  async function toggleSteps(runId: string) {
    if (expandedRunId === runId) {
      setExpandedRunId(null);
      return;
    }
    setExpandedRunId(runId);
    await fetchRunDetail(runId, true);
  }

  async function handleCreateRun(event: React.FormEvent) {
    event.preventDefault();
    if (!productVersionId) {
      setSubmitErr("请先选择一个商品版本（如列表为空，请先前往「商品与版本」建版）");
      return;
    }
    const trimmedAudience = audience.trim();
    if (!trimmedAudience) {
      setSubmitErr("目标受众不能为空");
      return;
    }
    setSubmitting(true);
    setSubmitErr(null);
    setSubmitNotice(null);

    const res = await callAdmin<RunSummary>("api/v1/runs", "operator", {
      method: "POST",
      body: {
        product_version_id: productVersionId,
        audience: trimmedAudience,
        channel,
        mode: "dry_run",
      },
    });
    setSubmitting(false);

    if (!res.ok) {
      setSubmitErr(`${res.message}（${res.code}，HTTP ${res.status}）`);
      return;
    }

    setSubmitNotice(
      res.data.deduplicated
        ? `命中输入摘要去重，已复用任务 ${shortId(res.data.run_id)}（当前状态：${
            RUN_STATUS_META[res.data.status]?.label ?? res.data.status
          }，不重复计费）。`
        : `已入队生成任务 ${shortId(res.data.run_id)}（HTTP ${res.status}）：worker 将按 research → content → review 顺序执行，可点击「刷新状态」追踪进度。`,
    );
    setStatusFilter("all");
    await refreshRuns("all");
    setExpandedRunId(res.data.run_id);
    await fetchRunDetail(res.data.run_id, true);
  }

  return (
    <>
      {/* 发起生成任务表单 */}
      <section className="card" aria-labelledby="create-run-title">
        <div className="section-head">
          <div>
            <h2 id="create-run-title" className="section-title">
              发起生成任务
            </h2>
            <p className="section-sub">
              相同「商品版本 + 受众 + 渠道 + 提示词版本」自动去重复用，避免重复扣费；单次预算上限 ¥2.00
            </p>
          </div>
          <Badge tone="info">模式：dry_run（本地模拟）</Badge>
        </div>

        {submitErr ? (
          <div className="notice notice-err" style={{ marginBottom: 12 }} role="alert">
            {submitErr}
          </div>
        ) : null}
        {submitNotice ? (
          <div className="notice notice-ok" style={{ marginBottom: 12 }} role="status">
            {submitNotice}
          </div>
        ) : null}

        {versionOptions.length === 0 ? (
          <div className="notice notice-warn">
            当前没有可用的商品版本。请先前往 <Link href="/products">商品与版本</Link> 创建商品并新建版本。
          </div>
        ) : (
          <form className="form-stack" onSubmit={handleCreateRun}>
            <div className="form-grid">
              <label className="field">
                <span className="field-label">商品版本 product_version_id</span>
                <select
                  className="select"
                  value={productVersionId}
                  onChange={(event) => setProductVersionId(event.target.value)}
                  disabled={submitting}
                >
                  {versionOptions.map(({ productTitle, version }) => (
                    <option key={version.product_version_id} value={version.product_version_id}>
                      {productTitle} · 第 {version.revision} 版（{version.status} ·{" "}
                      {formatPrice(version.price_fen, version.currency)}）
                    </option>
                  ))}
                </select>
              </label>

              <label className="field">
                <span className="field-label">分发渠道 channel</span>
                <select
                  className="select"
                  value={channel}
                  onChange={(event) => setChannel(event.target.value)}
                  disabled={submitting}
                >
                  {CHANNELS.map((c) => (
                    <option key={c.value} value={c.value}>
                      {c.label}
                    </option>
                  ))}
                </select>
              </label>

              <label className="field">
                <span className="field-label">目标受众 audience</span>
                <input
                  className="input"
                  value={audience}
                  onChange={(event) => setAudience(event.target.value)}
                  placeholder="例如：考研英语二在职冲刺考生"
                  maxLength={120}
                  disabled={submitting}
                />
              </label>
            </div>

            <div className="actions-row">
              <span className="small">快速受众模板：</span>
              {AUDIENCE_PRESETS.map((preset) => (
                <button
                  key={preset}
                  type="button"
                  className="pill"
                  onClick={() => setAudience(preset)}
                  disabled={submitting}
                >
                  {preset}
                </button>
              ))}
            </div>

            <div className="actions-row">
              <button type="submit" className="btn btn-primary" disabled={submitting}>
                {submitting ? "提交中…" : "发起 dry_run 生成任务"}
              </button>
            </div>
          </form>
        )}
      </section>

      {/* 任务队列与步骤监控 */}
      <section className="form-stack" aria-labelledby="runs-queue-title">
        <div className="filter-bar">
          <div>
            <h2 id="runs-queue-title" className="section-title">
              任务记录（<span className="tabular">{runs.length}</span>）
            </h2>
          </div>

          <div className="actions-row">
            <div className="filter-pills" role="group" aria-label="按任务状态筛选">
              {STATUS_FILTERS.map((f) => (
                <button
                  key={f.key}
                  type="button"
                  className={statusFilter === f.key ? "pill pill-active" : "pill"}
                  onClick={() => handleFilterChange(f.key)}
                  disabled={refreshing}
                >
                  {f.label}
                </button>
              ))}
            </div>
            <button
              type="button"
              className="btn btn-sm btn-ghost"
              onClick={() => refreshRuns()}
              disabled={refreshing}
            >
              {refreshing ? "刷新中…" : "刷新状态"}
            </button>
          </div>
        </div>

        {loadError ? (
          <div className="notice notice-err" role="alert">
            无法读取任务列表：{loadError}
          </div>
        ) : runs.length === 0 ? (
          <div className="empty-box">
            <p className="empty-box-title">当前条件下暂无生成任务</p>
            <span>可在上方选择商品版本发起 dry_run 任务，或切换状态筛选。</span>
          </div>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>任务与商品版本</th>
                  <th>受众 / 渠道</th>
                  <th>状态与阶段</th>
                  <th>费用 / 预算</th>
                  <th>创建时间</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((run) => {
                  const statusMeta = RUN_STATUS_META[run.status] ?? {
                    label: run.status,
                    tone: "muted" as const,
                  };
                  const entry = catalog[run.product_version_id];
                  const ratio =
                    run.budget_fen > 0 ? Math.min(100, Math.round((run.cost_fen / run.budget_fen) * 100)) : 0;
                  const fillClass =
                    ratio >= 100
                      ? "budget-fill budget-fill-err"
                      : ratio >= 75
                        ? "budget-fill budget-fill-warn"
                        : "budget-fill";
                  const isExpanded = expandedRunId === run.run_id;
                  const detail = runDetails[run.run_id];

                  return (
                    <Fragment key={run.run_id}>
                      <tr>
                        <td>
                          <div className="cell-title">
                            {entry
                              ? `${entry.productTitle} · 第 ${entry.versionRevision} 版`
                              : `版本 ${shortId(run.product_version_id)}`}
                          </div>
                          <div className="cell-meta">
                            任务 <span className="mono">{shortId(run.run_id)}</span> · mode{" "}
                            <span className="mono">{run.mode}</span>
                          </div>
                        </td>
                        <td>
                          <div className="cell-title" style={{ fontWeight: 500 }}>
                            {run.audience}
                          </div>
                          <div className="cell-meta">
                            {CHANNEL_LABELS[run.channel] ?? run.channel}
                          </div>
                        </td>
                        <td>
                          <Badge tone={statusMeta.tone}>{statusMeta.label}</Badge>
                          <div className="cell-meta">
                            当前步骤：{run.current_step ?? "—"}
                          </div>
                          {run.error ? (
                            <div className="cell-meta" style={{ color: "var(--err)" }}>
                              {run.error.code}：{run.error.message}
                            </div>
                          ) : null}
                        </td>
                        <td>
                          <div className="tabular" style={{ fontWeight: 600 }}>
                            {formatPrice(run.cost_fen)} / {formatPrice(run.budget_fen)}
                          </div>
                          <div className="budget-meter" aria-hidden="true">
                            <div className={fillClass} style={{ width: `${ratio}%` }} />
                          </div>
                          <div className="cell-meta tabular">已用 {ratio}%</div>
                        </td>
                        <td className="small tabular">{formatTime(run.created_at)}</td>
                        <td>
                          <div className="actions-row" style={{ gap: 6 }}>
                            <button
                              type="button"
                              className={isExpanded ? "btn btn-sm btn-primary" : "btn btn-sm btn-ghost"}
                              onClick={() => toggleSteps(run.run_id)}
                              aria-expanded={isExpanded}
                            >
                              {isExpanded ? "收起步骤" : "步骤拆解"}
                            </button>
                            {run.draft_id ? (
                              <Link
                                href={`/review/${run.draft_id}`}
                                className="btn btn-sm btn-accent"
                              >
                                前往审核 →
                              </Link>
                            ) : null}
                          </div>
                        </td>
                      </tr>

                      {isExpanded ? (
                        <tr className="drawer-row">
                          <td colSpan={6}>
                            <div className="page-preview-box">
                              <div className="section-head" style={{ marginBottom: 0 }}>
                                <div>
                                  <strong>步骤执行拆解 · 任务 {shortId(run.run_id)}</strong>
                                  <div className="small">
                                    trace_id <span className="mono">{run.trace_id}</span>
                                    {detail ? (
                                      <>
                                        {" "}
                                        · 队列调度次数 <strong className="tabular">{detail.attempt_count}</strong>
                                      </>
                                    ) : null}
                                  </div>
                                </div>
                                <button
                                  type="button"
                                  className="btn btn-sm btn-ghost"
                                  onClick={() => fetchRunDetail(run.run_id, true)}
                                  disabled={detailLoadingId === run.run_id}
                                >
                                  {detailLoadingId === run.run_id ? "加载中…" : "重新拉取步骤"}
                                </button>
                              </div>

                              {detailLoadingId === run.run_id && !detail ? (
                                <p className="hint">正在读取步骤日志…</p>
                              ) : detailError ? (
                                <div className="notice notice-err">{detailError}</div>
                              ) : detail ? (
                                <>
                                  {detail.error ? (
                                    <div className="notice notice-err">
                                      <strong>任务异常（{detail.error.code}）：</strong>
                                      <span>
                                        {detail.error.message}（
                                        {detail.error.recoverable ? "可重试" : "不可自动重试"}）
                                      </span>
                                    </div>
                                  ) : null}

                                  {detail.steps.length === 0 ? (
                                    <p className="hint">
                                      任务尚未记录执行步骤（请确认 worker 进程已启动并拉取队列）。
                                    </p>
                                  ) : (
                                    <div className="table-wrap">
                                      <table className="data-table">
                                        <thead>
                                          <tr>
                                            <th>步骤</th>
                                            <th>尝试</th>
                                            <th>状态</th>
                                            <th>模型 / 提示词版本</th>
                                            <th>单步费用</th>
                                            <th>错误码 / 输出哈希</th>
                                          </tr>
                                        </thead>
                                        <tbody>
                                          {detail.steps.map((step, idx) => {
                                            const stepMeta = RUN_STATUS_META[step.status] ?? {
                                              label: step.status,
                                              tone: "muted" as const,
                                            };
                                            return (
                                              <tr key={`${step.name}-${step.attempt}-${idx}`}>
                                                <td style={{ fontWeight: 600 }}>
                                                  {STEP_LABELS[step.name] ?? step.name}
                                                </td>
                                                <td className="tabular">#{step.attempt}</td>
                                                <td>
                                                  <Badge tone={stepMeta.tone}>{stepMeta.label}</Badge>
                                                </td>
                                                <td>
                                                  <span className="mono">{step.model ?? "—"}</span>{" "}
                                                  <span className="small">
                                                    {step.prompt_version ?? ""}
                                                  </span>
                                                </td>
                                                <td className="tabular">
                                                  {formatPrice(step.cost_fen)}
                                                </td>
                                                <td>
                                                  {step.error_code ? (
                                                    <Badge tone="err">{step.error_code}</Badge>
                                                  ) : step.output_hash ? (
                                                    <span className="mono">
                                                      {shortId(step.output_hash, 12)}
                                                    </span>
                                                  ) : (
                                                    "—"
                                                  )}
                                                </td>
                                              </tr>
                                            );
                                          })}
                                        </tbody>
                                      </table>
                                    </div>
                                  )}
                                </>
                              ) : null}
                            </div>
                          </td>
                        </tr>
                      ) : null}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
