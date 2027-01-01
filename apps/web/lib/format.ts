// 全局格式化工具、状态字典与权限矩阵定义（Server / Client 共用）

export type Tone = "ok" | "warn" | "err" | "info" | "muted" | "accent";

export type DemoRole = "operator" | "reviewer" | "support" | "finance" | "admin";

export function formatTime(value: string | null | undefined): string {
  if (!value) {
    return "—";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return date.toLocaleString("zh-CN", {
    timeZone: "Asia/Shanghai",
    hour12: false,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function formatDateShort(value: string | null | undefined): string {
  if (!value) {
    return "长期有效";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return date.toLocaleDateString("zh-CN", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  });
}

export function formatPrice(fen: number, currency = "CNY"): string {
  const symbol = currency === "CNY" ? "¥" : `${currency} `;
  return `${symbol}${(fen / 100).toFixed(2)}`;
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) {
    return "—";
  }
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function shortId(id: string | null | undefined, length = 8): string {
  if (!id) {
    return "—";
  }
  return id.length > length ? id.slice(0, length) : id;
}

export function isExpiredIso(expiresAt: string | null | undefined): boolean {
  if (!expiresAt) {
    return false;
  }
  const time = new Date(expiresAt).getTime();
  return !Number.isNaN(time) && time <= Date.now();
}

export function evaluateAssetSalesEligibility(asset: {
  rights: string;
  evidence_key: string | null;
  expires_at: string | null;
}): { allowed: boolean; issues: string[] } {
  const issues: string[] = [];
  if (asset.rights !== "display_and_sales") {
    issues.push("sales_not_granted");
  }
  if (isExpiredIso(asset.expires_at)) {
    issues.push("rights_expired");
  }
  if (!asset.evidence_key || !asset.evidence_key.trim()) {
    issues.push("evidence_missing");
  }
  return { allowed: issues.length === 0, issues };
}

export const RIGHTS_META: Record<string, { label: string; desc: string; tone: Tone }> = {
  display_and_sales: {
    label: "展示 + 销售",
    desc: "可用于推广展示及装入商品版本对外销售（需有效授权凭证且未到期）",
    tone: "ok",
  },
  display_only: {
    label: "仅展示",
    desc: "仅允许用于内容预览/说明，禁止装入销售商品版本",
    tone: "warn",
  },
  reference_only: {
    label: "仅限参考",
    desc: "仅内部整理参考，禁止对外展示或销售",
    tone: "muted",
  },
};

export const RIGHTS_ISSUE_META: Record<string, { label: string; detail: string }> = {
  sales_not_granted: {
    label: "无销售授权",
    detail: "当前授权级别不是 display_and_sales，禁止自动提权",
  },
  rights_expired: {
    label: "授权已到期",
    detail: "授权有效期已过，需补充续期授权后重新上传",
  },
  evidence_missing: {
    label: "缺少授权凭证",
    detail: "未填写 evidence_key（授权合同/声明编号），无法通过销售核验",
  },
};

export const PARSE_STATUS_META: Record<string, { label: string; tone: Tone }> = {
  parsed: { label: "解析完成", tone: "ok" },
  needs_ocr: { label: "含缺页 · 需 OCR", tone: "warn" },
};

export const VERSION_STATUS_META: Record<string, { label: string; tone: Tone }> = {
  draft: { label: "草稿未锁", tone: "warn" },
  locked: { label: "已锁定 · 可售", tone: "ok" },
  blocked: { label: "已拦截", tone: "err" },
};

export const RUN_STATUS_META: Record<string, { label: string; tone: Tone }> = {
  queued: { label: "排队中", tone: "info" },
  running: { label: "运行中", tone: "accent" },
  succeeded: { label: "已完成", tone: "ok" },
  failed: { label: "失败", tone: "err" },
  blocked: { label: "已拦截", tone: "warn" },
};

export const DRAFT_STATUS_META: Record<string, { label: string; tone: Tone }> = {
  draft: { label: "待审", tone: "warn" },
  approved: { label: "已通过", tone: "ok" },
  rejected: { label: "已驳回", tone: "err" },
};

export const PUBLICATION_STATUS_META: Record<string, { label: string; tone: Tone }> = {
  prepared: { label: "已生成包（待回填）", tone: "info" },
  submitted: { label: "已提交", tone: "info" },
  pending_verification: { label: "待核对", tone: "warn" },
  unknown: { label: "结果未知（需人工核对）", tone: "err" },
  confirmed: { label: "已确认发布", tone: "ok" },
};

export const ORDER_STATUS_META: Record<string, { label: string; tone: Tone }> = {
  pending: { label: "待支付", tone: "warn" },
  paid: { label: "已支付", tone: "ok" },
  refunded: { label: "已退款", tone: "muted" },
  reconciliation_required: { label: "待对账", tone: "err" },
};

export const DELIVERY_STATUS_META: Record<string, { label: string; tone: Tone }> = {
  pending: { label: "待交付", tone: "warn" },
  delivered: { label: "已交付", tone: "ok" },
  succeeded: { label: "交付成功", tone: "ok" },
  failed: { label: "交付失败", tone: "err" },
  cancelled: { label: "已取消", tone: "muted" },
};

export const ENTITLEMENT_STATUS_META: Record<string, { label: string; tone: Tone }> = {
  active: { label: "有效", tone: "ok" },
  revoked: { label: "已撤销", tone: "err" },
};

export const CHANNEL_LABELS: Record<string, string> = {
  xiaohongshu: "小红书",
  wechat_mp: "微信公众号",
  zhihu: "知乎",
};

export const ROLE_META: Record<
  DemoRole,
  { label: string; title: string; summary: string; permissions: string[] }
> = {
  operator: {
    label: "运营",
    title: "运营 operator",
    summary: "上传资料、维护商品版本、发起生成任务、修订草稿、导出发布包与补发交付",
    permissions: ["draft:edit", "publication:export"],
  },
  reviewer: {
    label: "审核人",
    title: "审核人 reviewer",
    summary: "预览待审草稿并批准或驳回指定修订（无编辑、导出与财务权限）",
    permissions: ["review:approve"],
  },
  support: {
    label: "客服",
    title: "客服 support",
    summary: "查看脱敏订单与交付记录、提交补发交付申请（不可确认退款）",
    permissions: ["order:read_masked", "delivery:resend_request"],
  },
  finance: {
    label: "财务",
    title: "财务 finance",
    summary: "查看对账订单与指标汇总、执行退款确认并联动撤销下载权益",
    permissions: ["reconciliation:read", "refund:confirm"],
  },
  admin: {
    label: "管理员",
    title: "管理员 admin",
    summary: "维护业务角色（乐观锁）与系统配置、查看全量审计日志与脱敏订单",
    permissions: ["user:manage", "config:manage", "audit:read", "order:read_masked"],
  },
};

export const ALL_PERMISSIONS: { code: string; label: string; group: string }[] = [
  { code: "draft:edit", label: "资料/商品/草稿编辑", group: "内容运营" },
  { code: "publication:export", label: "发布包导出与回填", group: "内容运营" },
  { code: "review:approve", label: "修订审批（批准/驳回）", group: "合规审核" },
  { code: "order:read_masked", label: "脱敏订单查询", group: "交易售后" },
  { code: "delivery:resend_request", label: "补发交付申请", group: "交易售后" },
  { code: "reconciliation:read", label: "对账与指标汇总", group: "财务治理" },
  { code: "refund:confirm", label: "确认退款与撤销权益", group: "财务治理" },
  { code: "user:manage", label: "成员角色维护", group: "系统治理" },
  { code: "config:manage", label: "环境与策略配置", group: "系统治理" },
  { code: "audit:read", label: "审计日志查阅", group: "系统治理" },
];

export const ROLE_ORDER: DemoRole[] = ["operator", "reviewer", "support", "finance", "admin"];

export const SLIDE_THEMES = [
  {
    bg: "#FAF6EE",
    band: "#1D4B58",
    accent: "#D96B43",
    accentSoft: "#FCECE5",
    border: "#E4DCCE",
    ink: "#222A35",
    badge: "核心痛点 · 备考切入",
  },
  {
    bg: "#F4F8F5",
    band: "#225347",
    accent: "#C88A2E",
    accentSoft: "#FAF1DF",
    border: "#D8E4DC",
    ink: "#1F2C28",
    badge: "分步拆解 · 方法框架",
  },
  {
    bg: "#FBF7F3",
    band: "#2B446E",
    accent: "#D46A56",
    accentSoft: "#FCECE8",
    border: "#E2DBD4",
    ink: "#222C3E",
    badge: "重点清单 · 实操要点",
  },
  {
    bg: "#F6F5FA",
    band: "#4C3D62",
    accent: "#D97742",
    accentSoft: "#FBEEE5",
    border: "#E0DCEA",
    ink: "#2B2638",
    badge: "复盘行动 · 马上执行",
  },
] as const;
