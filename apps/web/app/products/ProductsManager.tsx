"use client";

import Link from "next/link";
import { useState } from "react";

import { Badge } from "@/components/Badge";
import type {
  AssetSummary,
  ProductRow,
  ProductWithVersions,
  VersionInfo,
  VersionPreview,
} from "@/lib/admin";
import { callAdmin } from "@/lib/admin-client";
import {
  PARSE_STATUS_META,
  RIGHTS_ISSUE_META,
  RIGHTS_META,
  VERSION_STATUS_META,
  evaluateAssetSalesEligibility,
  formatBytes,
  formatPrice,
  formatTime,
  shortId,
} from "@/lib/format";

type Props = {
  initialProducts: ProductWithVersions[];
  initialAssets: AssetSummary[];
  initialError: string | null;
};

type BlockedAssetIssue = {
  asset_id: string;
  issues: string[];
};

type VersionFormState = {
  assetIds: string[];
  priceFen: string;
  currency: string;
  deliveryFile: File | null;
};

const DEFAULT_VERSION_FORM: VersionFormState = {
  assetIds: [],
  priceFen: "1990",
  currency: "CNY",
  deliveryFile: null,
};

function parseBlockedIssues(details?: Record<string, unknown>): BlockedAssetIssue[] {
  if (!details) {
    return [];
  }
  const blocked = details.blocked_assets;
  if (Array.isArray(blocked)) {
    return blocked
      .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === "object"))
      .map((item) => ({
        asset_id: String(item.asset_id ?? ""),
        issues: Array.isArray(item.issues) ? item.issues.map(String) : [],
      }));
  }
  const rawIssues = details.issues;
  if (Array.isArray(rawIssues)) {
    return [{ asset_id: "", issues: rawIssues.map(String) }];
  }
  return [];
}

export default function ProductsManager({ initialProducts, initialAssets, initialError }: Props) {
  const [products, setProducts] = useState<ProductWithVersions[]>(initialProducts);
  const [assets] = useState<AssetSummary[]>(initialAssets);
  const [loadError, setLoadError] = useState<string | null>(initialError);

  // 新建商品
  const [newTitle, setNewTitle] = useState("");
  const [creatingProduct, setCreatingProduct] = useState(false);
  const [createProductErr, setCreateProductErr] = useState<string | null>(null);
  const [createProductOk, setCreateProductOk] = useState<string | null>(null);

  // 展开的商品 ID（默认展开首个商品）
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>(() => {
    const map: Record<string, boolean> = {};
    if (initialProducts[0]) {
      map[initialProducts[0].product_id] = true;
    }
    return map;
  });

  // 各商品的新建版本表单状态
  const [forms, setForms] = useState<Record<string, VersionFormState>>({});
  const [showVersionForm, setShowVersionForm] = useState<Record<string, boolean>>({});
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [productMessages, setProductMessages] = useState<
    Record<
      string,
      {
        tone: "ok" | "err";
        text: string;
        blocked?: BlockedAssetIssue[];
      }
    >
  >({});

  // 来源页预览
  const [previewKey, setPreviewKey] = useState<string | null>(null);
  const [previewData, setPreviewData] = useState<VersionPreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);

  const assetById = new Map(assets.map((asset) => [asset.asset_id, asset]));

  function getForm(productId: string): VersionFormState {
    return forms[productId] ?? DEFAULT_VERSION_FORM;
  }

  function updateForm(productId: string, patch: Partial<VersionFormState>) {
    setForms((prev) => ({
      ...prev,
      [productId]: { ...(prev[productId] ?? DEFAULT_VERSION_FORM), ...patch },
    }));
  }

  function toggleAssetPick(productId: string, assetId: string) {
    const current = getForm(productId).assetIds;
    const next = current.includes(assetId)
      ? current.filter((id) => id !== assetId)
      : [...current, assetId];
    updateForm(productId, { assetIds: next });
  }

  async function refreshAllProducts() {
    const prodRes = await callAdmin<{ items: ProductRow[] }>("api/v1/products", "operator");
    if (!prodRes.ok) {
      setLoadError(`${prodRes.message}（${prodRes.code}）`);
      return;
    }
    const enriched = await Promise.all(
      prodRes.data.items.map(async (p): Promise<ProductWithVersions> => {
        const verRes = await callAdmin<{ items: VersionInfo[] }>(
          `api/v1/products/${p.product_id}/versions`,
          "operator",
        );
        return { ...p, versions: verRes.ok ? verRes.data.items : [] };
      }),
    );
    setProducts(enriched);
    setLoadError(null);
  }

  async function handleCreateProduct(event: React.FormEvent) {
    event.preventDefault();
    const trimmed = newTitle.trim();
    if (!trimmed) {
      setCreateProductErr("商品标题不能为空");
      return;
    }
    setCreatingProduct(true);
    setCreateProductErr(null);
    setCreateProductOk(null);
    const res = await callAdmin<ProductRow>("api/v1/products", "operator", {
      method: "POST",
      body: { title: trimmed },
    });
    setCreatingProduct(false);
    if (!res.ok) {
      setCreateProductErr(`${res.message}（${res.code}）`);
      return;
    }
    setNewTitle("");
    setCreateProductOk(`已创建商品「${res.data.title}」，现在可为其新建商品版本。`);
    setExpandedIds((prev) => ({ ...prev, [res.data.product_id]: true }));
    setShowVersionForm((prev) => ({ ...prev, [res.data.product_id]: true }));
    await refreshAllProducts();
  }

  async function handleCreateVersion(productId: string, event: React.FormEvent) {
    event.preventDefault();
    const form = getForm(productId);
    if (form.assetIds.length === 0) {
      setProductMessages((prev) => ({
        ...prev,
        [productId]: { tone: "err", text: "请至少勾选 1 份来源资料" },
      }));
      return;
    }
    const priceFen = Number(form.priceFen);
    if (!Number.isInteger(priceFen) || priceFen < 0) {
      setProductMessages((prev) => ({
        ...prev,
        [productId]: { tone: "err", text: "价格（分）必须是非负整数，例如 1990 表示 ¥19.90" },
      }));
      return;
    }

    const fd = new FormData();
    for (const id of form.assetIds) {
      fd.append("asset_ids", id);
    }
    fd.append("price_fen", String(priceFen));
    fd.append("currency", (form.currency || "CNY").trim().toUpperCase());
    if (form.deliveryFile) {
      fd.append("delivery_file", form.deliveryFile);
    }

    setBusyKey(`create-ver-${productId}`);
    setProductMessages((prev) => {
      const next = { ...prev };
      delete next[productId];
      return next;
    });

    const res = await callAdmin<VersionInfo & { asset_count?: number }>(
      `api/v1/products/${productId}/versions`,
      "operator",
      { method: "POST", formData: fd },
    );
    setBusyKey(null);

    if (!res.ok) {
      const blocked = res.code === "sales_rights_blocked" ? parseBlockedIssues(res.details) : [];
      setProductMessages((prev) => ({
        ...prev,
        [productId]: {
          tone: "err",
          text: `${res.message}（${res.code}，HTTP ${res.status}）`,
          blocked,
        },
      }));
      return;
    }

    setProductMessages((prev) => ({
      ...prev,
      [productId]: {
        tone: "ok",
        text: `已创建第 ${res.data.revision} 版（售价 ${formatPrice(res.data.price_fen, res.data.currency)}），授权核验通过；锁定后即可用于售卖与生成。`,
      },
    }));
    updateForm(productId, { deliveryFile: null });
    setShowVersionForm((prev) => ({ ...prev, [productId]: false }));
    await refreshAllProducts();
  }

  async function handleLock(productId: string, version: VersionInfo) {
    setBusyKey(`lock-${version.product_version_id}`);
    const res = await callAdmin<VersionInfo & { already_locked?: boolean }>(
      `api/v1/products/${productId}/versions/${version.product_version_id}/lock?revision=${version.revision}`,
      "operator",
      { method: "POST" },
    );
    setBusyKey(null);
    if (!res.ok) {
      setProductMessages((prev) => ({
        ...prev,
        [productId]: { tone: "err", text: `锁定失败：${res.message}（${res.code}）` },
      }));
      return;
    }
    setProductMessages((prev) => ({
      ...prev,
      [productId]: {
        tone: "ok",
        text: res.data.already_locked
          ? `第 ${version.revision} 版此前已锁定。`
          : `已锁定第 ${version.revision} 版：现可在「模拟买家店铺」售卖，或前往「生成任务」产出推广草稿。`,
      },
    }));
    await refreshAllProducts();
  }

  async function handlePreview(productId: string, versionId: string) {
    const key = `${productId}:${versionId}`;
    if (previewKey === key) {
      setPreviewKey(null);
      setPreviewData(null);
      setPreviewError(null);
      return;
    }
    setPreviewKey(key);
    setPreviewLoading(true);
    setPreviewError(null);
    setPreviewData(null);
    const res = await callAdmin<VersionPreview>(
      `api/v1/products/${productId}/versions/${versionId}/preview`,
      "operator",
    );
    setPreviewLoading(false);
    if (!res.ok) {
      setPreviewError(`${res.message}（${res.code}）`);
      return;
    }
    setPreviewData(res.data);
  }

  return (
    <>
      {/* 创建商品条 */}
      <section className="card card-compact" aria-labelledby="new-product-title">
        <div className="section-head" style={{ marginBottom: 10 }}>
          <div>
            <h2 id="new-product-title" className="section-title">
              新建备考商品
            </h2>
            <p className="section-sub">先建立商品主体，再按修订递增创建不同定价与资料组合的版本</p>
          </div>
          <Link href="/assets" className="btn btn-sm btn-ghost">
            前往资料库补充资料 →
          </Link>
        </div>

        {createProductErr ? (
          <div className="notice notice-err" style={{ marginBottom: 10 }} role="alert">
            {createProductErr}
          </div>
        ) : null}
        {createProductOk ? (
          <div className="notice notice-ok" style={{ marginBottom: 10 }} role="status">
            {createProductOk}
          </div>
        ) : null}

        <form className="actions-row" onSubmit={handleCreateProduct}>
          <input
            className="input"
            style={{ flex: "1 1 320px", maxWidth: 520 }}
            value={newTitle}
            onChange={(event) => setNewTitle(event.target.value)}
            placeholder="例如：2026 考研英语二作文冲刺手册（附真题范文）"
            disabled={creatingProduct}
            aria-label="新商品标题"
          />
          <button type="submit" className="btn btn-primary" disabled={creatingProduct}>
            {creatingProduct ? "创建中…" : "创建商品"}
          </button>
        </form>
      </section>

      {loadError ? (
        <div className="notice notice-err" role="alert">
          无法读取商品列表：{loadError}
        </div>
      ) : null}

      {/* 商品卡片与版本清单 */}
      {products.length === 0 ? (
        <div className="empty-box">
          <p className="empty-box-title">暂无商品</p>
          <span>在上方输入商品标题创建首个备考资料商品。</span>
        </div>
      ) : (
        <section className="form-stack" aria-label="商品与版本列表">
          {products.map((product) => {
            const isExpanded = Boolean(expandedIds[product.product_id]);
            const isFormOpen = Boolean(showVersionForm[product.product_id]);
            const lockedCount = product.versions.filter((v) => v.status === "locked").length;
            const form = getForm(product.product_id);
            const message = productMessages[product.product_id];
            const previewPrice = Number(form.priceFen);

            return (
              <article key={product.product_id} className="card">
                <div className="section-head" style={{ marginBottom: isExpanded ? 14 : 0 }}>
                  <div>
                    <div className="actions-row" style={{ gap: 8 }}>
                      <h2 className="section-title">{product.title}</h2>
                      <Badge tone={lockedCount > 0 ? "ok" : "muted"}>
                        {lockedCount > 0 ? `${lockedCount} 个已锁可售` : "待锁版本"}
                      </Badge>
                      <span className="small tabular">共 {product.versions.length} 个版本</span>
                    </div>
                    <div className="cell-meta">
                      商品 ID <span className="mono">{shortId(product.product_id)}</span> ·
                      商品版本 v{product.version}
                    </div>
                  </div>

                  <div className="actions-row">
                    <button
                      type="button"
                      className="btn btn-sm btn-accent"
                      onClick={() => {
                        setExpandedIds((prev) => ({ ...prev, [product.product_id]: true }));
                        setShowVersionForm((prev) => ({
                          ...prev,
                          [product.product_id]: !prev[product.product_id],
                        }));
                      }}
                    >
                      {isFormOpen ? "收起建版表单" : "+ 新建版本"}
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm btn-ghost"
                      onClick={() =>
                        setExpandedIds((prev) => ({
                          ...prev,
                          [product.product_id]: !prev[product.product_id],
                        }))
                      }
                      aria-expanded={isExpanded}
                    >
                      {isExpanded ? "收起" : "展开版本"}
                    </button>
                  </div>
                </div>

                {message ? (
                  <div
                    className={`notice notice-${message.tone}`}
                    style={{ marginBottom: 14 }}
                    role={message.tone === "err" ? "alert" : "status"}
                  >
                    <strong>{message.text}</strong>
                    {message.blocked && message.blocked.length > 0 ? (
                      <div className="form-stack" style={{ gap: 6, marginTop: 4 }}>
                        <span className="small" style={{ color: "inherit" }}>
                          授权拦截明细（共 {message.blocked.length} 项不满足销售要求，未写入任何版本行）：
                        </span>
                        <ul className="claim-list">
                          {message.blocked.map((entry, idx) => {
                            const asset = assetById.get(entry.asset_id);
                            return (
                              <li key={`${entry.asset_id}-${idx}`} className="claim-item">
                                <div>
                                  <strong>
                                    {asset
                                      ? asset.filename
                                      : entry.asset_id
                                        ? `资料 ${shortId(entry.asset_id)}`
                                        : "授权校验项"}
                                  </strong>
                                  <div className="small" style={{ marginTop: 2 }}>
                                    {entry.issues
                                      .map((code) => {
                                        const meta = RIGHTS_ISSUE_META[code];
                                        return meta
                                          ? `${meta.label}（${code}）：${meta.detail}`
                                          : code;
                                      })
                                      .join("；")}
                                  </div>
                                </div>
                                <div className="actions-row" style={{ gap: 4 }}>
                                  {entry.issues.map((code) => (
                                    <Badge key={code} tone="err">
                                      {code}
                                    </Badge>
                                  ))}
                                </div>
                              </li>
                            );
                          })}
                        </ul>
                      </div>
                    ) : null}
                  </div>
                ) : null}

                {isExpanded ? (
                  <div className="form-stack" style={{ gap: 16 }}>
                    {/* 新建版本表单 */}
                    {isFormOpen ? (
                      <form
                        className="card-warm form-stack"
                        onSubmit={(event) => handleCreateVersion(product.product_id, event)}
                      >
                        <div className="section-head" style={{ marginBottom: 0 }}>
                          <div>
                            <strong>创建新商品版本（multipart）</strong>
                            <p className="small" style={{ margin: "2px 0 0" }}>
                              勾选关联资料（可故意勾选非销售/缺凭证资料以验证 409 拦截护栏）
                            </p>
                          </div>
                          <span className="small tabular">已选 {form.assetIds.length} 份资料</span>
                        </div>

                        {assets.length === 0 ? (
                          <div className="notice notice-warn">
                            资料库为空，请先前往 <Link href="/assets">资料库</Link> 上传至少 1
                            份资料。
                          </div>
                        ) : (
                          <div className="asset-checklist" role="group" aria-label="选择来源资料">
                            {assets.map((asset) => {
                              const checked = form.assetIds.includes(asset.asset_id);
                              const sales = evaluateAssetSalesEligibility(asset);
                              const rMeta = RIGHTS_META[asset.rights] ?? {
                                label: asset.rights,
                                tone: "muted" as const,
                              };
                              return (
                                <label
                                  key={asset.asset_id}
                                  className={
                                    checked ? "asset-pick asset-pick-selected" : "asset-pick"
                                  }
                                >
                                  <input
                                    type="checkbox"
                                    checked={checked}
                                    onChange={() =>
                                      toggleAssetPick(product.product_id, asset.asset_id)
                                    }
                                  />
                                  <div style={{ minWidth: 0, flex: 1 }}>
                                    <div className="cell-title" style={{ fontSize: 13 }}>
                                      {asset.filename}
                                    </div>
                                    <div className="actions-row" style={{ gap: 4, marginTop: 4 }}>
                                      <Badge tone={rMeta.tone}>{rMeta.label}</Badge>
                                      {!sales.allowed ? (
                                        <Badge tone="err">
                                          {sales.issues
                                            .map((i) => RIGHTS_ISSUE_META[i]?.label ?? i)
                                            .join("/")}
                                        </Badge>
                                      ) : (
                                        <Badge tone="ok">合规</Badge>
                                      )}
                                    </div>
                                  </div>
                                </label>
                              );
                            })}
                          </div>
                        )}

                        <div className="form-grid">
                          <label className="field">
                            <span className="field-label">
                              售价（整数分 price_fen）
                              {Number.isInteger(previewPrice) && previewPrice >= 0
                                ? ` · 折合 ${formatPrice(previewPrice, form.currency || "CNY")}`
                                : ""}
                            </span>
                            <input
                              className="input tabular"
                              type="number"
                              min={0}
                              step={1}
                              value={form.priceFen}
                              onChange={(event) =>
                                updateForm(product.product_id, { priceFen: event.target.value })
                              }
                            />
                          </label>

                          <label className="field">
                            <span className="field-label">币种 currency</span>
                            <input
                              className="input"
                              maxLength={3}
                              value={form.currency}
                              onChange={(event) =>
                                updateForm(product.product_id, {
                                  currency: event.target.value.toUpperCase(),
                                })
                              }
                            />
                          </label>

                          <label className="field">
                            <span className="field-label">
                              交付文件 delivery_file（选填，买家支付后下载此文件）
                            </span>
                            <input
                              className="input"
                              type="file"
                              onChange={(event) =>
                                updateForm(product.product_id, {
                                  deliveryFile: event.target.files?.[0] ?? null,
                                })
                              }
                            />
                            {form.deliveryFile ? (
                              <span className="small tabular">
                                已选：{form.deliveryFile.name}（{formatBytes(form.deliveryFile.size)}）
                              </span>
                            ) : null}
                          </label>
                        </div>

                        <div className="actions-row">
                          <button
                            type="submit"
                            className="btn btn-primary"
                            disabled={busyKey === `create-ver-${product.product_id}`}
                          >
                            {busyKey === `create-ver-${product.product_id}`
                              ? "核验并创建中…"
                              : "核验授权并创建版本"}
                          </button>
                          <button
                            type="button"
                            className="btn btn-ghost"
                            onClick={() =>
                              setShowVersionForm((prev) => ({
                                ...prev,
                                [product.product_id]: false,
                              }))
                            }
                          >
                            取消
                          </button>
                        </div>
                      </form>
                    ) : null}

                    {/* 版本列表 */}
                    {product.versions.length === 0 ? (
                      <div className="empty-box">
                        <p className="empty-box-title">该商品暂无版本</p>
                        <span>点击右上角「+ 新建版本」绑定已授权资料并定价。</span>
                      </div>
                    ) : (
                      <div className="table-wrap">
                        <table className="data-table">
                          <thead>
                            <tr>
                              <th>版本修订</th>
                              <th>售价</th>
                              <th>状态</th>
                              <th>交付文件</th>
                              <th>创建时间</th>
                              <th>操作</th>
                            </tr>
                          </thead>
                          <tbody>
                            {product.versions.map((version) => {
                              const vMeta = VERSION_STATUS_META[version.status] ?? {
                                label: version.status,
                                tone: "muted" as const,
                              };
                              const isPreviewOpen =
                                previewKey === `${product.product_id}:${version.product_version_id}`;

                              return (
                                <tr key={version.product_version_id}>
                                  <td>
                                    <div className="cell-title tabular">第 {version.revision} 版</div>
                                    <div className="cell-meta">
                                      <span className="mono">
                                        {shortId(version.product_version_id)}
                                      </span>
                                    </div>
                                  </td>
                                  <td className="tabular" style={{ fontWeight: 700, color: "var(--accent)" }}>
                                    {formatPrice(version.price_fen, version.currency)}
                                  </td>
                                  <td>
                                    <Badge tone={vMeta.tone}>{vMeta.label}</Badge>
                                  </td>
                                  <td>
                                    {version.delivery_object_key ? (
                                      <div>
                                        <Badge tone="ok">已上传交付件</Badge>
                                        <div className="cell-meta">
                                          sha256{" "}
                                          <span className="mono">
                                            {shortId(version.delivery_sha256, 10)}
                                          </span>
                                        </div>
                                      </div>
                                    ) : (
                                      <Badge tone="muted">未附交付件</Badge>
                                    )}
                                  </td>
                                  <td className="tabular small">{formatTime(version.created_at)}</td>
                                  <td>
                                    <div className="actions-row" style={{ gap: 6 }}>
                                      {version.status === "draft" ? (
                                        <button
                                          type="button"
                                          className="btn btn-sm btn-primary"
                                          onClick={() => handleLock(product.product_id, version)}
                                          disabled={busyKey === `lock-${version.product_version_id}`}
                                        >
                                          {busyKey === `lock-${version.product_version_id}`
                                            ? "锁定中…"
                                            : "一键锁定"}
                                        </button>
                                      ) : null}
                                      <button
                                        type="button"
                                        className={
                                          isPreviewOpen
                                            ? "btn btn-sm btn-primary"
                                            : "btn btn-sm btn-ghost"
                                        }
                                        onClick={() =>
                                          handlePreview(
                                            product.product_id,
                                            version.product_version_id,
                                          )
                                        }
                                      >
                                        {isPreviewOpen ? "收起来源" : "预览来源页"}
                                      </button>
                                      <Link
                                        href={`/runs?product_version_id=${encodeURIComponent(version.product_version_id)}`}
                                        className="btn btn-sm btn-ghost"
                                      >
                                        去生成 →
                                      </Link>
                                    </div>
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    )}

                    {/* 版本来源页预览抽屉 */}
                    {previewKey && previewKey.startsWith(`${product.product_id}:`) ? (
                      <div className="page-preview-box">
                        <div className="section-head" style={{ marginBottom: 0 }}>
                          <strong>版本来源页核验预览</strong>
                          <button
                            type="button"
                            className="btn btn-sm btn-ghost"
                            onClick={() => {
                              setPreviewKey(null);
                              setPreviewData(null);
                            }}
                          >
                            关闭预览
                          </button>
                        </div>

                        {previewLoading ? (
                          <p className="hint">正在读取版本关联的来源资料与页文本…</p>
                        ) : previewError ? (
                          <div className="notice notice-err">{previewError}</div>
                        ) : previewData ? (
                          <div className="form-stack">
                            {previewData.missing_pages.length > 0 ? (
                              <div className="notice notice-warn">
                                检测到缺失页（需 OCR）：
                                {previewData.missing_pages
                                  .map((m) => `${shortId(m.asset_id)} 第 ${m.pages.join(", ")} 页`)
                                  .join("；")}
                              </div>
                            ) : null}

                            {previewData.sources.map((src) => {
                              const rMeta = RIGHTS_META[src.rights] ?? {
                                label: src.rights,
                                tone: "muted" as const,
                              };
                              const pMeta = PARSE_STATUS_META[src.parse_status] ?? {
                                label: src.parse_status,
                                tone: "muted" as const,
                              };
                              return (
                                <div key={src.asset_id} className="card card-compact">
                                  <div className="section-head" style={{ marginBottom: 8 }}>
                                    <div>
                                      <strong>{src.filename}</strong>{" "}
                                      <span className="mono">{shortId(src.asset_id)}</span>
                                    </div>
                                    <div className="actions-row" style={{ gap: 6 }}>
                                      <Badge tone={rMeta.tone}>{rMeta.label}</Badge>
                                      <Badge tone={pMeta.tone}>{pMeta.label}</Badge>
                                      {src.evidence_key ? (
                                        <span className="mono">{src.evidence_key}</span>
                                      ) : null}
                                    </div>
                                  </div>
                                  <div className="form-stack" style={{ gap: 8 }}>
                                    {src.pages.map((page) => (
                                      <div key={page.page_no}>
                                        <div className="small tabular" style={{ marginBottom: 4 }}>
                                          第 {page.page_no} 页 · {page.char_count} 字
                                          {page.is_missing ? " · ⚠ 缺失页" : ""}
                                        </div>
                                        <pre className="page-text" style={{ maxHeight: 140 }}>
                                          {page.text || "（空白或扫描页）"}
                                        </pre>
                                      </div>
                                    ))}
                                  </div>
                                </div>
                              );
                            })}
                          </div>
                        ) : null}
                      </div>
                    ) : null}
                  </div>
                ) : null}
              </article>
            );
          })}
        </section>
      )}
    </>
  );
}
