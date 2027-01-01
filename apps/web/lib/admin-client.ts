// 运营管理台浏览器端调用：只访问同源 /review-gateway/*，由服务端代理注入角色令牌。
import type { DemoRole } from "./format";

export type AdminRole = DemoRole;

export type CallFailure = {
  ok: false;
  status: number;
  code: string;
  message: string;
  details?: Record<string, unknown>;
  traceId?: string | null;
};

export type CallResult<T> = { ok: true; status: number; data: T } | CallFailure;

type CallOptions = {
  method?: "GET" | "POST" | "PATCH";
  body?: unknown;
  formData?: FormData;
};

function makeIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `idem-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

/** 通过同源代理调用后端：带角色头与 Idempotency-Key，支持 JSON 与 multipart/form-data。 */
export async function callAdmin<T>(
  path: string,
  role: AdminRole,
  options: CallOptions = {},
): Promise<CallResult<T>> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = { "x-demo-role": role };
  let requestBody: BodyInit | undefined;

  if (options.formData !== undefined) {
    requestBody = options.formData;
  } else if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    requestBody = JSON.stringify(options.body);
  }

  if (method === "POST" || method === "PATCH") {
    headers["Idempotency-Key"] = makeIdempotencyKey();
  }

  const normalizedPath = path.replace(/^\/+/, "");
  let response: Response;
  try {
    response = await fetch(`/review-gateway/${normalizedPath}`, {
      method,
      headers,
      body: requestBody,
      cache: "no-store",
    });
  } catch {
    return {
      ok: false,
      status: 503,
      code: "network_error",
      message: "无法连接管理端代理，请确认 web 服务已启动",
    };
  }

  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (!response.ok) {
    const envelope = payload as {
      error?: {
        code?: string;
        message?: string;
        details?: Record<string, unknown>;
        trace_id?: string;
      };
      trace_id?: string;
    } | null;
    const error = envelope?.error;
    return {
      ok: false,
      status: response.status,
      code: error?.code ?? "http_error",
      message: error?.message ?? `请求失败（HTTP ${response.status}）`,
      details: error?.details,
      traceId: error?.trace_id ?? envelope?.trace_id ?? response.headers.get("x-trace-id"),
    };
  }

  return { ok: true, status: response.status, data: payload as T };
}
