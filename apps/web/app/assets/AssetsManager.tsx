"use client";

import { Fragment, useRef, useState } from "react";

import { Badge } from "@/components/Badge";
import type { AssetPagePreview, AssetSummary } from "@/lib/admin";
import { callAdmin } from "@/lib/admin-client";
import {
  PARSE_STATUS_META,
  RIGHTS_ISSUE_META,
  RIGHTS_META,
  evaluateAssetSalesEligibility,
  formatBytes,
  formatDateShort,
  shortId,
} from "@/lib/format";

type Props = {
  initialAssets: AssetSummary[];
  initialError: string | null;
};

const RIGHTS_OPTIONS = [
  { value: "display_and_sales", label: "展示 + 销售 (display_and_sales)" },
  { value: "display_only", label: "仅展示 (display_only)" },
  { value: "reference_only", label: "仅限参考 (reference_only)" },
] as const;

const FILTER_OPTIONS = [
  { key: "all", label: "全部资料" },
  { key: "display_and_sales", label: "展示 + 销售" },
  { key: "display_only", label: "仅展示" },
  { key: "reference_only", label: "仅限参考" },
] as const;

type FilterKey = (typeof FILTER_OPTIONS)[number]["key"];

export default function AssetsManager({ initialAssets, initialError }: Props) {
  const [assets, setAssets] = useState<AssetSummary[]>(initialAssets);
  const [loadError, setLoadError] = useState<string | null>(initialError);
  const [filter, setFilter] = useState<FilterKey>("all");
  const [query, setQuery] = useState("");
  const [refreshing, setRefreshing] = useState(false);

  // 上传表单状态
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [rights, setRights] = useState<(typeof RIGHTS_OPTIONS)[number]["value"]>("display_and_sales");
  const [evidence, setEvidence] = useState("");
  const [expiresAt, setExpiresAt] = useState("");
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploadNotice, setUploadNotice] = useState<string | null>(null);

  // 逐页预览抽屉状态
  const [expandedAssetId, setExpandedAssetId] = useState<string | null>(null);
  const [activePageNo, setActivePageNo] = useState<number>(1);
  const [pageLoading, setPageLoading] = useState(false);
  const [pageError, setPageError] = useState<string | null>(null);
  const [pageCache, setPageCache] = useState<Record<string, AssetPagePreview>>({});

  async function refreshList(nextFilter?: FilterKey) {
    const active = nextFilter ?? filter;
    setRefreshing(true);
    setLoadError(null);
    const qs = active === "all" ? "" : `?rights=${encodeURIComponent(active)}`;
    const res = await callAdmin<{ items: AssetSummary[] }>(`api/v1/assets${qs}`, "operator");
    setRefreshing(false);
    if (!res.ok) {
      setLoadError(`${res.message}（${res.code}，HTTP ${res.status}）`);
      return;
    }
    setAssets(res.data.items);
  }

  async function handleFilterChange(next: FilterKey) {
    setFilter(next);
    await refreshList(next);
  }

  async function handleUpload(event: React.FormEvent) {
    event.preventDefault();
    if (!selectedFile) {
      setUploadError("请先选择要上传的 PDF、TXT 或 MD 文件");
      return;
    }
    setUploading(true);
    setUploadError(null);
    setUploadNotice(null);

    const formData = new FormData();
    formData.append("file", selectedFile);
    formData.append("rights", rights);
    if (evidence.trim()) {
      formData.append("evidence", evidence.trim());
    }
    if (expiresAt.trim()) {
      const iso = new Date(expiresAt).toISOString();
      formData.append("expires_at", iso);
    }

    const res = await callAdmin<AssetSummary>("api/v1/assets", "operator", {
      method: "POST",
      formData,
    });
    setUploading(false);

    if (!res.ok) {
      setUploadError(`${res.message}（${res.code}）`);
      return;
    }

    setUploadNotice(
      res.data.deduplicated
        ? `已命中去重复用：${res.data.filename}（${res.data.page_count} 页 · 相同内容与授权配置不重复建档）。`
        : `上传并解析成功：${res.data.filename}（共 ${res.data.page_count} 页，状态：${
            PARSE_STATUS_META[res.data.parse_status]?.label ?? res.data.parse_status
          }）。`,
    );
    setSelectedFile(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
    setFilter("all");
    await refreshList("all");
  }

  async function fetchAssetPage(assetId: string, pageNo: number) {
    const cacheKey = `${assetId}:${pageNo}`;
    setActivePageNo(pageNo);
    setPageError(null);
    if (pageCache[cacheKey]) {
      return;
    }
    setPageLoading(true);
    const res = await callAdmin<AssetPagePreview>(
      `api/v1/assets/${assetId}/pages/${pageNo}`,
      "operator",
    );
    setPageLoading(false);
    if (!res.ok) {
      setPageError(`${res.message}（${res.code}）`);
      return;
    }
    setPageCache((prev) => ({ ...prev, [cacheKey]: res.data }));
  }

  async function togglePreview(asset: AssetSummary) {
    if (expandedAssetId === asset.asset_id) {
      setExpandedAssetId(null);
      return;
    }
    setExpandedAssetId(asset.asset_id);
    if (asset.page_count > 0) {
      await fetchAssetPage(asset.asset_id, 1);
    }
  }

  const normalizedQuery = query.trim().toLowerCase();
  const visibleAssets = assets.filter((asset) => {
    if (!normalizedQuery) {
      return true;
    }
    return (
      asset.filename.toLowerCase().includes(normalizedQuery) ||
      asset.asset_id.toLowerCase().includes(normalizedQuery) ||
      (asset.evidence_key ?? "").toLowerCase().includes(normalizedQuery)
    );
  });

  const activePreview =
    expandedAssetId !== null ? pageCache[`${expandedAssetId}:${activePageNo}`] ?? null : null;

  return (
    <>
      {/* 上传资料表单卡 */}
      <section className="card" aria-labelledby="upload-asset-title">
        <div className="section-head">
          <div>
            <h2 id="upload-asset-title" className="section-title">
              上传备考资料与授权登记
            </h2>
            <p className="section-sub">
              以运营（operator）身份提交 multipart 上传，后端自动计算 SHA-256 去重并逐页提取文本
            </p>
          </div>
          <Badge tone="info">支持 .pdf / .txt / .md</Badge>
        </div>

        {uploadError ? (
          <div className="notice notice-err" style={{ marginBottom: 12 }} role="alert">
            {uploadError}
          </div>
        ) : null}
        {uploadNotice ? (
          <div className="notice notice-ok" style={{ marginBottom: 12 }} role="status">
            {uploadNotice}
          </div>
        ) : null}

        <form className="form-stack" onSubmit={handleUpload}>
          <div className="file-drop">
            <div>
              <div className="cell-title">
                {selectedFile ? selectedFile.name : "选择需要入库的备考资料文件"}
              </div>
              <div className="cell-meta tabular">
                {selectedFile
                  ? `大小 ${formatBytes(selectedFile.size)} · 类型 ${selectedFile.type || "按扩展名识别"}`
                  : "单文件不超过 20MB；TXT/MD 可用换页符 \\f 分页，PDF 自动提取每页文本"}
              </div>
            </div>
            <label className="btn btn-ghost">
              {selectedFile ? "更换文件" : "选择文件"}
              <input
                ref={fileInputRef}
                type="file"
                accept=".pdf,.txt,.md"
                style={{ display: "none" }}
                onChange={(event) => {
                  const file = event.target.files?.[0] ?? null;
                  setSelectedFile(file);
                  setUploadError(null);
                }}
                disabled={uploading}
              />
            </label>
          </div>

          <div className="form-grid">
            <label className="field">
              <span className="field-label">授权范围 rights</span>
              <select
                className="select"
                value={rights}
                onChange={(event) =>
                  setRights(event.target.value as (typeof RIGHTS_OPTIONS)[number]["value"])
                }
                disabled={uploading}
              >
                {RIGHTS_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
              <span className="small">{RIGHTS_META[rights]?.desc}</span>
            </label>

            <label className="field">
              <span className="field-label">授权凭证编号 evidence（销售必填）</span>
              <input
                className="input"
                value={evidence}
                onChange={(event) => setEvidence(event.target.value)}
                placeholder="例如：license-kaoyan-2026-001"
                disabled={uploading}
              />
              <span className="small">未填凭证即使选择「展示+销售」也会在建版时被拦截</span>
            </label>

            <label className="field">
              <span className="field-label">授权到期时间 expires_at（选填）</span>
              <input
                className="input"
                type="datetime-local"
                value={expiresAt}
                onChange={(event) => setExpiresAt(event.target.value)}
                disabled={uploading}
              />
              <span className="small">留空表示长期有效；过期后自动失去销售资格</span>
            </label>
          </div>

          <div className="actions-row">
            <button type="submit" className="btn btn-primary" disabled={uploading}>
              {uploading ? "上传并解析中…" : "上传资料并解析"}
            </button>
          </div>
        </form>
      </section>

      {/* 资料库筛选与列表 */}
      <section className="form-stack" aria-labelledby="assets-list-title">
        <div className="filter-bar">
          <div>
            <h2 id="assets-list-title" className="section-title">
              资料清单（<span className="tabular">{visibleAssets.length}</span>）
            </h2>
          </div>

          <div className="actions-row">
            <div className="filter-pills" role="group" aria-label="按授权筛选">
              {FILTER_OPTIONS.map((opt) => (
                <button
                  key={opt.key}
                  type="button"
                  className={filter === opt.key ? "pill pill-active" : "pill"}
                  onClick={() => handleFilterChange(opt.key)}
                  disabled={refreshing}
                >
                  {opt.label}
                </button>
              ))}
            </div>
            <input
              className="input"
              style={{ width: 210, minHeight: 34 }}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="搜索文件名 / 凭证 / ID"
              aria-label="搜索资料"
            />
            <button
              type="button"
              className="btn btn-sm btn-ghost"
              onClick={() => refreshList()}
              disabled={refreshing}
            >
              {refreshing ? "刷新中…" : "刷新"}
            </button>
          </div>
        </div>

        {loadError ? (
          <div className="notice notice-err" role="alert">
            无法加载资料库：{loadError}
          </div>
        ) : visibleAssets.length === 0 ? (
          <div className="empty-box">
            <p className="empty-box-title">当前条件下暂无资料</p>
            <span>可在上方上传备考文档，或切换授权筛选查看其它资料。</span>
          </div>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>文件与指纹</th>
                  <th>授权级别与销售资格</th>
                  <th>解析与缺页</th>
                  <th>凭证与有效期</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {visibleAssets.map((asset) => {
                  const rightsMeta = RIGHTS_META[asset.rights] ?? {
                    label: asset.rights,
                    tone: "muted" as const,
                  };
                  const parseMeta = PARSE_STATUS_META[asset.parse_status] ?? {
                    label: asset.parse_status,
                    tone: "muted" as const,
                  };
                  const sales = evaluateAssetSalesEligibility(asset);
                  const isExpanded = expandedAssetId === asset.asset_id;
                  const pageNumbers = Array.from({ length: asset.page_count }, (_, i) => i + 1);

                  return (
                    <Fragment key={asset.asset_id}>
                      <tr>
                        <td>
                          <div className="cell-title">{asset.filename}</div>
                          <div className="cell-meta tabular">
                            <span className="mono">{shortId(asset.asset_id)}</span> ·{" "}
                            {formatBytes(asset.size_bytes)} · sha256{" "}
                            <span className="mono">{shortId(asset.sha256, 10)}</span>
                          </div>
                        </td>
                        <td>
                          <div className="actions-row" style={{ gap: 6 }}>
                            <Badge tone={rightsMeta.tone}>{rightsMeta.label}</Badge>
                            {sales.allowed ? (
                              <Badge tone="ok">可装入销售版</Badge>
                            ) : (
                              <Badge tone="err">禁止销售</Badge>
                            )}
                          </div>
                          {!sales.allowed ? (
                            <div className="cell-meta">
                              原因：
                              {sales.issues
                                .map((issue) => RIGHTS_ISSUE_META[issue]?.label ?? issue)
                                .join("、")}
                            </div>
                          ) : null}
                        </td>
                        <td>
                          <div className="actions-row" style={{ gap: 6 }}>
                            <Badge tone={parseMeta.tone}>{parseMeta.label}</Badge>
                            <span className="small tabular">共 {asset.page_count} 页</span>
                          </div>
                          {asset.missing_pages.length > 0 ? (
                            <div className="cell-meta" style={{ color: "var(--warn)" }}>
                              缺页提示：第 {asset.missing_pages.join(", ")} 页文本不足（需 OCR）
                            </div>
                          ) : null}
                        </td>
                        <td>
                          <div>
                            {asset.evidence_key ? (
                              <span className="mono">{asset.evidence_key}</span>
                            ) : (
                              <span className="small" style={{ color: "var(--err)" }}>
                                未登记凭证
                              </span>
                            )}
                          </div>
                          <div className="cell-meta tabular">
                            到期：{formatDateShort(asset.expires_at)}
                          </div>
                        </td>
                        <td>
                          <button
                            type="button"
                            className={isExpanded ? "btn btn-sm btn-primary" : "btn btn-sm btn-ghost"}
                            onClick={() => togglePreview(asset)}
                            disabled={asset.page_count === 0}
                            aria-expanded={isExpanded}
                          >
                            {isExpanded ? "收起预览" : "逐页预览"}
                          </button>
                        </td>
                      </tr>

                      {isExpanded ? (
                        <tr className="drawer-row">
                          <td colSpan={5}>
                            <div className="page-preview-box">
                              <div className="section-head" style={{ marginBottom: 0 }}>
                                <div>
                                  <strong>来源页逐页预览 · {asset.filename}</strong>
                                  <div className="small tabular">
                                    共 {asset.page_count} 页 · 接口{" "}
                                    <code>
                                      GET /api/v1/assets/{shortId(asset.asset_id)}/pages/
                                      {activePageNo}
                                    </code>
                                  </div>
                                </div>
                                <div className="filter-pills" role="group" aria-label="页码选择">
                                  {pageNumbers.map((pageNo) => {
                                    const isMissing = asset.missing_pages.includes(pageNo);
                                    return (
                                      <button
                                        key={pageNo}
                                        type="button"
                                        className={
                                          activePageNo === pageNo ? "pill pill-active" : "pill"
                                        }
                                        onClick={() => fetchAssetPage(asset.asset_id, pageNo)}
                                      >
                                        第 {pageNo} 页{isMissing ? " ⚠" : ""}
                                      </button>
                                    );
                                  })}
                                </div>
                              </div>

                              {pageLoading ? (
                                <p className="hint">正在读取第 {activePageNo} 页文本…</p>
                              ) : pageError ? (
                                <div className="notice notice-err">{pageError}</div>
                              ) : activePreview ? (
                                <>
                                  <div className="actions-row">
                                    <Badge tone={activePreview.is_missing ? "warn" : "ok"}>
                                      {activePreview.is_missing
                                        ? "缺失页（正文不足，建议补做 OCR）"
                                        : "正文可用"}
                                    </Badge>
                                    <span className="small tabular">
                                      字符数：{activePreview.char_count}（预览最多展示前 800 字）
                                    </span>
                                  </div>
                                  <pre className="page-text">
                                    {activePreview.text || "（本页未提取到可读文本）"}
                                  </pre>
                                </>
                              ) : (
                                <p className="hint">点击页码查看来源文本。</p>
                              )}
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
