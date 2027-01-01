// 审核工作台（运营端）的服务端代理：浏览器只访问同源 /review-gateway/*，
// 由这里按 x-demo-role 注入对应角色的本地演示令牌转发 FastAPI。
// 放在 /review-gateway 而不是 /api：next.config.ts 的 /api/* 重写会抢先匹配动态路由。
// 只放行审核台需要的接口；其它路径一律 404，避免把任意管理接口暴露到浏览器。
import type { NextRequest } from "next/server";

const API_BASE = process.env.API_BASE_URL ?? "http://localhost:8000";
const APP_ENV = (process.env.NEXT_PUBLIC_APP_ENV ?? "local").toLowerCase();
const ROLE_SWITCH_ENABLED = APP_ENV === "local" || APP_ENV === "test";

const ROLE_TOKENS: Record<string, string> = {
  operator: process.env.API_TOKEN ?? "local-demo-operator-token",
  reviewer: process.env.API_TOKEN_REVIEWER ?? "local-demo-reviewer-token",
};

const UUID = "[0-9a-fA-F-]+";
const ALLOWED: { method: string; pattern: RegExp }[] = [
  { method: "GET", pattern: /^api\/v1\/me$/ },
  { method: "GET", pattern: /^api\/v1\/products$/ },
  { method: "GET", pattern: new RegExp(`^api/v1/products/${UUID}/versions$`) },
  { method: "GET", pattern: /^api\/v1\/drafts$/ },
  { method: "GET", pattern: new RegExp(`^api/v1/drafts/${UUID}$`) },
  { method: "POST", pattern: new RegExp(`^api/v1/drafts/${UUID}/review$`) },
  { method: "POST", pattern: new RegExp(`^api/v1/drafts/${UUID}/revise$`) },
  { method: "GET", pattern: new RegExp(`^api/v1/publications/${UUID}$`) },
  { method: "POST", pattern: /^api\/v1\/publications\/prepare$/ },
  { method: "POST", pattern: new RegExp(`^api/v1/publications/${UUID}/confirm$`) },
  { method: "POST", pattern: /^api\/v1\/metrics$/ },
  { method: "GET", pattern: /^api\/v1\/metrics\/summary$/ },
];

type RouteContext = { params: Promise<{ path: string[] }> };

function fail(status: number, code: string, message: string): Response {
  return Response.json({ error: { code, message } }, { status });
}

async function forward(request: NextRequest, segments: string[]): Promise<Response> {
  if (!ROLE_SWITCH_ENABLED) {
    return fail(404, "not_found", "演示审核代理仅在本地模拟环境启用");
  }
  const target = segments.join("/");
  const method = request.method.toUpperCase();
  const allowed = ALLOWED.some((rule) => rule.method === method && rule.pattern.test(target));
  if (!allowed) {
    return fail(404, "not_found", "该接口未向审核工作台开放");
  }

  // 角色切换仅在本地演示环境生效；其它环境固定使用默认令牌，忽略浏览器传来的角色头。
  const requested = ROLE_SWITCH_ENABLED ? (request.headers.get("x-demo-role") ?? "operator") : "operator";
  const token = ROLE_TOKENS[requested];
  if (!token) {
    return fail(400, "validation_failed", "未知的演示角色");
  }

  const search = new URL(request.url).search;
  const headers: Record<string, string> = { Authorization: `Bearer ${token}` };
  const traceId = request.headers.get("x-trace-id");
  if (traceId) {
    headers["X-Trace-Id"] = traceId;
  }
  const idempotencyKey = request.headers.get("idempotency-key");
  if (idempotencyKey) {
    headers["Idempotency-Key"] = idempotencyKey;
  }

  let body: string | undefined;
  if (method !== "GET" && method !== "HEAD") {
    const contentType = request.headers.get("content-type");
    if (contentType) {
      headers["Content-Type"] = contentType;
    }
    body = await request.text();
  }

  let upstream: Response;
  try {
    upstream = await fetch(`${API_BASE}/${target}${search}`, {
      method,
      headers,
      body,
      cache: "no-store",
    });
  } catch {
    return fail(503, "dependency_unavailable", "无法连接后端服务");
  }

  const responseHeaders = new Headers();
  const contentType = upstream.headers.get("content-type");
  if (contentType) {
    responseHeaders.set("Content-Type", contentType);
  }
  const upstreamTrace = upstream.headers.get("x-trace-id");
  if (upstreamTrace) {
    responseHeaders.set("X-Trace-Id", upstreamTrace);
  }
  return new Response(await upstream.arrayBuffer(), {
    status: upstream.status,
    headers: responseHeaders,
  });
}

export async function GET(request: NextRequest, context: RouteContext): Promise<Response> {
  const { path } = await context.params;
  return forward(request, path);
}

export async function POST(request: NextRequest, context: RouteContext): Promise<Response> {
  const { path } = await context.params;
  return forward(request, path);
}
