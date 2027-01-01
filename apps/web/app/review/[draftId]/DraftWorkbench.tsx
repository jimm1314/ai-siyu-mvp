"use client";

import { useState } from "react";

import type { DraftDetail, PublicationDetail } from "@/lib/admin";
import type { AdminRole } from "@/lib/admin-client";

import styles from "../review.module.css";

import PublicationPanel from "./PublicationPanel";
import ReviewPanel from "./ReviewPanel";
import RevisePanel from "./RevisePanel";

type Props = { draft: DraftDetail; initialPublication: PublicationDetail | null };

export default function DraftWorkbench({ draft, initialPublication }: Props) {
  const [role, setRole] = useState<AdminRole>("reviewer");

  return (
    <section className={styles.section}>
      <div className={styles.sectionHead}>
        <h2 className={styles.sectionTitle}>审核与操作</h2>
        <div className={styles.roleSwitch} role="group" aria-label="演示角色">
          <button
            type="button"
            className={role === "reviewer" ? styles.roleButtonActive : styles.roleButton}
            onClick={() => setRole("reviewer")}
            aria-pressed={role === "reviewer"}
          >
            审核人 reviewer
          </button>
          <button
            type="button"
            className={role === "operator" ? styles.roleButtonActive : styles.roleButton}
            onClick={() => setRole("operator")}
            aria-pressed={role === "operator"}
          >
            运营 operator
          </button>
        </div>
      </div>
      <p className={styles.hint}>
        当前演示身份：
        {role === "reviewer"
          ? "审核人（可批准 / 驳回当前修订）"
          : "运营（可修订草稿、导出发布包、回填提交结果）"}
        。角色切换只在本地演示环境生效，令牌由服务端代理注入，不下发浏览器。
      </p>
      <div className={styles.form}>
        <ReviewPanel draft={draft} role={role} />
        <RevisePanel draft={draft} role={role} />
        <PublicationPanel draft={draft} role={role} initialPublication={initialPublication} />
      </div>
    </section>
  );
}
