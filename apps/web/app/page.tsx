import Link from "next/link";

import { Badge } from "@/components/Badge";
import {
  loadAssets,
  loadCatalog,
  loadDrafts,
  loadOrders,
  loadPublications,
  loadRuns,
} from "@/lib/admin";
import { fetchReady, type ComponentStatus } from "@/lib/api";
import {
  CHANNEL_LABELS,
  DELIVERY_STATUS_META,
  ORDER_STATUS_META,
  RUN_STATUS_META,
  evaluateAssetSalesEligibility,
  formatPrice,
  formatTime,
  shortId,
} from "@/lib/format";

export const dynamic = "force-dynamic";

export const metadata = {
  title: "运营总览",
};

const HEALTH_LABELS: Record<string, string> = {
  database: "数据库",
  migrations: "迁移版本",
  storage: "私有存储",
  worker: "Worker 心跳",
};

const HEALTH_STATUS_TEXT: Record<string, { label: string; dot: string }> = {
  ok: { label: "正常", dot: "dot-ok" },
  error: { label: "异常", dot: "dot-err" },
  stale: { label: "心跳过期", dot: "dot-warn" },
  missing: { label: "未上报", dot: "dot-warn" },
};

function HealthItem({ name, component }: { name: string; component?: ComponentStatus }) {
  const status = component?.status ?? "missing";
  const meta = HEALTH_STATUS_TEXT[status] ?? { label: status, dot: "dot-muted" };
  return (
    <div className="health-cell">
      <div className="health-cell-head">
        <span>{HEALTH_LABELS[name] ?? name}</span>
        {component?.current ? <span className="tabular">{component.current.join(", ")}</span> : null}
      </div>
      <div className="health-cell-val">
        <span className={`status-dot ${meta.dot}`} aria-hidden="true" />
        <span>{meta.label}</span>
      </div>
      {component?.worker_id ? (
        <div className="small tabular">
          {component.worker_id} · {component.age_seconds}s 前
        </div>
      ) : null}
      {component?.message ? <div className="small">{component.message}</div> : null}
    </div>
  );
}

export default async function DashboardPage() {
  const [readyReport, draftsRes, pubsRes, ordersRes, assetsRes, runsRes, catalog] =
    await Promise.all([
      fetchReady(),
      loadDrafts(),
      loadPublications({ limit: 100 }),
      loadOrders({ limit: 50 }),
      loadAssets(),
      loadRuns({ limit: 10 }),
      loadCatalog(),
    ]);

  const pendingDraftCount = draftsRes.ok
    ? draftsRes.data.items.filter((d) => d.status === "draft").length
    : null;
  const totalDraftCount = draftsRes.ok ? draftsRes.data.items.length : null;

  const attentionPubCount = pubsRes.ok
    ? pubsRes.data.items.filter(
        (p) => p.status === "unknown" || p.status === "pending_verification",
      ).length
    : null;
  const preparedPubCount = pubsRes.ok
    ? pubsRes.data.items.filter((p) => p.status === "prepared").length
    : null;

  const attentionOrderCount = ordersRes.ok
    ? ordersRes.data.items.filter(
        (o) =>
          o.status === "reconciliation_required" ||
          (o.status === "paid" && o.delivery_status !== "delivered"),
      ).length
    : null;
  const totalOrderCount = ordersRes.ok ? ordersRes.data.items.length : null;

  const restrictedAssetCount = assetsRes.ok
    ? assetsRes.data.items.filter((a) => !evaluateAssetSalesEligibility(a).allowed).length
    : null;
  const totalAssetCount = assetsRes.ok ? assetsRes.data.items.length : null;

  const recentRuns = runsRes.ok ? runsRes.data.items.slice(0, 6) : [];
  const recentOrders = ordersRes.ok ? ordersRes.data.items.slice(0, 6) : [];

  const anyBackendError =
    !readyReport && !draftsRes.ok && !pubsRes.ok && !ordersRes.ok && !assetsRes.ok;

  return (
    <>
      <header className="page-head">
        <div>
          <p className="page-eyebrow">Operations Control · 本地模拟工作台</p>
          <h1 className="page-title">运营总览</h1>
          <p className="page-sub">
            一站串联备考资料授权、商品建版、AI 模拟生成、人工审核图卡、模拟交易与转化复盘。
          </p>
        </div>
        <div className="page-actions">
          <Link href="/assets" className="btn btn-ghost">
            上传资料
          </Link>
          <Link href="/runs" className="btn btn-primary">
            发起生成任务
          </Link>
        </div>
      </header>

      {anyBackendError ? (
        <div className="notice notice-err" role="alert">
          <strong>后端服务暂不可达：</strong>
          <span>
            无法连接 API 服务（<code>/health/ready</code> 与 <code>/api/v1/*</code>{" "}
            均无响应）。请先启动 <code>api</code>、<code>db</code> 与 <code>worker</code>{" "}
            后刷新页面。
          </span>
        </div>
      ) : null}

      {/* 4 张待办 KPI 卡片 */}
      <section aria-label="核心待办指标">
        <div className="kpi-grid">
          <Link href="/review?status=draft" className="kpi-card reveal reveal-1">
            <div className="kpi-card-top">
              <span className="kpi-label">待审草稿</span>
              <Badge tone={pendingDraftCount && pendingDraftCount > 0 ? "warn" : "ok"}>
                审核队列
              </Badge>
            </div>
            {pendingDraftCount === null ? (
              <div className="kpi-value-unavail">服务暂不可达</div>
            ) : (
              <div className="kpi-value">{pendingDraftCount}</div>
            )}
            <div className="kpi-foot">
              <span className="tabular">
                {totalDraftCount === null ? "接口无响应" : `全部草稿 ${totalDraftCount} 份`}
              </span>
              <span aria-hidden="true">前往审核 →</span>
            </div>
          </Link>

          <Link href="/review" className="kpi-card reveal reveal-2">
            <div className="kpi-card-top">
              <span className="kpi-label">待核实 / 未知发布</span>
              <Badge tone={attentionPubCount && attentionPubCount > 0 ? "err" : "info"}>
                T06 护栏
              </Badge>
            </div>
            {attentionPubCount === null ? (
              <div className="kpi-value-unavail">服务暂不可达</div>
            ) : (
              <div className="kpi-value">{attentionPubCount}</div>
            )}
            <div className="kpi-foot">
              <span className="tabular">
                {preparedPubCount === null
                  ? "接口无响应"
                  : `另有待回填发布包 ${preparedPubCount} 个`}
              </span>
              <span aria-hidden="true">查看发布 →</span>
            </div>
          </Link>

          <Link href="/orders" className="kpi-card reveal reveal-3">
            <div className="kpi-card-top">
              <span className="kpi-label">待对账 / 已付未发订单</span>
              <Badge tone={attentionOrderCount && attentionOrderCount > 0 ? "err" : "ok"}>
                售后对账
              </Badge>
            </div>
            {attentionOrderCount === null ? (
              <div className="kpi-value-unavail">服务暂不可达</div>
            ) : (
              <div className="kpi-value">{attentionOrderCount}</div>
            )}
            <div className="kpi-foot">
              <span className="tabular">
                {totalOrderCount === null ? "接口无响应" : `最近订单 ${totalOrderCount} 笔`}
              </span>
              <span aria-hidden="true">处理订单 →</span>
            </div>
          </Link>

          <Link href="/assets" className="kpi-card reveal reveal-4">
            <div className="kpi-card-top">
              <span className="kpi-label">非销售 / 待补证资料</span>
              <Badge tone={restrictedAssetCount && restrictedAssetCount > 0 ? "warn" : "ok"}>
                授权门禁
              </Badge>
            </div>
            {restrictedAssetCount === null ? (
              <div className="kpi-value-unavail">服务暂不可达</div>
            ) : (
              <div className="kpi-value">{restrictedAssetCount}</div>
            )}
            <div className="kpi-foot">
              <span className="tabular">
                {totalAssetCount === null ? "接口无响应" : `资料库共 ${totalAssetCount} 份`}
              </span>
              <span aria-hidden="true">核查授权 →</span>
            </div>
          </Link>
        </div>
      </section>

      {/* 5 步业务闭环导航条 */}
      <section aria-labelledby="loop-heading">
        <div className="section-head">
          <div>
            <h2 id="loop-heading" className="section-title">
              五步运营闭环
            </h2>
            <p className="section-sub">
              按合规与风控顺序完成从原稿入库到交易复盘的完整演练
            </p>
          </div>
          <Link href="/metrics" className="btn btn-sm btn-ghost">
            直达转化复盘 →
          </Link>
        </div>
        <div className="loop-rail">
          <Link href="/assets" className="loop-step">
            <span className="loop-num">STEP 01</span>
            <span className="loop-title">资料授权</span>
            <span className="loop-desc">上传 PDF/MD/TXT，明确展示与销售授权及凭证有效期</span>
          </Link>
          <Link href="/products" className="loop-step">
            <span className="loop-num">STEP 02</span>
            <span className="loop-title">建版锁定</span>
            <span className="loop-desc">组合授权资料定价建版，自动拦截越权素材并一键锁定</span>
          </Link>
          <Link href="/runs" className="loop-step">
            <span className="loop-num">STEP 03</span>
            <span className="loop-title">任务生成</span>
            <span className="loop-desc">按受众与渠道发起 dry_run 任务，监控步骤费用与预算</span>
          </Link>
          <Link href="/review" className="loop-step">
            <span className="loop-num">STEP 04</span>
            <span className="loop-title">审核导出</span>
            <span className="loop-desc">3:4 卡片预览、人工审批修订、导出中文图卡与 ZIP 发布包</span>
          </Link>
          <Link href="/buyer" className="loop-step">
            <span className="loop-num">STEP 05</span>
            <span className="loop-title">模拟交易与复盘</span>
            <span className="loop-desc">买家沙盒下单支付下载，配合订单售后与窗口转化复盘</span>
          </Link>
        </div>
      </section>

      {/* 双栏速览：最近任务 + 最近脱敏订单 */}
      <section className="dashboard-split" aria-label="近期动态速览">
        <div className="card">
          <div className="section-head">
            <div>
              <h2 className="section-title">最近生成任务</h2>
              <p className="section-sub">查看步骤进度、费用预算与产出草稿</p>
            </div>
            <Link href="/runs" className="btn btn-sm btn-ghost">
              全部任务 →
            </Link>
          </div>

          {!runsRes.ok ? (
            <div className="notice notice-err">
              服务暂不可达：{runsRes.message}（{runsRes.code}）
            </div>
          ) : recentRuns.length === 0 ? (
            <div className="empty-box">
              <p className="empty-box-title">暂无生成任务</p>
              <span>先锁定一个商品版本，再前往「生成任务」发起 dry_run。</span>
            </div>
          ) : (
            <ul className="mini-list">
              {recentRuns.map((run) => {
                const entry = catalog.get(run.product_version_id);
                const statusMeta = RUN_STATUS_META[run.status] ?? {
                  label: run.status,
                  tone: "muted" as const,
                };
                return (
                  <li key={run.run_id} className="mini-row">
                    <div className="mini-main">
                      <div className="cell-title">
                        {entry
                          ? `${entry.productTitle} · v${entry.versionRevision}`
                          : `版本 ${shortId(run.product_version_id)}`}
                      </div>
                      <div className="cell-meta">
                        {run.audience} · {CHANNEL_LABELS[run.channel] ?? run.channel} ·{" "}
                        <span className="tabular">
                          {formatPrice(run.cost_fen)} / {formatPrice(run.budget_fen)}
                        </span>
                      </div>
                      <div className="cell-meta tabular">{formatTime(run.created_at)}</div>
                    </div>
                    <div className="mini-side">
                      <Badge tone={statusMeta.tone}>{statusMeta.label}</Badge>
                      {run.draft_id ? (
                        <Link href={`/review/${run.draft_id}`} className="small">
                          查看草稿 →
                        </Link>
                      ) : (
                        <span className="small">{run.current_step ?? "等待调度"}</span>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </div>

        <div className="card">
          <div className="section-head">
            <div>
              <h2 className="section-title">最近脱敏订单</h2>
              <p className="section-sub">买家身份严格脱敏（仅保留前 4 位）</p>
            </div>
            <Link href="/orders" className="btn btn-sm btn-ghost">
              全部订单 →
            </Link>
          </div>

          {!ordersRes.ok ? (
            <div className="notice notice-err">
              服务暂不可达：{ordersRes.message}（{ordersRes.code}）
            </div>
          ) : recentOrders.length === 0 ? (
            <div className="empty-box">
              <p className="empty-box-title">暂无订单记录</p>
              <span>可前往「模拟买家店铺」体验下单、模拟支付与交付下载流程。</span>
            </div>
          ) : (
            <ul className="mini-list">
              {recentOrders.map((order) => {
                const entry = catalog.get(order.product_version_id);
                const orderMeta = ORDER_STATUS_META[order.status] ?? {
                  label: order.status,
                  tone: "muted" as const,
                };
                const deliveryMeta = DELIVERY_STATUS_META[order.delivery_status] ?? {
                  label: order.delivery_status,
                  tone: "muted" as const,
                };
                return (
                  <li key={order.order_id} className="mini-row">
                    <div className="mini-main">
                      <div className="cell-title">
                        {entry
                          ? `${entry.productTitle} · v${entry.versionRevision}`
                          : `订单 ${shortId(order.order_id)}`}
                      </div>
                      <div className="cell-meta">
                        买家 <span className="mono">{order.buyer_id}</span> ·{" "}
                        <span className="tabular">
                          {formatPrice(order.amount_fen, order.currency)}
                        </span>{" "}
                        · 有效权益{" "}
                        <span className="tabular">
                          {order.active_entitlement_count}/{order.entitlement_count}
                        </span>
                      </div>
                      <div className="cell-meta tabular">{formatTime(order.created_at)}</div>
                    </div>
                    <div className="mini-side">
                      <Badge tone={orderMeta.tone}>{orderMeta.label}</Badge>
                      <Badge tone={deliveryMeta.tone}>{deliveryMeta.label}</Badge>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </section>

      {/* 底部紧凑系统健康条 */}
      <section className="card card-compact" aria-labelledby="health-heading">
        <div className="section-head" style={{ marginBottom: 12 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <h2 id="health-heading" className="section-title" style={{ fontSize: 14 }}>
              系统健康状态
            </h2>
            {readyReport ? (
              <Badge tone={readyReport.ready ? "ok" : "warn"}>
                {readyReport.ready ? "全部就绪" : "存在降级项"}
              </Badge>
            ) : (
              <Badge tone="err">服务暂不可达</Badge>
            )}
          </div>
          <div className="small">
            {readyReport ? (
              <>
                trace_id <span className="mono">{readyReport.trace_id}</span>
              </>
            ) : (
              "无法连接 /health/ready"
            )}
          </div>
        </div>
        <div className="health-strip">
          {["database", "migrations", "storage", "worker"].map((name) => (
            <HealthItem key={name} name={name} component={readyReport?.components[name]} />
          ))}
        </div>
      </section>
    </>
  );
}
