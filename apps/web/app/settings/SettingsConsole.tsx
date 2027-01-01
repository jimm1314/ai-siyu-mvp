"use client";

import { useState } from "react";

import { Badge } from "@/components/Badge";
import type { AuditLogRow, MeUser, UserRow } from "@/lib/admin";
import { callAdmin } from "@/lib/admin-client";
import {
  ALL_PERMISSIONS,
  ROLE_META,
  ROLE_ORDER,
  formatTime,
  shortId,
  type DemoRole,
} from "@/lib/format";

type Props = {
  initialMe: MeUser | null;
  initialUsers: UserRow[];
  initialLogs: AuditLogRow[];
  initialError: string | null;
};

const AGENT_FORBIDDEN = [
  { code: "review:approve", label: "禁止自行审批草稿", desc: "任何生成内容必须经过人类 reviewer 显式批准" },
  { code: "user:manage", label: "禁止修改成员角色", desc: "RBAC 变更仅限人类 admin 乐观锁执行" },
  { code: "refund:confirm", label: "禁止支付/退款确认", desc: "资金与下载权益撤销仅限财务 finance 角色" },
  { code: "publication:export", label: "禁止自动外发与导出", desc: "真实发布与外部消息发送保持关闭" },
];

export default function SettingsConsole({
  initialMe,
  initialUsers,
  initialLogs,
  initialError,
}: Props) {
  const [role, setRole] = useState<DemoRole>("admin");
  const [me, setMe] = useState<MeUser | null>(initialMe);
  const [users, setUsers] = useState<UserRow[]>(initialUsers);
  const [logs, setLogs] = useState<AuditLogRow[]>(initialLogs);
  const [usersError, setUsersError] = useState<string | null>(initialError);
  const [logsError, setLogsError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  // 每位成员待保存的角色选择
  const [pendingRoles, setPendingRoles] = useState<Record<string, DemoRole>>(() =>
    Object.fromEntries(initialUsers.map((u) => [u.user_id, u.role])),
  );
  const [savingUserId, setSavingUserId] = useState<string | null>(null);
  const [saveNotice, setSaveNotice] = useState<{ tone: "ok" | "err"; text: string } | null>(null);

  // 审计日志筛选
  const [logFilter, setLogFilter] = useState("");
  const [expandedLogId, setExpandedLogId] = useState<string | null>(null);

  async function loadAsRole(nextRole: DemoRole) {
    setRole(nextRole);
    setLoading(true);
    setUsersError(null);
    setLogsError(null);
    setSaveNotice(null);

    const [meRes, usersRes, logsRes] = await Promise.all([
      callAdmin<{ user: MeUser }>("api/v1/me", nextRole),
      callAdmin<{ items: UserRow[] }>("api/v1/users", nextRole),
      callAdmin<{ items: AuditLogRow[] }>("api/v1/audit-logs?limit=100", nextRole),
    ]);
    setLoading(false);

    if (meRes.ok) {
      setMe(meRes.data.user);
    } else {
      setMe(null);
    }

    if (usersRes.ok) {
      setUsers(usersRes.data.items);
      setPendingRoles(Object.fromEntries(usersRes.data.items.map((u) => [u.user_id, u.role])));
    } else {
      setUsers([]);
      setUsersError(`${usersRes.message}（${usersRes.code}，HTTP ${usersRes.status}）`);
    }

    if (logsRes.ok) {
      setLogs(logsRes.data.items);
    } else {
      setLogs([]);
      setLogsError(`${logsRes.message}（${logsRes.code}，HTTP ${logsRes.status}）`);
    }
  }

  async function handleSaveRole(user: UserRow) {
    const nextRole = pendingRoles[user.user_id] ?? user.role;
    if (nextRole === user.role) {
      return;
    }
    setSavingUserId(user.user_id);
    setSaveNotice(null);
    const res = await callAdmin<{ user_id: string; role: DemoRole; version: number }>(
      `api/v1/users/${user.user_id}/role`,
      role,
      {
        method: "PATCH",
        body: { role: nextRole, version: user.version },
      },
    );
    setSavingUserId(null);

    if (!res.ok) {
      setSaveNotice({
        tone: "err",
        text:
          res.status === 409
            ? `乐观锁冲突（409 ${res.code}）：${user.display_name} 的版本已变更，请点击「刷新数据」后重试。`
            : `修改角色失败：${res.message}（${res.code}，HTTP ${res.status}）`,
      });
      return;
    }

    setSaveNotice({
      tone: "ok",
      text: `已将「${user.display_name}」角色调整为 ${nextRole}（乐观锁版本更新至 v${res.data.version}），并已记录审计日志。`,
    });
    await loadAsRole(role);
  }

  const normalizedFilter = logFilter.trim().toLowerCase();
  const visibleLogs = logs.filter((entry) => {
    if (!normalizedFilter) {
      return true;
    }
    return (
      entry.action.toLowerCase().includes(normalizedFilter) ||
      entry.object_type.toLowerCase().includes(normalizedFilter) ||
      entry.object_id.toLowerCase().includes(normalizedFilter) ||
      (entry.trace_id ?? "").toLowerCase().includes(normalizedFilter)
    );
  });

  return (
    <>
      {/* 身份切换条与当前 /api/v1/me 状态 */}
      <section className="role-bar" aria-label="治理演示身份切换">
        <div>
          <div style={{ fontWeight: 700, fontSize: 13 }}>
            当前演示身份：{ROLE_META[role].title}
            {me ? ` · ${me.display_name} (${me.email})` : ""}
          </div>
          <div className="small">{ROLE_META[role].summary}</div>
        </div>
        <div className="actions-row">
          <div className="role-switch" role="group" aria-label="切换五种角色">
            {ROLE_ORDER.map((r) => (
              <button
                key={r}
                type="button"
                className={role === r ? "role-btn role-btn-active" : "role-btn"}
                onClick={() => loadAsRole(r)}
                disabled={loading}
                aria-pressed={role === r}
              >
                {ROLE_META[r].label}
              </button>
            ))}
          </div>
          <button
            type="button"
            className="btn btn-sm btn-ghost"
            onClick={() => loadAsRole(role)}
            disabled={loading}
          >
            {loading ? "加载中…" : "刷新数据"}
          </button>
        </div>
      </section>

      {/* 用户表与乐观锁角色维护 */}
      <section className="card form-stack" aria-labelledby="users-heading">
        <div className="section-head" style={{ marginBottom: 0 }}>
          <div>
            <h2 id="users-heading" className="section-title">
              工作空间成员与角色维护（需 admin）
            </h2>
            <p className="section-sub">
              调整角色使用 <code>PATCH /api/v1/users/{"{id}"}/role</code>，必须携带当前 <code>version</code> 乐观锁与幂等键
            </p>
          </div>
          <Badge tone={role === "admin" ? "ok" : "warn"}>
            {role === "admin" ? "管理员权限已激活" : `当前 ${role} 无权维护`}
          </Badge>
        </div>

        {saveNotice ? (
          <div
            className={`notice notice-${saveNotice.tone}`}
            role={saveNotice.tone === "err" ? "alert" : "status"}
          >
            {saveNotice.text}
          </div>
        ) : null}

        {usersError ? (
          <div className="notice notice-warn" role="alert">
            <strong>权限或连接提示：</strong>
            <span>
              {usersError}。{role !== "admin" ? "请切换上方身份为「管理员 admin」加载成员列表。" : ""}
            </span>
          </div>
        ) : users.length === 0 ? (
          <div className="empty-box">暂无工作空间成员记录。</div>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>成员</th>
                  <th>邮箱</th>
                  <th>账号状态</th>
                  <th>当前角色</th>
                  <th>乐观锁版本</th>
                  <th>调整角色</th>
                </tr>
              </thead>
              <tbody>
                {users.map((user) => {
                  const draftRole = pendingRoles[user.user_id] ?? user.role;
                  const dirty = draftRole !== user.role;
                  return (
                    <tr key={user.user_id}>
                      <td>
                        <div className="cell-title">{user.display_name}</div>
                        <div className="cell-meta">
                          <span className="mono">{shortId(user.user_id)}</span>
                        </div>
                      </td>
                      <td>{user.email}</td>
                      <td>
                        <Badge tone={user.status === "active" ? "ok" : "muted"}>
                          {user.status}
                        </Badge>
                      </td>
                      <td>
                        <Badge tone={user.role === "admin" ? "accent" : "info"}>
                          {ROLE_META[user.role]?.title ?? user.role}
                        </Badge>
                      </td>
                      <td className="tabular">
                        <span className="mono">v{user.version}</span>
                      </td>
                      <td>
                        <div className="actions-row" style={{ gap: 6 }}>
                          <select
                            className="select"
                            style={{ width: 150, minHeight: 32, padding: "4px 8px", fontSize: 13 }}
                            value={draftRole}
                            onChange={(event) =>
                              setPendingRoles((prev) => ({
                                ...prev,
                                [user.user_id]: event.target.value as DemoRole,
                              }))
                            }
                            disabled={savingUserId === user.user_id}
                            aria-label={`为 ${user.display_name} 选择角色`}
                          >
                            {ROLE_ORDER.map((r) => (
                              <option key={r} value={r}>
                                {ROLE_META[r].title}
                              </option>
                            ))}
                          </select>
                          <button
                            type="button"
                            className="btn btn-sm btn-primary"
                            onClick={() => handleSaveRole(user)}
                            disabled={!dirty || savingUserId !== null}
                          >
                            {savingUserId === user.user_id ? "保存中…" : "保存"}
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* 五角色权限矩阵 + Agent 权限边界 */}
      <section className="card form-stack" aria-labelledby="matrix-heading">
        <div>
          <h2 id="matrix-heading" className="section-title">
            五角色权限矩阵（系统基线）
          </h2>
          <p className="section-sub">
            与后端 <code>siyu_domain.roles.ROLE_PERMISSIONS</code> 保持逐项一致，实行职责分离与最小权限原则
          </p>
        </div>

        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>权限标识</th>
                <th>能力说明</th>
                {ROLE_ORDER.map((r) => (
                  <th key={r} style={{ textAlign: "center" }}>
                    {ROLE_META[r].label}
                    <div className="small" style={{ fontWeight: 400 }}>
                      {r}
                    </div>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {ALL_PERMISSIONS.map((perm) => (
                <tr key={perm.code}>
                  <td>
                    <span className="mono">{perm.code}</span>
                  </td>
                  <td>
                    <span style={{ fontWeight: 500 }}>{perm.label}</span>{" "}
                    <span className="small">({perm.group})</span>
                  </td>
                  {ROLE_ORDER.map((r) => {
                    const has = ROLE_META[r].permissions.includes(perm.code);
                    return (
                      <td key={r} style={{ textAlign: "center" }}>
                        {has ? (
                          <span className="matrix-check" aria-label="拥有权限">
                            ✓
                          </span>
                        ) : (
                          <span className="matrix-none" aria-label="无此权限">
                            —
                          </span>
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="boundary-card" role="note" aria-labelledby="agent-boundary-title">
          <div className="actions-row" style={{ justifyContent: "space-between" }}>
            <div>
              <h3 id="agent-boundary-title" className="section-title" style={{ fontSize: 15 }}>
                Agent 模型工具权限边界（硬性约束）
              </h3>
              <p className="hint" style={{ marginTop: 4 }}>
                模型工具仅允许在 <code>draft:edit</code> 范围内读取已授权原稿并产出草稿与中间产物，严禁越权触碰审批、角色、资金与外发链路。
              </p>
            </div>
            <Badge tone="accent">仅允许 draft:edit</Badge>
          </div>
          <div className="boundary-grid">
            {AGENT_FORBIDDEN.map((item) => (
              <div key={item.code} className="boundary-item">
                <div className="actions-row" style={{ justifyContent: "space-between", marginBottom: 4 }}>
                  <strong>{item.label}</strong>
                  <Badge tone="err">{item.code}</Badge>
                </div>
                <div className="small">{item.desc}</div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* 审计日志流 */}
      <section className="card form-stack" aria-labelledby="audit-heading">
        <div className="filter-bar">
          <div>
            <h2 id="audit-heading" className="section-title">
              敏感操作审计日志（<span className="tabular">{visibleLogs.length}</span> /{" "}
              <span className="tabular">{logs.length}</span>）
            </h2>
            <p className="section-sub">
              记录操作者、时间、对象、前后状态与 <code>trace_id</code>（接口 <code>GET /api/v1/audit-logs</code>）
            </p>
          </div>
          <input
            className="input"
            style={{ width: 250, minHeight: 34 }}
            value={logFilter}
            onChange={(event) => setLogFilter(event.target.value)}
            placeholder="筛选 action / 对象 / trace_id"
            aria-label="筛选审计日志"
          />
        </div>

        {logsError ? (
          <div className="notice notice-warn" role="alert">
            无法读取审计日志：{logsError}。
            {role !== "admin" ? "请切换上方身份为「管理员 admin」。" : ""}
          </div>
        ) : visibleLogs.length === 0 ? (
          <div className="empty-box">暂无匹配的审计日志。</div>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>时间（北京时间）</th>
                  <th>动作 action</th>
                  <th>对象</th>
                  <th>操作者 actor_id</th>
                  <th>trace_id</th>
                  <th>状态变更</th>
                </tr>
              </thead>
              <tbody>
                {visibleLogs.map((log) => {
                  const open = expandedLogId === log.id;
                  return (
                    <tr key={log.id}>
                      <td className="small tabular" style={{ whiteSpace: "nowrap" }}>
                        {formatTime(log.created_at)}
                      </td>
                      <td>
                        <Badge tone="info">{log.action}</Badge>
                      </td>
                      <td>
                        <div className="small">{log.object_type}</div>
                        <span className="mono">{shortId(log.object_id, 12)}</span>
                      </td>
                      <td>
                        <span className="mono">{log.actor_id ? shortId(log.actor_id) : "system"}</span>
                      </td>
                      <td>
                        <span className="mono">{log.trace_id ? shortId(log.trace_id, 12) : "—"}</span>
                      </td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-sm btn-ghost"
                          onClick={() => setExpandedLogId(open ? null : log.id)}
                          aria-expanded={open}
                        >
                          {open ? "收起详情" : "查看前后态"}
                        </button>
                        {open ? (
                          <pre className="json-diff">
                            before: {JSON.stringify(log.before_state, null, 2)}
                            {"\n"}after: {JSON.stringify(log.after_state, null, 2)}
                          </pre>
                        ) : null}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
