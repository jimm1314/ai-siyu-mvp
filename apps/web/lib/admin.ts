// 审核工作台（运营端）的服务端取数：只用本地演示 operator 令牌读，写操作由浏览器走 /review-gateway 代理。
const API_BASE = process.env.API_BASE_URL ?? "http://localhost:8000";
const OPERATOR_TOKEN = process.env.API_TOKEN ?? "local-demo-operator-token";

export type ApiFailure = { ok: false; status: number; code: string; message: string };
export type ApiSuccess<T> = { ok: true; status: number; data: T };
export type ApiResult<T> = ApiSuccess<T> | ApiFailure;

export type DraftSummary = {
  draft_id: string;
  run_id: string;
  product_version_id: string;
  revision: number;
  status: string;
  approved_revision: number | null;
  title: string;
  warnings: string[];
  created_at: string | null;
};

export type Slide = { index: number; heading: string; text: string };

export type Claim = { page?: number; text?: string; source_id?: string };

export type DraftContent = {
  titles?: string[];
  body?: string;
  slides?: Slide[];
  tags?: string[];
  claims?: Claim[];
  review?: { decision?: string; findings?: unknown[] };
};

export type DraftDetail = {
  draft_id: string;
  run_id: string;
  product_version_id: string;
  revision: number;
  status: string;
  approved_revision: number | null;
  content_hash: string;
  warnings: string[];
  content: DraftContent;
  created_at: string | null;
};

type ProductRow = { product_id: string; title: string; status: string; version: number };

export type VersionInfo = {
  product_version_id: string;
  product_id: string;
  revision: number;
  price_fen: number;
  currency: string;
  status: string;
};

export type CatalogEntry = {
  productTitle: string;
  productId: string;
  versionRevision: number;
  versionStatus: string;
  priceFen: number;
  currency: string;
};

export type PublicationDetail = {
  publication_id: string;
  status: string;
  draft_id: string;
  draft_revision: number;
  product_version_id: string;
  channel: string;
  account_alias: string;
  package_key: string | null;
  package_sha256: string | null;
  manifest: { files?: Record<string, string>; [key: string]: unknown } | null;
  artifact_url: string | null;
  receipt: string | null;
  submitted_at: string | null;
  confirmed_at: string | null;
  version: number;
  created_at: string | null;
};

export type MetricsWindow = {
  window: string;
  visitors: number;
  orders: number;
  only_test_data: boolean;
  real_sources: string[];
  test_rows_excluded: number;
};

export type MetricsSummary = { work_id: string; windows: MetricsWindow[] };

/** 服务端 GET 后端接口；失败时返回错误码与说明，不吞异常。 */
export async function adminGet<T>(path: string): Promise<ApiResult<T>> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      headers: { Authorization: `Bearer ${OPERATOR_TOKEN}` },
      cache: "no-store",
    });
  } catch {
    return { ok: false, status: 503, code: "dependency_unavailable", message: "无法连接后端服务" };
  }

  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (!response.ok) {
    const error = (payload as { error?: { code?: string; message?: string } } | null)?.error;
    return {
      ok: false,
      status: response.status,
      code: error?.code ?? "http_error",
      message: error?.message ?? `后端返回 HTTP ${response.status}`,
    };
  }
  return { ok: true, status: response.status, data: payload as T };
}

export async function loadDrafts(): Promise<ApiResult<{ items: DraftSummary[] }>> {
  return adminGet<{ items: DraftSummary[] }>("/api/v1/drafts");
}

export async function loadDraft(draftId: string): Promise<ApiResult<DraftDetail>> {
  return adminGet<DraftDetail>(`/api/v1/drafts/${encodeURIComponent(draftId)}`);
}

export async function loadPublication(publicationId: string): Promise<ApiResult<PublicationDetail>> {
  return adminGet<PublicationDetail>(
    `/api/v1/publications/${encodeURIComponent(publicationId)}`,
  );
}

export async function loadMetricsSummary(workId: string): Promise<ApiResult<MetricsSummary>> {
  return adminGet<MetricsSummary>(
    `/api/v1/metrics/summary?work_id=${encodeURIComponent(workId)}`,
  );
}

/** 商品与版本目录：按 product_version_id 建立索引，用于在草稿页显示商品标题与版本。 */
export async function loadCatalog(): Promise<Map<string, CatalogEntry>> {
  const catalog = new Map<string, CatalogEntry>();
  const products = await adminGet<{ items: ProductRow[] }>("/api/v1/products");
  if (!products.ok) {
    return catalog;
  }
  for (const product of products.data.items) {
    const versions = await adminGet<{ items: VersionInfo[] }>(
      `/api/v1/products/${encodeURIComponent(product.product_id)}/versions`,
    );
    if (!versions.ok) {
      continue;
    }
    for (const version of versions.data.items) {
      catalog.set(version.product_version_id, {
        productTitle: product.title,
        productId: product.product_id,
        versionRevision: version.revision,
        versionStatus: version.status,
        priceFen: version.price_fen,
        currency: version.currency,
      });
    }
  }
  return catalog;
}
