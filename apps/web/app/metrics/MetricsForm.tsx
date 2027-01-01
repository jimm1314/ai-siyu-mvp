"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { Badge } from "@/components/Badge";
import { callAdmin } from "@/lib/admin-client";

type Props = { initialWorkId: string };

type MetricResponse = {
  work_id: string;
  window: string;
  visitors: number;
  orders: number;
  source: string;
  upserted?: boolean;
};

const WINDOWS = ["24h", "72h", "7d"] as const;
const SOURCES = ["channel", "manual", "test"] as const;

export default function MetricsForm({ initialWorkId }: Props) {
  const router = useRouter();
  const [workId, setWorkId] = useState(initialWorkId);
  const [windowKey, setWindowKey] = useState<(typeof WINDOWS)[number]>("24h");
  const [visitors, setVisitors] = useState("120");
  const [orders, setOrders] = useState("6");
  const [source, setSource] = useState<(typeof SOURCES)[number]>("channel");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    const trimmedWorkId = workId.trim();
    if (!trimmedWorkId) {
      setError("work_id 不能为空");
      return;
    }
    const visitorsNumber = Number(visitors);
    const ordersNumber = Number(orders);
    if (!Number.isInteger(visitorsNumber) || visitorsNumber < 0) {
      setError("访客数必须是非负整数");
      return;
    }
    if (!Number.isInteger(ordersNumber) || ordersNumber < 0) {
      setError("订单数必须是非负整数");
      return;
    }

    setBusy(true);
    setError(null);
    setInfo(null);
    const result = await callAdmin<MetricResponse>("api/v1/metrics", "operator", {
      method: "POST",
      body: {
        work_id: trimmedWorkId,
        window: windowKey,
        visitors: visitorsNumber,
        orders: ordersNumber,
        source,
      },
    });
    setBusy(false);
    if (!result.ok) {
      setError(`${result.message}（${result.code}，HTTP ${result.status}）`);
      return;
    }
    setInfo(
      `${result.data.upserted ? "已覆盖更新指标" : "已导入新指标"}：${result.data.work_id} · ${result.data.window} · 访客 ${result.data.visitors} · 订单 ${result.data.orders} · 来源 ${result.data.source}`,
    );
    router.push(`/metrics?work_id=${encodeURIComponent(trimmedWorkId)}`);
    router.refresh();
  }

  return (
    <section className="card" aria-labelledby="import-metrics-title">
      <div className="section-head">
        <div>
          <h2 id="import-metrics-title" className="section-title">
            导入窗口指标（运营 operator）
          </h2>
          <p className="section-sub">
            同一 work_id + 窗口 + 来源重复提交自动 upsert 仅保留一行；测试来源不污染真实转化汇总
          </p>
        </div>
        {source === "test" ? (
          <Badge tone="accent">source=test · 自动隔离不计真实转化</Badge>
        ) : (
          <Badge tone="ok">计入真实转化汇总</Badge>
        )}
      </div>

      {error ? (
        <div className="notice notice-err" style={{ marginBottom: 12 }} role="alert">
          {error}
        </div>
      ) : null}
      {info ? (
        <div className="notice notice-ok" style={{ marginBottom: 12 }} role="status">
          {info}
        </div>
      ) : null}

      <form className="form-stack" onSubmit={submit}>
        <div className="form-grid-2">
          <label className="field">
            <span className="field-label">work_id（作品 / 发布标识）</span>
            <input
              className="input"
              value={workId}
              onChange={(event) => setWorkId(event.target.value)}
              disabled={busy}
              placeholder="例如：work-xhs-001"
            />
          </label>
          <label className="field">
            <span className="field-label">观察窗口 window</span>
            <select
              className="select"
              value={windowKey}
              onChange={(event) => setWindowKey(event.target.value as (typeof WINDOWS)[number])}
              disabled={busy}
            >
              {WINDOWS.map((option) => (
                <option key={option} value={option}>
                  {option}
                </option>
              ))}
            </select>
          </label>
        </div>

        <div className="form-grid">
          <label className="field">
            <span className="field-label">访客数 visitors</span>
            <input
              className="input tabular"
              type="number"
              min={0}
              step={1}
              value={visitors}
              onChange={(event) => setVisitors(event.target.value)}
              disabled={busy}
            />
          </label>
          <label className="field">
            <span className="field-label">订单数 orders</span>
            <input
              className="input tabular"
              type="number"
              min={0}
              step={1}
              value={orders}
              onChange={(event) => setOrders(event.target.value)}
              disabled={busy}
            />
          </label>
          <label className="field">
            <span className="field-label">数据来源 source</span>
            <select
              className="select"
              value={source}
              onChange={(event) => setSource(event.target.value as (typeof SOURCES)[number])}
              disabled={busy}
            >
              <option value="channel">channel（渠道回填 · 真实）</option>
              <option value="manual">manual（人工录入 · 真实）</option>
              <option value="test">test（测试演练 · 隔离不计入）</option>
            </select>
          </label>
        </div>

        <div className="actions-row">
          <button type="submit" className="btn btn-primary" disabled={busy}>
            {busy ? "导入中…" : "导入指标并查看汇总"}
          </button>
        </div>
      </form>
    </section>
  );
}
