import type { Metadata } from "next";

import AppShell from "@/components/AppShell";

import "./globals.css";

export const metadata: Metadata = {
  title: {
    default: "AI 备考资料运营平台 · 工作台",
    template: "%s · AI 备考资料运营平台",
  },
  description: "AI 备考资料运营平台本地模拟工作台：资料授权、商品版本、生成任务、审核图卡、订单售后与转化复盘。",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
