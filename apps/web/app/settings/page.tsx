import { adminGet, type AuditLogRow, type MeUser, type UserRow } from "@/lib/admin";

import SettingsConsole from "./SettingsConsole";

export const dynamic = "force-dynamic";

export const metadata = {
  title: "角色权限与审计",
};

export default async function SettingsPage() {
  const [meRes, usersRes, logsRes] = await Promise.all([
    adminGet<{ user: MeUser }>("/api/v1/me", "admin"),
    adminGet<{ items: UserRow[] }>("/api/v1/users", "admin"),
    adminGet<{ items: AuditLogRow[] }>("/api/v1/audit-logs?limit=100", "admin"),
  ]);

  return (
    <>
      <header className="page-head">
        <div>
          <p className="page-eyebrow">Governance · RBAC & Audit Trail</p>
          <h1 className="page-title">角色权限与审计日志</h1>
          <p className="page-sub">
            切换至管理员（<code>admin</code>）身份维护工作空间成员角色（基于 <code>version</code> 乐观锁防并发覆盖）并查阅全量敏感操作审计日志；切换至其它角色可实时验证后端 403 权限拦截。
          </p>
        </div>
      </header>

      <SettingsConsole
        initialMe={meRes.ok ? meRes.data.user : null}
        initialUsers={usersRes.ok ? usersRes.data.items : []}
        initialLogs={logsRes.ok ? logsRes.data.items : []}
        initialError={
          usersRes.ok
            ? null
            : `${usersRes.message}（${usersRes.code}，HTTP ${usersRes.status}）`
        }
      />
    </>
  );
}
