import type { Metadata } from "next";
import "./preview.css";
import "./partner-preview.css";
import "./terminal/terminal.css";

export const metadata: Metadata = {
  title: "分润平台 · 界面样板",
  description: "使用演示数据预览资金审计和代理钱包。",
  robots: { index: false, follow: false },
};

export default function PreviewLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return children;
}
