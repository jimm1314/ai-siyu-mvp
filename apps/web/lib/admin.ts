// 运营管理台服务端取数：仅在 Server Component 侧使用本地演示令牌读取，写操作全部走浏览器 /review-gateway。
import type { DemoRole } from "./format";

const API_BASE = process.env.API_BASE_URL ?? "http://localhost:8000";

const SERVER_ROLE_TOKENS: Record<DemoRole, string> = {
  operator: process.env.API_TOKEN ?? "local-demo-operator-token",
  reviewer: process.env.API_TOKEN_REVIEWER ?? "local-demo-reviewer-token",
  support: process.env.API_TOKEN_SUPPORT ?? "local-demo-support-token",
  finance: process.env.API_TOKEN_FINANCE ?? "local-demo-finance-token",
  admin: process.env.API_TOKEN_ADMIN ?? "local-demo-admin-token",
};

export type ApiFailure = {
  ok: false;
  status: number;
  code: string;
  message: string;
  details?: Record<string, unknown>;
  traceId?: string | null;
};
export type ApiSuccess<T> = { ok: true; status: number; data: T };
export type ApiResult<T> = ApiSuccess<T> | ApiFailure;

export type AssetSummary = {
  asset_id: string;
  filename: string;
  sha256: string;
  object_key: string;
  size_bytes: number;
  rights: string;
  expires_at: string | null;
  evidence_key: string | null;
  parse_status: string;
  page_count: number;
  missing_pages: number[];
  version: number;
  deduplicated?: boolean;
};

export type AssetPagePreview = {
  asset_id: string;
  page_no: number;
  is_missing: boolean;
  char_count: number;
  text: string;
};

export type ProductRow = {
  product_id: string;
  title: string;
  status: string;
  version: number;
};

export type VersionInfo = {
  product_version_id: string;
  product_id: string;
  revision: number;
  price_fen: number;
  currency: string;
  file_hash?: string;
  status: string;
  delivery_object_key?: string | null;
  delivery_sha256?: string | null;
  created_at?: string | null;
};

export type ProductWithVersions = ProductRow & {
  versions: VersionInfo[];
};

export type VersionPreview = {
  product: { product_id: string; title: string; status: string };
  version: VersionInfo;
  sources: {
    asset_id: string;
    filename: string;
    sha256: string;
    rights: string;
    expires_at: string | null;
    evidence_key: string | null;
    parse_status: string;
    pages: {
      page_no: number;
      is_missing: boolean;
      char_count: number;
      text: string;
    }[];
  }[];
  missing_pages: { asset_id: string; pages: number[] }[];
};

export type CatalogEntry = {
  productTitle: string;
  productId: string;
  versionRevision: number;
  versionStatus: string;
  priceFen: number;
  currency: string;
};

export type RunError = {
  code: string;
  message: string;
  recoverable: boolean;
};

export type RunSummary = {
  run_id: string;
  status: string;
  current_step: string | null;
  draft_id: string | null;
  product_version_id: string;
  audience: string;
  channel: string;
  mode: string;
  cost_fen: number;
  budget_fen: number;
  trace_id: string;
  created_at: string | null;
  updated_at: string | null;
  error: RunError | null;
  deduplicated?: boolean;
};

export type RunStep = {
  name: string;
  attempt: number;
  status: string;
  prompt_version: string | null;
  model: string | null;
  cost_fen: number;
  error_code: string | null;
  output_hash: string | null;
};

export type RunDetail = RunSummary & {
  attempt_count: number;
  steps: RunStep[];
};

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
  manifest: { files?: Record<string, string>; renderer?: string; [key: string]: unknown } | null;
  artifact_url: string | null;
  receipt: string | null;
  submitted_at: string | null;
  confirmed_at: string | null;
  version: number;
  created_at: string | null;
};

export type OrderSummary = {
  order_id: string;
  external_order_id: string;
  channel: string;
  merchant_id: string;
  status: string;
  delivery_status: string;
  amount_fen: number;
  currency: string;
  product_version_id: string;
  buyer_id: string;
  entitlement_count: number;
  active_entitlement_count: number;
  created_at: string | null;
};

export type OrderDetail = {
  order_id: string;
  status: string;
  delivery_status: string;
  amount_fen: number;
  currency: string;
  product_version_id: string;
  buyer_id: string;
  external_order_id: string;
  channel: string;
  merchant_id: string;
  order_items: {
    order_item_id: string;
    product_version_id: string;
    price_fen: number;
    currency: string;
    quantity: number;
  }[];
  entitlements: {
    entitlement_id: string;
    order_item_id: string;
    product_version_id: string;
    type: string;
    status: string;
    revoked_at: string | null;
  }[];
  deliveries: {
    delivery_id: string;
    entitlement_id: string;
    status: string;
    attempt: number;
    sha256: string | null;
    error: string | null;
    created_at: string | null;
  }[];
};

export type UserRow = {
  user_id: string;
  email: string;
  display_name: string;
  role: DemoRole;
  status: string;
  version: number;
};

export type AuditLogRow = {
  id: string;
  actor_id: string | null;
  action: string;
  object_type: string;
  object_id: string;
  before_state: Record<string, unknown>;
  after_state: Record<string, unknown>;
  trace_id: string | null;
  created_at: string;
};

export type MeUser = {
  user_id: string;
  workspace_id: string;
  email: string;
  display_name: string;
  role: DemoRole;
  permissions: string[];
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
export async function adminGet<T>(path: string, role: DemoRole = "operator"): Promise<ApiResult<T>> {
  const token = SERVER_ROLE_TOKENS[role];
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
    });
  } catch {
    return {
      ok: false,
      status: 503,
      code: "dependency_unavailable",
      message: "无法连接后端服务",
    };
  }

  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (!response.ok) {
    const body = payload as {
      error?: { code?: string; message?: string; details?: Record<string, unknown>; trace_id?: string };
      trace_id?: string;
    } | null;
    const error = body?.error;
    return {
      ok: false,
      status: response.status,
      code: error?.code ?? "http_error",
      message: error?.message ?? `后端返回 HTTP ${response.status}`,
      details: error?.details,
      traceId: error?.trace_id ?? body?.trace_id ?? response.headers.get("x-trace-id"),
    };
  }
  return { ok: true, status: response.status, data: payload as T };
}

export async function loadAssets(rights?: string): Promise<ApiResult<{ items: AssetSummary[] }>> {
  const query = rights ? `?rights=${encodeURIComponent(rights)}` : "";
  return adminGet<{ items: AssetSummary[] }>(`/api/v1/assets${query}`);
}

export async function loadProducts(): Promise<ApiResult<{ items: ProductRow[] }>> {
  return adminGet<{ items: ProductRow[] }>("/api/v1/products");
}

export async function loadProductsWithVersions(): Promise<ApiResult<ProductWithVersions[]>> {
  const products = await loadProducts();
  if (!products.ok) {
    return products;
  }
  const enriched = await Promise.all(
    products.data.items.map(async (product): Promise<ProductWithVersions> => {
      const versions = await adminGet<{ items: VersionInfo[] }>(
        `/api/v1/products/${encodeURIComponent(product.product_id)}/versions`,
      );
      return {
        ...product,
        versions: versions.ok ? versions.data.items : [],
      };
    }),
  );
  return { ok: true, status: 200, data: enriched };
}

export async function loadRuns(params?: {
  status?: string;
  limit?: number;
}): Promise<ApiResult<{ items: RunSummary[] }>> {
  const qs = new URLSearchParams();
  if (params?.status) {
    qs.set("status", params.status);
  }
  if (params?.limit) {
    qs.set("limit", String(params.limit));
  }
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return adminGet<{ items: RunSummary[] }>(`/api/v1/runs${suffix}`);
}

export async function loadDrafts(): Promise<ApiResult<{ items: DraftSummary[] }>> {
  return adminGet<{ items: DraftSummary[] }>("/api/v1/drafts");
}

export async function loadDraft(draftId: string): Promise<ApiResult<DraftDetail>> {
  return adminGet<DraftDetail>(`/api/v1/drafts/${encodeURIComponent(draftId)}`);
}

export async function loadPublications(params?: {
  draftId?: string;
  status?: string;
  limit?: number;
}): Promise<ApiResult<{ items: PublicationDetail[] }>> {
  const qs = new URLSearchParams();
  if (params?.draftId) {
    qs.set("draft_id", params.draftId);
  }
  if (params?.status) {
    qs.set("status", params.status);
  }
  if (params?.limit) {
    qs.set("limit", String(params.limit));
  }
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return adminGet<{ items: PublicationDetail[] }>(`/api/v1/publications${suffix}`);
}

export async function loadPublication(publicationId: string): Promise<ApiResult<PublicationDetail>> {
  return adminGet<PublicationDetail>(
    `/api/v1/publications/${encodeURIComponent(publicationId)}`,
  );
}

export async function loadOrders(params?: {
  status?: string;
  q?: string;
  limit?: number;
  role?: DemoRole;
}): Promise<ApiResult<{ items: OrderSummary[] }>> {
  const qs = new URLSearchParams();
  if (params?.status) {
    qs.set("status", params.status);
  }
  if (params?.q) {
    qs.set("q", params.q);
  }
  if (params?.limit) {
    qs.set("limit", String(params.limit));
  }
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return adminGet<{ items: OrderSummary[] }>(
    `/api/v1/orders${suffix}`,
    params?.role ?? "operator",
  );
}

export async function loadMetricsSummary(workId: string): Promise<ApiResult<MetricsSummary>> {
  return adminGet<MetricsSummary>(
    `/api/v1/metrics/summary?work_id=${encodeURIComponent(workId)}`,
  );
}

/** 商品与版本目录：按 product_version_id 建立索引，用于在草稿/任务/订单页显示商品标题与版本。 */
export async function loadCatalog(): Promise<Map<string, CatalogEntry>> {
  const catalog = new Map<string, CatalogEntry>();
  const products = await loadProductsWithVersions();
  if (!products.ok) {
    return catalog;
  }
  for (const product of products.data) {
    for (const version of product.versions) {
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

export function catalogToRecord(catalog: Map<string, CatalogEntry>): Record<string, CatalogEntry> {
  return Object.fromEntries(catalog.entries());
}
