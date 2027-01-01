"use client";

import { useRef, useState, type CSSProperties } from "react";

import type { ShelfProduct, VersionInfo } from "@/lib/storefront";

type ApiErrorBody = {
  error?: { code?: string; message?: string; trace_id?: string };
  trace_id?: string;
};

type DeliveryRow = {
  delivery_id: string;
  status: string;
  attempt: number;
  sha256: string | null;
  error: string | null;
};

type EntitlementRow = {
  entitlement_id: string;
  type: string;
  status: string;
  revoked_at: string | null;
};

type OrderDetail = {
  order_id: string;
  status: string;
  delivery_status: string;
  amount_fen: number;
  currency: string;
  product_version_id: string;
  buyer_id: string;
  entitlements: EntitlementRow[];
  deliveries: DeliveryRow[];
};

type OrderView = {
  order_id: string;
  status: string;
  delivery_status: string | null;
  amount_fen: number;
  currency: string;
  product_version_id: string;
  entitlement_id: string | null;
  entitlement_status: string | null;
  deliveries: DeliveryRow[];
};

type LogEntry = { id: number; time: string; text: string; tone: "ok" | "warn" | "err" };

type StepState = "done" | "current" | "todo";

const ORDER_STATUS: Record<string, { label: string; tone: string }> = {
  pending: { label: "待支付", tone: "warn" },
  paid: { label: "已支付", tone: "ok" },
  refunded: { label: "已退款", tone: "muted" },
  reconciliation_required: { label: "待对账", tone: "err" },
};

const DELIVERY_STATUS: Record<string, string> = {
  pending: "待交付",
  delivered: "已交付",
  failed: "交付失败",
};

const ENTITLEMENT_STATUS: Record<string, string> = {
  active: "有效",
  revoked: "已撤销",
};

// 没有封面字段，用标题字 + 暖色渐变生成占位；按列表顺序轮换配色，相邻卡片不重色。
const COVER_THEMES = [
  { a: "#f4e4c1", b: "#e2bf7d", ink: "#6b4b12" },
  { a: "#e2ecdc", b: "#b7d0ad", ink: "#2f5230" },
  { a: "#e8e2f4", b: "#c4b6e0", ink: "#43356b" },
  { a: "#f6e1d9", b: "#e3b4a3", ink: "#6e3325" },
  { a: "#dde9f0", b: "#a9c6d6", ink: "#274a5c" },
];

function coverGlyph(title: string): string {
  const trimmed = title.trim();
  const bracket = trimmed.match(/[（(]([^）)]+)[）)]/);
  const source = bracket && bracket[1].trim() ? bracket[1].trim() : trimmed;
  return source.slice(0, 2);
}

function buildSteps(order: OrderView | null): { key: string; label: string; state: StepState }[] {
  const base = [
    { key: "pick", label: "选商品" },
    { key: "order", label: "下单" },
    { key: "pay", label: "模拟支付" },
    { key: "deliver", label: "交付与下载" },
    { key: "done", label: order?.status === "refunded" ? "已退款" : "完成" },
  ];
  if (!order) {
    return base.map((step, index) => ({ ...step, state: index === 0 ? "current" : "todo" }));
  }
  const delivered =
    order.deliveries.some((delivery) => delivery.status === "delivered") ||
    order.delivery_status === "delivered";
  const states: StepState[] = ["done", "done", "todo", "todo", "todo"];
  if (order.status === "pending") {
    states[2] = "current";
  } else if (order.status === "reconciliation_required") {
    states[2] = "current";
  } else if (order.status === "refunded") {
    states[2] = "done";
    states[3] = delivered ? "done" : "todo";
    states[4] = "current";
  } else if (order.status === "paid") {
    states[2] = "done";
    if (delivered) {
      states[3] = "done";
      states[4] = "done";
    } else {
      states[3] = "current";
    }
  } else {
    states[2] = "current";
  }
  return base.map((step, index) => ({ ...step, state: states[index] }));
}

function formatPrice(fen: number, currency: string): string {
  const symbol = currency === "CNY" ? "¥" : `${currency} `;
  return `${symbol}${(fen / 100).toFixed(2)}`;
}

function randomKey(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
    return crypto.randomUUID();
  }
  return `k-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function clock(): string {
  return new Date().toLocaleTimeString("zh-CN", { hour12: false });
}

export default function BuyerStore({ products }: { products: ShelfProduct[] }) {
  const [buyerId, setBuyerId] = useState("buyer-demo-001");
  const [order, setOrder] = useState<OrderView | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const logSeq = useRef(0);

  function pushLog(text: string, tone: LogEntry["tone"]) {
    logSeq.current += 1;
    const entry: LogEntry = { id: logSeq.current, time: clock(), text, tone };
    setLogs((prev) => [entry, ...prev].slice(0, 12));
  }

  async function callApi<T>(
    path: string,
    init?: { method?: "GET" | "POST"; body?: unknown },
  ): Promise<{ ok: true; data: T } | { ok: false; error: string; traceId: string | null }> {
    const headers: Record<string, string> = {};
    if (init?.body !== undefined) {
      headers["Content-Type"] = "application/json";
    }
    if (init?.method === "POST") {
      headers["Idempotency-Key"] = randomKey();
    }
    try {
      const response = await fetch(`/gateway${path}`, {
        method: init?.method ?? "GET",
        headers,
        body: init?.body === undefined ? undefined : JSON.stringify(init.body),
        cache: "no-store",
      });
      const text = await response.text();
      let parsed: unknown = null;
      try {
        parsed = text ? JSON.parse(text) : null;
      } catch {
        parsed = null;
      }
      if (!response.ok) {
        const body = parsed as ApiErrorBody | null;
        const error = body?.error;
        const traceId = error?.trace_id ?? body?.trace_id ?? null;
        const message = error
          ? `${error.code ?? "error"}：${error.message ?? "请求失败"}`
          : `请求失败（HTTP ${response.status}）`;
        return { ok: false, error: message, traceId };
      }
      return { ok: true, data: parsed as T };
    } catch (exc) {
      return {
        ok: false,
        error: `网络错误：${exc instanceof Error ? exc.message : String(exc)}`,
        traceId: null,
      };
    }
  }

  async function refreshOrder(orderId?: string) {
    const id = orderId ?? order?.order_id;
    if (!id) {
      return;
    }
    const res = await callApi<OrderDetail>(`/api/v1/orders/${id}`);
    if (!res.ok) {
      pushLog(`刷新订单失败：${res.error}`, "err");
      return;
    }
    const detail = res.data;
    const entitlement = detail.entitlements[detail.entitlements.length - 1] ?? null;
    setOrder((prev) => ({
      order_id: detail.order_id,
      status: detail.status,
      delivery_status: detail.delivery_status,
      amount_fen: detail.amount_fen,
      currency: detail.currency,
      product_version_id: detail.product_version_id,
      entitlement_id: entitlement?.entitlement_id ?? prev?.entitlement_id ?? null,
      entitlement_status: entitlement?.status ?? prev?.entitlement_status ?? null,
      deliveries: detail.deliveries,
    }));
  }

  async function handleBuy(version: VersionInfo) {
    const id = buyerId.trim();
    if (!id) {
      pushLog("请先填写买家 ID", "err");
      return;
    }
    setBusy(`buy-${version.product_version_id}`);
    const res = await callApi<{
      order_id: string;
      status: string;
      amount_fen: number;
      currency: string;
      product_version_id: string;
      deduplicated: boolean;
    }>("/api/v1/test/orders", {
      method: "POST",
      body: {
        product_version_id: version.product_version_id,
        buyer_id: id,
        channel: "xiaohongshu",
        merchant_id: "mock-shop",
      },
    });
    setBusy(null);
    if (!res.ok) {
      pushLog(`下单失败：${res.error}${res.traceId ? `（trace ${res.traceId}）` : ""}`, "err");
      return;
    }
    const data = res.data;
    setOrder({
      order_id: data.order_id,
      status: data.status,
      delivery_status: null,
      amount_fen: data.amount_fen,
      currency: data.currency,
      product_version_id: data.product_version_id,
      entitlement_id: null,
      entitlement_status: null,
      deliveries: [],
    });
    pushLog(
      `已创建订单 ${data.order_id.slice(0, 8)}…：${formatPrice(data.amount_fen, data.currency)}，等待模拟支付`,
      "ok",
    );
  }

  async function handlePay() {
    if (!order) {
      return;
    }
    setBusy("pay");
    const res = await callApi<{
      status: string;
      delivery_status: string;
      result: string;
      entitlement_id?: string;
      entitlement_status?: string;
    }>("/api/v1/test/payments", {
      method: "POST",
      body: {
        event_id: `evt-${randomKey()}`,
        order_id: order.order_id,
        amount_fen: order.amount_fen,
        currency: order.currency,
        type: "paid",
      },
    });
    setBusy(null);
    if (!res.ok) {
      pushLog(`支付事件失败：${res.error}${res.traceId ? `（trace ${res.traceId}）` : ""}`, "err");
      return;
    }
    const data = res.data;
    setOrder((prev) =>
      prev
        ? {
            ...prev,
            status: data.status,
            delivery_status: data.delivery_status,
            entitlement_id: data.entitlement_id ?? prev.entitlement_id,
            entitlement_status: data.entitlement_status ?? prev.entitlement_status,
          }
        : prev,
    );
    if (data.result === "paid") {
      pushLog("支付成功：已发放下载权益并完成交付", "ok");
    } else if (data.result === "already_paid") {
      pushLog("重复支付通知：订单已支付，未重复发放权益（T07）", "warn");
    } else {
      pushLog(`支付事件结果：${data.result}`, "warn");
    }
    await refreshOrder(order.order_id);
  }

  async function handleRefund() {
    if (!order) {
      return;
    }
    setBusy("refund");
    const res = await callApi<{ status: string; result: string }>("/api/v1/test/payments", {
      method: "POST",
      body: {
        event_id: `evt-${randomKey()}`,
        order_id: order.order_id,
        amount_fen: order.amount_fen,
        currency: order.currency,
        type: "refunded",
      },
    });
    setBusy(null);
    if (!res.ok) {
      pushLog(`退款事件失败：${res.error}${res.traceId ? `（trace ${res.traceId}）` : ""}`, "err");
      return;
    }
    pushLog(
      res.data.status === "refunded" ? "退款完成：订单已退款，下载权益已撤销（T12）" : `退款事件结果：${res.data.result}`,
      "warn",
    );
    await refreshOrder(order.order_id);
  }

  async function handleRedeliver() {
    if (!order) {
      return;
    }
    setBusy("deliver");
    const res = await callApi<{
      delivery_status: string;
      delivery_result: string;
      already_delivered: boolean;
      error: string | null;
    }>(`/api/v1/orders/${order.order_id}/deliveries`, { method: "POST" });
    setBusy(null);
    if (!res.ok) {
      pushLog(`重新交付失败：${res.error}`, "err");
      return;
    }
    pushLog(
      res.data.already_delivered
        ? "文件此前已交付成功，本次未重复交付"
        : `交付结果：${res.data.delivery_result}${res.data.error ? `（${res.data.error}）` : ""}`,
      res.data.delivery_result === "succeeded" ? "ok" : "err",
    );
    await refreshOrder(order.order_id);
  }

  async function handleDownload() {
    if (!order?.entitlement_id) {
      return;
    }
    setBusy("download");
    try {
      const response = await fetch(
        `/gateway/api/v1/entitlements/${order.entitlement_id}/download?buyer_id=${encodeURIComponent(buyerId.trim())}`,
        { cache: "no-store" },
      );
      if (!response.ok) {
        const text = await response.text();
        let message = `HTTP ${response.status}`;
        try {
          const parsed = JSON.parse(text) as ApiErrorBody;
          if (parsed.error) {
            message = `${parsed.error.code}：${parsed.error.message}`;
          }
        } catch {
          // 保留 HTTP 状态码
        }
        pushLog(`下载被拒绝：${message}`, "err");
        return;
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `已购资料-${order.order_id.slice(0, 8)}.pdf`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      pushLog(`下载成功：${blob.size} 字节`, "ok");
    } catch (exc) {
      pushLog(`下载失败：${exc instanceof Error ? exc.message : String(exc)}`, "err");
    } finally {
      setBusy(null);
    }
  }

  const statusMeta = order ? ORDER_STATUS[order.status] : null;
  const lockedCount = products.reduce(
    (total, product) => total + product.versions.filter((v) => v.status === "locked").length,
    0,
  );
  const steps = buildSteps(order);

  return (
    <>
      <ol className="steps" aria-label="购买流程">
        {steps.map((step, index) => (
          <li
            key={step.key}
            className={`step step-${step.state}`}
            aria-current={step.state === "current" ? "step" : undefined}
          >
            <span className="step-index" aria-hidden="true">
              {step.state === "done" ? (
                <svg viewBox="0 0 16 16" width="12" height="12" focusable="false">
                  <path
                    d="M3.5 8.5l3 3 6-7"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </svg>
              ) : (
                index + 1
              )}
            </span>
            <span className="step-label">{step.label}</span>
          </li>
        ))}
      </ol>

      <div className="shop-grid">
        <div className="shelf-col">
          <section className="shelf" aria-labelledby="shelf-title">
            <div className="section-head">
              <div>
                <h2 id="shelf-title">在售商品</h2>
                <p className="section-sub">
                  共 {products.length} 个商品 · {lockedCount} 个已上架版本
                </p>
              </div>
              <span className="section-tag">模拟店铺</span>
            </div>

            {products.length === 0 ? (
              <p className="empty">还没有商品。运营创建商品并锁定版本后会出现在这里。</p>
            ) : null}

            {products.map((product, index) => {
              const onSale = product.versions.some((v) => v.status === "locked");
              const theme = COVER_THEMES[index % COVER_THEMES.length];
              const coverStyle = {
                "--cover-a": theme.a,
                "--cover-b": theme.b,
                "--cover-ink": theme.ink,
              } as CSSProperties;
              return (
                <article className="product" key={product.product_id}>
                  <div className="cover" aria-hidden="true" style={coverStyle}>
                    <span className="cover-tag">备考资料</span>
                    <span className="cover-glyph">{coverGlyph(product.title)}</span>
                    <span className="cover-foot">即买即下</span>
                  </div>
                  <div className="product-body">
                    <div className="product-head">
                      <h3>{product.title}</h3>
                      <span className={`chip ${onSale ? "chip-ok" : "chip-muted"}`}>
                        {onSale ? "在售" : "未上架"}
                      </span>
                    </div>
                    {product.versions.length === 0 ? (
                      <p className="small">还没有商品版本。</p>
                    ) : (
                      <ul className="versions">
                        {product.versions.map((version) => {
                          const locked = version.status === "locked";
                          return (
                            <li className="version-row" key={version.product_version_id}>
                              <div>
                                <div className="version-meta">
                                  第 {version.revision} 版 ·{" "}
                                  {locked ? (
                                    <span className="ok">已锁定 · 可售</span>
                                  ) : (
                                    <span className="muted">未上架（版本未锁定）</span>
                                  )}
                                </div>
                                <div className="price">
                                  {formatPrice(version.price_fen, version.currency)}
                                </div>
                              </div>
                              {locked ? (
                                <button
                                  type="button"
                                  className="btn btn-primary"
                                  disabled={busy !== null}
                                  onClick={() => handleBuy(version)}
                                >
                                  {busy === `buy-${version.product_version_id}` ? "下单中…" : "立即购买"}
                                </button>
                              ) : (
                                <span className="chip chip-warn">未上架</span>
                              )}
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </div>
                </article>
              );
            })}
          </section>

          <section className="guide" aria-labelledby="guide-title">
            <h2 id="guide-title">购买与交付说明</h2>
            <ul>
              <li>本地模拟环境：不产生真实收款，也不会对外发送消息。</li>
              <li>支付成功后发放下载权益；退款后权益立即撤销，再次下载会被拒绝。</li>
              <li>下载按「买家 ID」校验身份，请与下单时保持一致。</li>
              <li>重复的支付通知不会重复发放权益；金额不符的订单会转入待对账。</li>
            </ul>
          </section>
        </div>

        <aside className="panel" aria-labelledby="order-title">
          <div className="panel-head">
            <h2 id="order-title">买家身份与订单</h2>
            <span className="panel-hint">本地模拟</span>
          </div>

          <label className="field" htmlFor="buyer-id">
            <span>买家 ID（下载时按此校验）</span>
            <input
              id="buyer-id"
              value={buyerId}
              onChange={(event) => setBuyerId(event.target.value)}
              placeholder="buyer-demo-001"
              autoComplete="off"
              spellCheck={false}
            />
          </label>

          {order === null ? (
            <div className="empty-state">
              <svg
                className="empty-icon"
                viewBox="0 0 24 24"
                width="30"
                height="30"
                aria-hidden="true"
                focusable="false"
              >
                <path
                  d="M6 3.5h9l3.5 3.5v13.5H6z"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.5"
                  strokeLinejoin="round"
                />
                <path
                  d="M8.5 11h7M8.5 14.5h7"
                  stroke="currentColor"
                  strokeWidth="1.5"
                  strokeLinecap="round"
                />
              </svg>
              <p className="empty-title">还没有订单</p>
              <p className="empty-hint">
                在左侧选择已上架的版本，点击「立即购买」，这里会显示订单状态、交付记录与操作按钮。
              </p>
            </div>
          ) : (
            <div className="order">
              <div className="order-head">
                <span className="order-id">订单 {order.order_id.slice(0, 8)}…</span>
                <span className={`chip chip-${statusMeta?.tone ?? "muted"}`}>
                  {statusMeta?.label ?? order.status}
                </span>
              </div>

              <dl className="kv">
                <dt>金额</dt>
                <dd>{formatPrice(order.amount_fen, order.currency)}</dd>
                <dt>交付</dt>
                <dd>
                  {order.delivery_status
                    ? (DELIVERY_STATUS[order.delivery_status] ?? order.delivery_status)
                    : "—"}
                </dd>
                <dt>权益</dt>
                <dd>
                  {order.entitlement_status
                    ? (ENTITLEMENT_STATUS[order.entitlement_status] ?? order.entitlement_status)
                    : "—"}
                </dd>
              </dl>

              {order.deliveries.length > 0 ? (
                <ul className="deliveries">
                  {order.deliveries.map((delivery) => (
                    <li key={delivery.delivery_id}>
                      第 {delivery.attempt} 次交付：{DELIVERY_STATUS[delivery.status] ?? delivery.status}
                      {delivery.sha256 ? ` · sha256 ${delivery.sha256.slice(0, 12)}…` : ""}
                      {delivery.error ? ` · ${delivery.error}` : ""}
                    </li>
                  ))}
                </ul>
              ) : null}

              <div className="actions">
                {order.status === "pending" ? (
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={handlePay}
                    disabled={busy !== null}
                  >
                    {busy === "pay" ? "处理中…" : "模拟支付"}
                  </button>
                ) : null}

                {order.status === "paid" ? (
                  <>
                    <button
                      type="button"
                      className="btn btn-danger"
                      onClick={handleRefund}
                      disabled={busy !== null}
                    >
                      {busy === "refund" ? "处理中…" : "模拟退款"}
                    </button>
                    <button
                      type="button"
                      className="btn btn-ghost"
                      onClick={handlePay}
                      disabled={busy !== null}
                    >
                      重复支付通知
                    </button>
                    <button
                      type="button"
                      className="btn btn-ghost"
                      onClick={handleRedeliver}
                      disabled={busy !== null}
                    >
                      {busy === "deliver" ? "交付中…" : "重新交付"}
                    </button>
                  </>
                ) : null}

                {order.entitlement_id ? (
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={handleDownload}
                    disabled={busy !== null}
                  >
                    {busy === "download" ? "下载中…" : "下载文件"}
                  </button>
                ) : null}

                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => refreshOrder()}
                  disabled={busy !== null}
                >
                  刷新订单
                </button>
              </div>
            </div>
          )}

          {logs.length > 0 ? (
            <div className="log" aria-live="polite">
              <h3>操作记录</h3>
              <ul>
                {logs.map((entry) => (
                  <li key={entry.id} className={`log-${entry.tone}`}>
                    <span className="log-time">{entry.time}</span>
                    {entry.text}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </aside>
      </div>
    </>
  );
}
