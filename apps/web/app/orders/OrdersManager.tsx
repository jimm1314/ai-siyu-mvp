"use client";

import { Fragment, useState } from "react";

import { Badge } from "@/components/Badge";
import type { CatalogEntry, OrderDetail, OrderSummary } from "@/lib/admin";
import { callAdmin } from "@/lib/admin-client";
import {
  CHANNEL_LABELS,
  DELIVERY_STATUS_META,
  ENTITLEMENT_STATUS_META,
  ORDER_STATUS_META,
  formatPrice,
  formatTime,
  shortId,
} from "@/lib/format";

type OrderRole = "support" | "finance" | "operator" | "admin";

type Props = {
  initialOrders: OrderSummary[];
  initialError: string | null;
  catalog: Record<string, CatalogEntry>;
};

const ORDER_ROLES: { role: OrderRole; label: string; hint: string }[] = [
  { role: "support", label: "客服 support", hint: "可查看脱敏订单并执行「补发交付」，无权退款" },
  { role: "finance", label: "财务 finance", hint: "可查看对账订单并执行「确认退款」，无权补发" },
  { role: "operator", label: "运营 operator", hint: "可查看订单并执行「补发交付」，无权退款" },
  { role: "admin", label: "管理员 admin", hint: "可查看全量脱敏订单（只读，不可直接补发或退款）" },
];

const STATUS_FILTERS = [
  { key: "all", label: "全部状态" },
  { key: "pending", label: "待支付" },
  { key: "paid", label: "已支付" },
  { key: "reconciliation_required", label: "待对账" },
  { key: "refunded", label: "已退款" },
] as const;

export default function OrdersManager({ initialOrders, initialError, catalog }: Props) {
  const [role, setRole] = useState<OrderRole>("support");
  const [orders, setOrders] = useState<OrderSummary[]>(initialOrders);
  const [loadError, setLoadError] = useState<string | null>(initialError);
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [loadingList, setLoadingList] = useState(false);

  const [expandedOrderId, setExpandedOrderId] = useState<string | null>(null);
  const [details, setDetails] = useState<Record<string, OrderDetail>>({});
  const [detailLoadingId, setDetailLoadingId] = useState<string | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);

  const [refundReasons, setRefundReasons] = useState<Record<string, string>>({});
  const [actionBusy, setActionBusy] = useState<string | null>(null);
  const [orderNotice, setOrderNotice] = useState<
    Record<string, { tone: "ok" | "err" | "warn"; text: string }>
  >({});

  const canDeliver = role === "support" || role === "operator";
  const canRefund = role === "finance";
  const activeRoleMeta = ORDER_ROLES.find((entry) => entry.role === role) ?? ORDER_ROLES[0];

  async function fetchOrders(next?: { role?: OrderRole; status?: string; q?: string }) {
    const activeRole = next?.role ?? role;
    const activeStatus = next?.status ?? statusFilter;
    const activeQ = next?.q ?? searchQuery;

    setLoadingList(true);
    setLoadError(null);
    const qs = new URLSearchParams();
    qs.set("limit", "50");
    if (activeStatus && activeStatus !== "all") {
      qs.set("status", activeStatus);
    }
    if (activeQ.trim()) {
      qs.set("q", activeQ.trim());
    }
    const res = await callAdmin<{ items: OrderSummary[] }>(
      `api/v1/orders?${qs.toString()}`,
      activeRole,
    );
    setLoadingList(false);
    if (!res.ok) {
      setLoadError(`${res.message}（${res.code}，HTTP ${res.status}）`);
      return;
    }
    setOrders(res.data.items);
  }

  async function fetchOrderDetail(orderId: string, activeRole?: OrderRole) {
    setDetailLoadingId(orderId);
    setDetailError(null);
    const res = await callAdmin<OrderDetail>(`api/v1/orders/${orderId}`, activeRole ?? role);
    setDetailLoadingId(null);
    if (!res.ok) {
      setDetailError(`${res.message}（${res.code}，HTTP ${res.status}）`);
      return;
    }
    setDetails((prev) => ({ ...prev, [orderId]: res.data }));
  }

  async function handleRoleChange(nextRole: OrderRole) {
    setRole(nextRole);
    await fetchOrders({ role: nextRole });
    if (expandedOrderId) {
      await fetchOrderDetail(expandedOrderId, nextRole);
    }
  }

  async function toggleDetail(orderId: string) {
    if (expandedOrderId === orderId) {
      setExpandedOrderId(null);
      return;
    }
    setExpandedOrderId(orderId);
    await fetchOrderDetail(orderId);
  }

  async function handleRedeliver(orderId: string) {
    if (!canDeliver) {
      return;
    }
    setActionBusy(`deliver-${orderId}`);
    const res = await callAdmin<{
      delivery_status: string;
      delivery_result: string;
      already_delivered: boolean;
      error: string | null;
      attempt: number;
    }>(`api/v1/orders/${orderId}/deliveries`, role, { method: "POST" });
    setActionBusy(null);
    if (!res.ok) {
      setOrderNotice((prev) => ({
        ...prev,
        [orderId]: {
          tone: "err",
          text: `补发交付失败：${res.message}（${res.code}，HTTP ${res.status}）`,
        },
      }));
      return;
    }
    setOrderNotice((prev) => ({
      ...prev,
      [orderId]: {
        tone: res.data.delivery_result === "succeeded" ? "ok" : "warn",
        text: res.data.already_delivered
          ? "该订单此前已交付成功，本次未重复计费或重复交付。"
          : res.data.delivery_result === "succeeded"
            ? `第 ${res.data.attempt} 次补发交付成功，买家可继续使用原权益下载。`
            : `补发交付失败（第 ${res.data.attempt} 次）：${res.data.error ?? res.data.delivery_result}`,
      },
    }));
    await Promise.all([fetchOrderDetail(orderId), fetchOrders()]);
  }

  async function handleRefund(orderId: string) {
    if (!canRefund) {
      return;
    }
    const reason = (refundReasons[orderId] ?? "").trim();
    if (!reason) {
      setOrderNotice((prev) => ({
        ...prev,
        [orderId]: { tone: "err", text: "财务确认退款必须填写退款原因" },
      }));
      return;
    }
    setActionBusy(`refund-${orderId}`);
    const res = await callAdmin<{
      order_id: string;
      status: string;
      already_refunded: boolean;
      revoked_entitlement_ids?: string[];
    }>(`api/v1/orders/${orderId}/refund`, role, {
      method: "POST",
      body: { reason },
    });
    setActionBusy(null);
    if (!res.ok) {
      setOrderNotice((prev) => ({
        ...prev,
        [orderId]: {
          tone: "err",
          text: `退款失败：${res.message}（${res.code}，HTTP ${res.status}）`,
        },
      }));
      return;
    }
    setOrderNotice((prev) => ({
      ...prev,
      [orderId]: {
        tone: "ok",
        text: res.data.already_refunded
          ? "订单此前已是已退款状态。"
          : `退款确认完成：订单已置为 refunded，已联动撤销 ${
              res.data.revoked_entitlement_ids?.length ?? 0
            } 项下载权益并写入审计日志。`,
      },
    }));
    setRefundReasons((prev) => ({ ...prev, [orderId]: "" }));
    await Promise.all([fetchOrderDetail(orderId), fetchOrders()]);
  }

  return (
    <>
      {/* 演示身份切换条 */}
      <section className="role-bar" aria-label="订单售后演示身份切换">
        <div>
          <div style={{ fontWeight: 700, fontSize: 13 }}>当前操作身份：{activeRoleMeta.label}</div>
          <div className="small">{activeRoleMeta.hint}</div>
        </div>
        <div className="role-switch" role="group" aria-label="选择角色">
          {ORDER_ROLES.map((item) => (
            <button
              key={item.role}
              type="button"
              className={role === item.role ? "role-btn role-btn-active" : "role-btn"}
              onClick={() => handleRoleChange(item.role)}
              aria-pressed={role === item.role}
            >
              {item.label}
            </button>
          ))}
        </div>
      </section>

      {/* 状态筛选与订单号搜索 */}
      <section className="form-stack" aria-labelledby="orders-list-title">
        <div className="filter-bar">
          <div className="filter-pills" role="group" aria-label="按订单状态筛选">
            {STATUS_FILTERS.map((f) => (
              <button
                key={f.key}
                type="button"
                className={statusFilter === f.key ? "pill pill-active" : "pill"}
                onClick={() => {
                  setStatusFilter(f.key);
                  fetchOrders({ status: f.key });
                }}
                disabled={loadingList}
              >
                {f.label}
              </button>
            ))}
          </div>

          <form
            className="actions-row"
            onSubmit={(event) => {
              event.preventDefault();
              fetchOrders({ q: searchQuery });
            }}
          >
            <input
              className="input"
              style={{ width: 250, minHeight: 34 }}
              value={searchQuery}
              onChange={(event) => setSearchQuery(event.target.value)}
              placeholder="按订单 ID 或外部订单号搜索"
              aria-label="搜索订单号"
            />
            <button type="submit" className="btn btn-sm btn-primary" disabled={loadingList}>
              {loadingList ? "查询中…" : "搜索"}
            </button>
            <button
              type="button"
              className="btn btn-sm btn-ghost"
              onClick={() => {
                setSearchQuery("");
                setStatusFilter("all");
                fetchOrders({ status: "all", q: "" });
              }}
              disabled={loadingList}
            >
              重置
            </button>
          </form>
        </div>

        <h2 id="orders-list-title" className="small">
          共检索到 <strong className="tabular">{orders.length}</strong> 笔脱敏订单（不支持按明文买家 ID 反查）
        </h2>

        {loadError ? (
          <div className="notice notice-err" role="alert">
            无法加载订单列表：{loadError}
          </div>
        ) : orders.length === 0 ? (
          <div className="empty-box">
            <p className="empty-box-title">当前条件下暂无订单</p>
            <span>可前往「模拟买家店铺」创建测试订单并模拟支付，再回到此页体验客服补发与财务退款。</span>
          </div>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>订单号 / 外部单号</th>
                  <th>商品版本与渠道</th>
                  <th>脱敏买家</th>
                  <th>金额</th>
                  <th>支付状态</th>
                  <th>交付状态</th>
                  <th>有效权益</th>
                  <th>创建时间</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {orders.map((order) => {
                  const entry = catalog[order.product_version_id];
                  const orderMeta = ORDER_STATUS_META[order.status] ?? {
                    label: order.status,
                    tone: "muted" as const,
                  };
                  const deliveryMeta = DELIVERY_STATUS_META[order.delivery_status] ?? {
                    label: order.delivery_status,
                    tone: "muted" as const,
                  };
                  const isExpanded = expandedOrderId === order.order_id;
                  const detail = details[order.order_id];
                  const notice = orderNotice[order.order_id];

                  return (
                    <Fragment key={order.order_id}>
                      <tr>
                        <td>
                          <div className="cell-title">
                            <span className="mono">{shortId(order.order_id)}</span>
                          </div>
                          <div className="cell-meta">
                            外部单号：{shortId(order.external_order_id, 18)}
                          </div>
                        </td>
                        <td>
                          <div className="cell-title">
                            {entry
                              ? `${entry.productTitle} · v${entry.versionRevision}`
                              : shortId(order.product_version_id)}
                          </div>
                          <div className="cell-meta">
                            {CHANNEL_LABELS[order.channel] ?? order.channel} · {order.merchant_id}
                          </div>
                        </td>
                        <td>
                          <span className="mono">{order.buyer_id}</span>
                        </td>
                        <td className="tabular" style={{ fontWeight: 700, color: "var(--accent)" }}>
                          {formatPrice(order.amount_fen, order.currency)}
                        </td>
                        <td>
                          <Badge tone={orderMeta.tone}>{orderMeta.label}</Badge>
                        </td>
                        <td>
                          <Badge tone={deliveryMeta.tone}>{deliveryMeta.label}</Badge>
                        </td>
                        <td className="tabular">
                          <Badge tone={order.active_entitlement_count > 0 ? "ok" : "muted"}>
                            {order.active_entitlement_count} / {order.entitlement_count}
                          </Badge>
                        </td>
                        <td className="small tabular">{formatTime(order.created_at)}</td>
                        <td>
                          <button
                            type="button"
                            className={isExpanded ? "btn btn-sm btn-primary" : "btn btn-sm btn-ghost"}
                            onClick={() => toggleDetail(order.order_id)}
                            aria-expanded={isExpanded}
                          >
                            {isExpanded ? "收起详情" : "展开售后"}
                          </button>
                        </td>
                      </tr>

                      {isExpanded ? (
                        <tr className="drawer-row">
                          <td colSpan={9}>
                            <div className="page-preview-box">
                              <div className="section-head" style={{ marginBottom: 0 }}>
                                <div>
                                  <strong>订单详情与售后处理 · {order.order_id}</strong>
                                  <div className="small">
                                    外部单号 <span className="mono">{order.external_order_id}</span> ·
                                    买家（脱敏）<span className="mono">{order.buyer_id}</span>
                                  </div>
                                </div>
                                <button
                                  type="button"
                                  className="btn btn-sm btn-ghost"
                                  onClick={() => fetchOrderDetail(order.order_id)}
                                  disabled={detailLoadingId === order.order_id}
                                >
                                  {detailLoadingId === order.order_id ? "刷新中…" : "刷新详情"}
                                </button>
                              </div>

                              {notice ? (
                                <div
                                  className={`notice notice-${notice.tone}`}
                                  role={notice.tone === "err" ? "alert" : "status"}
                                >
                                  {notice.text}
                                </div>
                              ) : null}

                              {detailLoadingId === order.order_id && !detail ? (
                                <p className="hint">正在读取订单支付、交付与权益明细…</p>
                              ) : detailError ? (
                                <div className="notice notice-err">{detailError}</div>
                              ) : detail ? (
                                <div className="form-stack">
                                  {/* 支付 / 交付 / 权益三栏明细 */}
                                  <div className="form-grid">
                                    <div className="card card-compact">
                                      <h3 className="section-title" style={{ fontSize: 13, marginBottom: 8 }}>
                                        1. 支付信息
                                      </h3>
                                      <dl className="kv-list">
                                        <dt>支付状态</dt>
                                        <dd>
                                          <Badge
                                            tone={
                                              ORDER_STATUS_META[detail.status]?.tone ?? "muted"
                                            }
                                          >
                                            {ORDER_STATUS_META[detail.status]?.label ??
                                              detail.status}
                                          </Badge>
                                        </dd>
                                        <dt>实付金额</dt>
                                        <dd className="tabular">
                                          {formatPrice(detail.amount_fen, detail.currency)}
                                        </dd>
                                        <dt>渠道 / 商户</dt>
                                        <dd>
                                          {detail.channel} · {detail.merchant_id}
                                        </dd>
                                      </dl>
                                    </div>

                                    <div className="card card-compact">
                                      <h3 className="section-title" style={{ fontSize: 13, marginBottom: 8 }}>
                                        2. 交付记录（{detail.deliveries.length} 次）
                                      </h3>
                                      {detail.deliveries.length === 0 ? (
                                        <p className="small">暂无交付记录。</p>
                                      ) : (
                                        <ul className="claim-list">
                                          {detail.deliveries.map((d) => {
                                            const dm = DELIVERY_STATUS_META[d.status] ?? {
                                              label: d.status,
                                              tone: "muted" as const,
                                            };
                                            return (
                                              <li key={d.delivery_id} className="claim-item">
                                                <div>
                                                  <div className="tabular">
                                                    <strong>第 {d.attempt} 次</strong> ·{" "}
                                                    {formatTime(d.created_at)}
                                                  </div>
                                                  <div className="small">
                                                    {d.sha256 ? `sha256 ${shortId(d.sha256, 12)}` : ""}
                                                    {d.error ? `错误：${d.error}` : ""}
                                                  </div>
                                                </div>
                                                <Badge tone={dm.tone}>{dm.label}</Badge>
                                              </li>
                                            );
                                          })}
                                        </ul>
                                      )}
                                    </div>

                                    <div className="card card-compact">
                                      <h3 className="section-title" style={{ fontSize: 13, marginBottom: 8 }}>
                                        3. 下载权益（{detail.entitlements.length} 项）
                                      </h3>
                                      {detail.entitlements.length === 0 ? (
                                        <p className="small">尚未发放权益（待支付完成）。</p>
                                      ) : (
                                        <ul className="claim-list">
                                          {detail.entitlements.map((ent) => {
                                            const em = ENTITLEMENT_STATUS_META[ent.status] ?? {
                                              label: ent.status,
                                              tone: "muted" as const,
                                            };
                                            return (
                                              <li key={ent.entitlement_id} className="claim-item">
                                                <div>
                                                  <span className="mono">
                                                    {shortId(ent.entitlement_id)}
                                                  </span>{" "}
                                                  <span className="small">({ent.type})</span>
                                                  {ent.revoked_at ? (
                                                    <div className="small tabular">
                                                      撤销于 {formatTime(ent.revoked_at)}
                                                    </div>
                                                  ) : null}
                                                </div>
                                                <Badge tone={em.tone}>{em.label}</Badge>
                                              </li>
                                            );
                                          })}
                                        </ul>
                                      )}
                                    </div>
                                  </div>

                                  {/* 售后动作区（受角色隔离约束） */}
                                  <div className="form-grid-2">
                                    <div className="card-warm card-compact form-stack" style={{ gap: 8 }}>
                                      <div className="actions-row" style={{ justifyContent: "space-between" }}>
                                        <strong style={{ fontSize: 13 }}>补发交付（support / operator）</strong>
                                        <Badge tone={canDeliver ? "ok" : "muted"}>
                                          {canDeliver ? "当前角色可执行" : "权限不足"}
                                        </Badge>
                                      </div>
                                      <p className="small" style={{ margin: 0 }}>
                                        {canDeliver
                                          ? "重新尝试投递商品交付件，不改支付金额，复用同一有效权益。"
                                          : "权限边界：仅客服（support）或运营（operator）可执行补发交付，请在上方切换身份。"}
                                      </p>
                                      <div className="actions-row">
                                        <button
                                          type="button"
                                          className="btn btn-sm btn-primary"
                                          onClick={() => handleRedeliver(detail.order_id)}
                                          disabled={
                                            !canDeliver ||
                                            detail.status !== "paid" ||
                                            actionBusy !== null
                                          }
                                        >
                                          {actionBusy === `deliver-${detail.order_id}`
                                            ? "补发中…"
                                            : "触发补发交付"}
                                        </button>
                                        {detail.status !== "paid" ? (
                                          <span className="small">仅已支付订单可补发</span>
                                        ) : null}
                                      </div>
                                    </div>

                                    <div className="card-warm card-compact form-stack" style={{ gap: 8 }}>
                                      <div className="actions-row" style={{ justifyContent: "space-between" }}>
                                        <strong style={{ fontSize: 13 }}>确认退款（仅财务 finance）</strong>
                                        <Badge tone={canRefund ? "accent" : "muted"}>
                                          {canRefund ? "财务权限就绪" : "非财务受限"}
                                        </Badge>
                                      </div>
                                      <p className="small" style={{ margin: 0 }}>
                                        {canRefund
                                          ? "确认退款将把订单置为 refunded 并立即撤销全部有效下载权益，全程写审计日志。"
                                          : "权限边界：确认退款仅限财务（finance）角色执行。客服、运营与管理员均不可越权退款。"}
                                      </p>
                                      <div className="actions-row">
                                        <input
                                          className="input"
                                          style={{ flex: "1 1 180px", minHeight: 32, fontSize: 13 }}
                                          value={refundReasons[detail.order_id] ?? ""}
                                          onChange={(event) =>
                                            setRefundReasons((prev) => ({
                                              ...prev,
                                              [detail.order_id]: event.target.value,
                                            }))
                                          }
                                          placeholder="填写退款原因（必填，如：买家误购申请全额退款）"
                                          disabled={
                                            !canRefund ||
                                            detail.status === "refunded" ||
                                            actionBusy !== null
                                          }
                                        />
                                        <button
                                          type="button"
                                          className="btn btn-sm btn-danger-solid"
                                          onClick={() => handleRefund(detail.order_id)}
                                          disabled={
                                            !canRefund ||
                                            detail.status === "refunded" ||
                                            actionBusy !== null
                                          }
                                        >
                                          {actionBusy === `refund-${detail.order_id}`
                                            ? "退款处理中…"
                                            : detail.status === "refunded"
                                              ? "已退款"
                                              : "确认退款并撤销权益"}
                                        </button>
                                      </div>
                                    </div>
                                  </div>
                                </div>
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
