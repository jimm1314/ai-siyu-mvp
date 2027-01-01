// 买家测试页的服务端代理：浏览器只访问同源 /gateway/*，由这里注入演示令牌转发给 FastAPI。
// 放在 /gateway 而不是 /api，是因为 next.config.ts 的 /api/* 重写会抢先匹配动态路由。
// 只放行买家流程需要的接口；其它路径一律 404，避免把管理类接口暴露到浏览器。
import type { NextRequest } from "next/server";

const API_BASE = process.env.API_BASE_URL ?? "http://localhost:8000";
const APP_ENV = (process.env.NEXT_PUBLIC_APP_ENV ?? "local").toLowerCase();
const LOCAL_GATEWAY_ENABLED = APP_ENV === "local" || APP_ENV === "test";
const API_TOKEN = process.env.API_TOKEN ?? "local-demo-operator-token";
const ALLOWED: RegExp[] = [
  /^api\/v1\/products$/,
  /^api\/v1\/products\/[0-9a-fA-F-]+\/versions$/,
  /^api\/v1\/test\/orders$/,
  /^api\/v1\/test\/payments$/,
  /^api\/v1\/orders\/[0-9a-fA-F-]+$/,
  /^api\/v1\/orders\/[0-9a-fA-F-]+\/deliveries$/,
  /^api\/v1\/entitlements\/[0-9a-fA-F-]+\/download$/,
];

type RouteContext = { params: Promise<{ path: string[] }> };

async function forward(request: NextRequest, segments: string[]): Promise<Response> {
  if (!LOCAL_GATEWAY_ENABLED) {
    return Response.json(
      { error: { code: "not_found", message: "测试买家代理仅在本地模拟环境启用" } },
      { status: 404 },
    );
  }
  const target = segments.join("/");
  if (!ALLOWED.some((pattern) => pattern.test(target))) {
    return Response.json(
      { error: { code: "not_found", message: "该接口未向买家测试页开放" } },
      { status: 404 },
    );
  }

  const search = new URL(request.url).search;
  const headers: Record<string, string> = { Authorization: `Bearer ${API_TOKEN}` };
  const traceId = request.headers.get("x-trace-id");
  if (traceId) {
    headers["X-Trace-Id"] = traceId;
  }
  const idempotencyKey = request.headers.get("idempotency-key");
  if (idempotencyKey) {
    headers["Idempotency-Key"] = idempotencyKey;
  }

  let body: string | undefined;
  if (request.method !== "GET" && request.method !== "HEAD") {
    const contentType = request.headers.get("content-type");
    if (contentType) {
      headers["Content-Type"] = contentType;
    }
    body = await request.text();
  }

  let upstream: Response;
  try {
    upstream = await fetch(`${API_BASE}/${target}${search}`, {
      method: request.method,
      headers,
      body,
      cache: "no-store",
    });
  } catch {
    return Response.json(
      { error: { code: "dependency_unavailable", message: "无法连接后端服务" } },
      { status: 503 },
    );
  }

  const responseHeaders = new Headers();
  const contentType = upstream.headers.get("content-type");
  if (contentType) {
    responseHeaders.set("Content-Type", contentType);
  }
  const disposition = upstream.headers.get("content-disposition");
  if (disposition) {
    responseHeaders.set("Content-Disposition", disposition);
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
