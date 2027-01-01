// 审核工作台（运营端）浏览器端调用：只访问同源 /review-gateway/*，由服务端代理注入角色令牌。
export type AdminRole = "operator" | "reviewer";

export type CallResult<T> =
  | { ok: true; status: number; data: T }
  | { ok: false; status: number; code: string; message: string };

type CallOptions = { method?: "GET" | "POST"; body?: unknown };

/** 通过同源代理调用后端：带角色头与 Idempotency-Key，失败返回错误码与说明。 */
export async function callAdmin<T>(
  path: string,
  role: AdminRole,
  options: CallOptions = {},
): Promise<CallResult<T>> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = { "x-demo-role": role };
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  if (method === "POST") {
    headers["Idempotency-Key"] = crypto.randomUUID();
  }

  let response: Response;
  try {
    response = await fetch(`/review-gateway/${path}`, {
      method,
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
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
    const error = (payload as { error?: { code?: string; message?: string } } | null)?.error;
    return {
      ok: false,
      status: response.status,
      code: error?.code ?? "http_error",
      message: error?.message ?? `请求失败（HTTP ${response.status}）`,
    };
  }
  return { ok: true, status: response.status, data: payload as T };
}
