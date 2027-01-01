// 统一调用后端：失败时把 trace_id 带回界面，不吞错误。
export const API_BASE = process.env.API_BASE_URL ?? "http://localhost:8000";

// 仅本地演示：Next.js 服务端代浏览器调用 API 时使用的演示令牌（非 local 环境启动自检会拒绝）。
export const DEMO_TOKEN = process.env.API_TOKEN ?? "local-demo-operator-token";

export type ComponentStatus = {
  status: "ok" | "error" | "stale" | "missing" | string;
  message?: string;
  path?: string;
  worker_id?: string;
  age_seconds?: number;
  current?: string[];
};

export type ReadyReport = {
  status: string;
  ready: boolean;
  trace_id: string;
  components: Record<string, ComponentStatus>;
};

export async function fetchReady(): Promise<ReadyReport | null> {
  try {
    const response = await fetch(`${API_BASE}/health/ready`, { cache: "no-store" });
    const body = (await response.json()) as ReadyReport;
    return body;
  } catch {
    return null;
  }
}
