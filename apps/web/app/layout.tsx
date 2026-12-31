import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "AI 备考资料运营平台 · 本地模拟",
  description: "M01 基础服务：健康检查、身份与角色",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}
