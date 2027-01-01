// 运营管理台的服务端同源代理：浏览器只访问 /review-gateway/*，
// 由这里按 x-demo-role 注入对应角色的本地演示令牌转发 FastAPI。
// 放在 /review-gateway 而不是 /api：next.config.ts 的 /api/* 重写会抢先匹配动态路由。
// 仅在 NEXT_PUBLIC_APP_ENV=local|test 生效；非本地环境一律返回 404。
import type { NextRequest } from "next/server";

const API_BASE = process.env.API_BASE_URL ?? "http://localhost:8000";
const APP_ENV = (process.env.NEXT_PUBLIC_APP_ENV ?? "local").toLowerCase();
const ROLE_SWITCH_ENABLED = APP_ENV === "local" || APP_ENV === "test";

const ROLE_TOKENS: Record<string, string> = {
  operator: process.env.API_TOKEN ?? "local-demo-operator-token",
  reviewer: process.env.API_TOKEN_REVIEWER ?? "local-demo-reviewer-token",
  support: process.env.API_TOKEN_SUPPORT ?? "local-demo-support-token",
  finance: process.env.API_TOKEN_FINANCE ?? "local-demo-finance-token",
  admin: process.env.API_TOKEN_ADMIN ?? "local-demo-admin-token",
};

const UUID = "[0-9a-fA-F-]+";
const ALLOWED: { method: string; pattern: RegExp }[] = [
  // 健康与身份、用户与审计
  { method: "GET", pattern: /^health\/ready$/ },
  { method: "GET", pattern: /^api\/v1\/me$/ },
  { method: "GET", pattern: /^api\/v1\/users$/ },
  { method: "PATCH", pattern: new RegExp(`^api/v1/users/${UUID}/role$`) },
  { method: "GET", pattern: /^api\/v1\/audit-logs$/ },

  // 资料库与逐页预览
  { method: "GET", pattern: /^api\/v1\/assets$/ },
  { method: "POST", pattern: /^api\/v1\/assets$/ },
  { method: "GET", pattern: new RegExp(`^api/v1/assets/${UUID}$`) },
  { method: "GET", pattern: new RegExp(`^api/v1/assets/${UUID}/pages/[1-9][0-9]*$`) },

  // 商品与商品版本
  { method: "GET", pattern: /^api\/v1\/products$/ },
  { method: "POST", pattern: /^api\/v1\/products$/ },
  { method: "GET", pattern: new RegExp(`^api/v1/products/${UUID}/versions$`) },
  { method: "POST", pattern: new RegExp(`^api/v1/products/${UUID}/versions$`) },
  { method: "POST", pattern: new RegExp(`^api/v1/products/${UUID}/versions/${UUID}/lock$`) },
  { method: "GET", pattern: new RegExp(`^api/v1/products/${UUID}/versions/${UUID}/preview$`) },

  // 生成任务
  { method: "GET", pattern: /^api\/v1\/runs$/ },
  { method: "POST", pattern: /^api\/v1\/runs$/ },
  { method: "GET", pattern: new RegExp(`^api/v1/runs/${UUID}$`) },
  { method: "GET", pattern: new RegExp(`^api/v1/runs/${UUID}/draft$`) },

  // 草稿审核与发布包/中文图卡
  { method: "GET", pattern: /^api\/v1\/drafts$/ },
  { method: "GET", pattern: new RegExp(`^api/v1/drafts/${UUID}$`) },
  { method: "POST", pattern: new RegExp(`^api/v1/drafts/${UUID}/review$`) },
  { method: "POST", pattern: new RegExp(`^api/v1/drafts/${UUID}/revise$`) },
  { method: "GET", pattern: /^api\/v1\/publications$/ },
  { method: "POST", pattern: /^api\/v1\/publications\/prepare$/ },
  { method: "GET", pattern: new RegExp(`^api/v1/publications/${UUID}$`) },
  { method: "POST", pattern: new RegExp(`^api/v1/publications/${UUID}/confirm$`) },
  { method: "GET", pattern: new RegExp(`^api/v1/publications/${UUID}/package$`) },
  { method: "GET", pattern: new RegExp(`^api/v1/publications/${UUID}/cards/[1-4]$`) },

  // 订单与售后
  { method: "GET", pattern: /^api\/v1\/orders$/ },
  { method: "GET", pattern: new RegExp(`^api/v1/orders/${UUID}$`) },
  { method: "POST", pattern: new RegExp(`^api/v1/orders/${UUID}/deliveries$`) },
  { method: "POST", pattern: new RegExp(`^api/v1/orders/${UUID}/refund$`) },

  // 转化复盘指标
  { method: "POST", pattern: /^api\/v1\/metrics$/ },
  { method: "GET", pattern: /^api\/v1\/metrics\/summary$/ },
];

type RouteContext = { params: Promise<{ path: string[] }> };

function fail(status: number, code: string, message: string): Response {
  return Response.json({ error: { code, message } }, { status });
}

async function forward(request: NextRequest, segments: string[]): Promise<Response> {
  if (!ROLE_SWITCH_ENABLED) {
    return fail(404, "not_found", "演示管理台代理仅在本地模拟环境启用");
  }
  const target = segments.join("/");
  const method = request.method.toUpperCase();
  const allowed = ALLOWED.some((rule) => rule.method === method && rule.pattern.test(target));
  if (!allowed) {
    return fail(404, "not_found", "该接口未向运营管理台开放");
  }

  // 角色切换仅在本地演示环境生效；令牌始终在服务端注入，不下发浏览器。
  const requested = (request.headers.get("x-demo-role") ?? "operator").toLowerCase();
  const token = ROLE_TOKENS[requested];
  if (!token) {
    return fail(400, "validation_failed", "未知的演示角色");
  }

  const search = new URL(request.url).search;
  const headers: Record<string, string> = {};
  if (!target.startsWith("health/")) {
    headers.Authorization = `Bearer ${token}`;
  }
  const traceId = request.headers.get("x-trace-id");
  if (traceId) {
    headers["X-Trace-Id"] = traceId;
  }
  const idempotencyKey = request.headers.get("idempotency-key");
  if (idempotencyKey) {
    headers["Idempotency-Key"] = idempotencyKey;
  }

  let body: ArrayBuffer | undefined;
  if (method !== "GET" && method !== "HEAD") {
    const contentType = request.headers.get("content-type");
    if (contentType) {
      headers["Content-Type"] = contentType;
    }
    const raw = await request.arrayBuffer();
    if (raw.byteLength > 0) {
      body = raw;
    }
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
  const passHeaders = ["content-type", "content-disposition", "x-trace-id", "cache-control"];
  for (const name of passHeaders) {
    const value = upstream.headers.get(name);
    if (value) {
      responseHeaders.set(name, value);
    }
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

export async function PATCH(request: NextRequest, context: RouteContext): Promise<Response> {
  const { path } = await context.params;
  return forward(request, path);
}
