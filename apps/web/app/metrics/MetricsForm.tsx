"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { callAdmin } from "@/lib/admin-client";

import styles from "../review/review.module.css";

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
  const [visitors, setVisitors] = useState("0");
  const [orders, setOrders] = useState("0");
  const [source, setSource] = useState<(typeof SOURCES)[number]>("channel");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);

  async function submit() {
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
      setError(`${result.message}（${result.code}）`);
      return;
    }
    setInfo(
      `已导入指标：${result.data.work_id} · ${result.data.window} · 访客 ${result.data.visitors} · 订单 ${result.data.orders} · 来源 ${result.data.source}`,
    );
    router.push(`/metrics?work_id=${encodeURIComponent(trimmedWorkId)}`);
    router.refresh();
  }

  return (
    <div className={styles.card}>
      <h3 className={styles.sectionTitle}>导入指标（运营 operator）</h3>
      <p className={styles.hint}>
        同一 work_id、窗口与来源重复导入只保留一行并更新数值；来源为 test 的数据不计入真实转化汇总。
      </p>

      {error ? (
        <div className={styles.noticeErr} style={{ marginBottom: 10 }}>
          {error}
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
            <span className={styles.label}>work_id（作品 / 商品标识）</span>
            <input
              className={styles.input}
              value={workId}
              onChange={(event) => setWorkId(event.target.value)}
              disabled={busy}
              placeholder="例如 work-1"
            />
          </label>
          <label className={styles.field}>
            <span className={styles.label}>观察窗口</span>
            <select
              className={styles.select}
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

        <div className={styles.row}>
          <label className={styles.field}>
            <span className={styles.label}>访客数 visitors</span>
            <input
              className={styles.input}
              type="number"
              min={0}
              step={1}
              value={visitors}
              onChange={(event) => setVisitors(event.target.value)}
              disabled={busy}
            />
          </label>
          <label className={styles.field}>
            <span className={styles.label}>订单数 orders</span>
            <input
              className={styles.input}
              type="number"
              min={0}
              step={1}
              value={orders}
              onChange={(event) => setOrders(event.target.value)}
              disabled={busy}
            />
          </label>
          <label className={styles.field}>
            <span className={styles.label}>来源 source</span>
            <select
              className={styles.select}
              value={source}
              onChange={(event) => setSource(event.target.value as (typeof SOURCES)[number])}
              disabled={busy}
            >
              <option value="channel">channel（渠道回填）</option>
              <option value="manual">manual（人工录入）</option>
              <option value="test">test（测试数据，不计入真实转化）</option>
            </select>
          </label>
        </div>

        <div className={styles.actions}>
          <button
            type="button"
            className={styles.buttonPrimary}
            onClick={submit}
            disabled={busy}
          >
            {busy ? "导入中…" : "导入指标并查看汇总"}
          </button>
        </div>
      </div>
    </div>
  );
}
