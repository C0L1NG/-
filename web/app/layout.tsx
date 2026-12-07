import type { Metadata } from "next";
import "./globals.css";
import { DocumentLanguage } from "@/lib/workspace-language";

export const metadata: Metadata = {
  title: "分润工作台",
  description: "二级分销平台全局资金、团队关系与分润审计",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="zh-CN">
      <body>
        <DocumentLanguage />
        {children}
      </body>
    </html>
  );
}
