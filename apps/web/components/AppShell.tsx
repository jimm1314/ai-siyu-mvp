"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

type NavEntry = {
  href: string;
  label: string;
  match: (pathname: string) => boolean;
  icon: ReactNode;
};

const WORKFLOW_NAV: NavEntry[] = [
  {
    href: "/",
    label: "总览",
    match: (p) => p === "/",
    icon: (
      <svg className="nav-icon" viewBox="0 0 20 20" fill="none" aria-hidden="true">
        <rect x="2.5" y="2.5" width="6" height="6" rx="1.5" stroke="currentColor" strokeWidth="1.6" />
        <rect x="11.5" y="2.5" width="6" height="6" rx="1.5" stroke="currentColor" strokeWidth="1.6" />
        <rect x="2.5" y="11.5" width="6" height="6" rx="1.5" stroke="currentColor" strokeWidth="1.6" />
        <rect x="11.5" y="11.5" width="6" height="6" rx="1.5" stroke="currentColor" strokeWidth="1.6" />
      </svg>
    ),
  },
  {
    href: "/assets",
    label: "资料库",
    match: (p) => p.startsWith("/assets"),
    icon: (
      <svg className="nav-icon" viewBox="0 0 20 20" fill="none" aria-hidden="true">
        <path
          d="M3 5.5A1.5 1.5 0 0 1 4.5 4h3.9l1.6 1.8h5.5A1.5 1.5 0 0 1 17 7.3v7.2a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 3 14.5v-9Z"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeLinejoin="round"
        />
      </svg>
    ),
  },
  {
    href: "/products",
    label: "商品与版本",
    match: (p) => p.startsWith("/products"),
    icon: (
      <svg className="nav-icon" viewBox="0 0 20 20" fill="none" aria-hidden="true">
        <path
          d="M10 2.5 16.5 6v8L10 17.5 3.5 14V6L10 2.5Z"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeLinejoin="round"
        />
        <path d="M3.5 6 10 9.5 16.5 6M10 9.5v8" stroke="currentColor" strokeWidth="1.6" />
      </svg>
    ),
  },
  {
    href: "/runs",
    label: "生成任务",
    match: (p) => p.startsWith("/runs"),
    icon: (
      <svg className="nav-icon" viewBox="0 0 20 20" fill="none" aria-hidden="true">
        <path
          d="M10 2.5v3M10 14.5v3M4.7 4.7l2.1 2.1M13.2 13.2l2.1 2.1M2.5 10h3M14.5 10h3M4.7 15.3l2.1-2.1M13.2 6.8l2.1-2.1"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeLinecap="round"
        />
        <circle cx="10" cy="10" r="2.2" stroke="currentColor" strokeWidth="1.6" />
      </svg>
    ),
  },
  {
    href: "/review",
    label: "审核与发布",
    match: (p) => p.startsWith("/review"),
    icon: (
      <svg className="nav-icon" viewBox="0 0 20 20" fill="none" aria-hidden="true">
        <path
          d="M5 3.5h7.5L16 7v9.5H5V3.5Z"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeLinejoin="round"
        />
        <path
          d="m7.8 11.4 1.6 1.6 3.2-3.4"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    ),
  },
];

const OPS_NAV: NavEntry[] = [
  {
    href: "/orders",
    label: "订单与售后",
    match: (p) => p.startsWith("/orders"),
    icon: (
      <svg className="nav-icon" viewBox="0 0 20 20" fill="none" aria-hidden="true">
        <rect x="3" y="4" width="14" height="12" rx="2" stroke="currentColor" strokeWidth="1.6" />
        <path d="M3 8.5h14M6.5 12.5h4" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
      </svg>
    ),
  },
  {
    href: "/metrics",
    label: "转化复盘",
    match: (p) => p.startsWith("/metrics"),
    icon: (
      <svg className="nav-icon" viewBox="0 0 20 20" fill="none" aria-hidden="true">
        <path d="M3.5 16.5h13" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
        <path
          d="M6 16.5v-5M10 16.5v-9M14 16.5v-7"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
        />
      </svg>
    ),
  },
  {
    href: "/settings",
    label: "角色与审计",
    match: (p) => p.startsWith("/settings"),
    icon: (
      <svg className="nav-icon" viewBox="0 0 20 20" fill="none" aria-hidden="true">
        <path
          d="M10 2.5 16 5v4.5c0 3.7-2.6 6.7-6 8-3.4-1.3-6-4.3-6-8V5l6-2.5Z"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeLinejoin="round"
        />
        <path
          d="m7.8 10.2 1.5 1.5 3-3.2"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    ),
  },
];

export default function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname() || "/";
  const isBuyer = pathname === "/buyer" || pathname.startsWith("/buyer/");

  return (
    <>
      <div className="safety-bar" role="note">
        <span className="safety-dot" aria-hidden="true" />
        <span>本地模拟环境 · 真实发布与真实收款保持关闭 · 不发送外部消息</span>
      </div>

      {isBuyer ? (
        <div className="buyer-canvas">{children}</div>
      ) : (
        <div className="app-frame">
          <aside className="sidebar" aria-label="主导航">
            <Link href="/" className="brand">
              <span className="brand-mark" aria-hidden="true">
                备
              </span>
              <div>
                <div className="brand-title">备考资料工作台</div>
                <div className="brand-sub">Editorial Ops Studio</div>
              </div>
            </Link>

            <nav className="nav-groups">
              <div className="nav-group">
                <div className="nav-group-label">内容与生产</div>
                <ul className="nav-list">
                  {WORKFLOW_NAV.map((item) => {
                    const active = item.match(pathname);
                    return (
                      <li key={item.href}>
                        <Link
                          href={item.href}
                          className={active ? "nav-item nav-item-active" : "nav-item"}
                          aria-current={active ? "page" : undefined}
                        >
                          {item.icon}
                          <span>{item.label}</span>
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </div>

              <div className="nav-group">
                <div className="nav-group-label">交易与治理</div>
                <ul className="nav-list">
                  {OPS_NAV.map((item) => {
                    const active = item.match(pathname);
                    return (
                      <li key={item.href}>
                        <Link
                          href={item.href}
                          className={active ? "nav-item nav-item-active" : "nav-item"}
                          aria-current={active ? "page" : undefined}
                        >
                          {item.icon}
                          <span>{item.label}</span>
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </div>
            </nav>

            <div className="sidebar-footer">
              <Link href="/buyer" className="buyer-shortcut">
                <span>
                  模拟买家店铺
                  <span className="buyer-shortcut-sub">下单 · 模拟支付 · 交付测试</span>
                </span>
                <span aria-hidden="true">→</span>
              </Link>
            </div>
          </aside>

          <main className="app-main">
            <div className="page-wrap">{children}</div>
          </main>
        </div>
      )}
    </>
  );
}
