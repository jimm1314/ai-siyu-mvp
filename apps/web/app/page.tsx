import Link from "next/link";

import { fetchReady, type ComponentStatus } from "@/lib/api";

export const dynamic = "force-dynamic";

const LABELS: Record<string, string> = {
  database: "数据库",
  migrations: "迁移版本",
  storage: "私有目录",
  worker: "worker 心跳",
};

const STATUS_TEXT: Record<string, string> = {
  ok: "正常",
  error: "异常",
  stale: "过期",
  missing: "未上报",
};

const ROLES = [
  ["operator", "运营", "编辑草稿、导出已审内容"],
  ["reviewer", "审核人", "批准指定修订"],
  ["support", "客服", "查看脱敏订单、提交补发申请"],
  ["finance", "财务", "对账、确认退款"],
  ["admin", "管理员", "维护角色与配置、查看审计"],
];

function StatusCard({ name, component }: { name: string; component?: ComponentStatus }) {
  const status = component?.status ?? "missing";
  return (
    <div className="card">
      <h2>{LABELS[name] ?? name}</h2>
      <div className={`value ${status}`}>{STATUS_TEXT[status] ?? status}</div>
      {component?.current ? <div className="small">版本 {component.current.join(", ")}</div> : null}
      {component?.worker_id ? (
        <div className="small">
          {component.worker_id} · {component.age_seconds}s 前
        </div>
      ) : null}
      {component?.message ? <div className="small">{component.message}</div> : null}
    </div>
  );
}

export default async function Page() {
  const report = await fetchReady();

  return (
    <main>
      <div className="banner">本地模拟环境 · 真实发布与真实收款保持关闭 · 不发送外部消息</div>
      <h1>AI 备考资料运营平台 · 工作台</h1>
      <p className="sub">
        M01 基础服务：健康检查、身份与角色、迁移与种子数据。
        {report ? ` trace_id ${report.trace_id}` : " 无法连接后端 /health/ready"}
      </p>

      <p className="sub">
        前端入口：<Link href="/buyer">买家测试页（模拟店铺）→</Link> ·{" "}
        <Link href="/review">审核工作台 →</Link> · <Link href="/metrics">指标与汇总 →</Link>
      </p>

      <div className="grid">
        {["database", "migrations", "storage", "worker"].map((name) => (
          <StatusCard key={name} name={name} component={report?.components[name]} />
        ))}
      </div>

      <section>
        <h1>业务角色与权限（首版）</h1>
        <p className="sub">
          模型工具只能生成草稿，没有审批、修改角色、支付确认或外发权限。
        </p>
        <table>
          <thead>
            <tr>
              <th>角色</th>
              <th>名称</th>
              <th>职责</th>
            </tr>
          </thead>
          <tbody>
            {ROLES.map(([code, label, duty]) => (
              <tr key={code}>
                <td>
                  <code>{code}</code>
                </td>
                <td>{label}</td>
                <td>{duty}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section>
        <h1>里程碑</h1>
        <p className="sub">
          已完成：M01 基础服务 · M02 商品版本（上传、解析、授权拦截）· M03 生成任务（四角色 mock
          适配器、jobs 租约、重试与预算）· M04 内容审核（审批、修订、发布包、指标隔离）· M05
          模拟交易（下单、支付去重、退款、授权下载）。进行中：M06 联调与放行。接口文档见{" "}
          <code>/docs</code>。
        </p>
      </section>
    </main>
  );
}
