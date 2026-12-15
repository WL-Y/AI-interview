import type { Metadata } from "next";
import "./globals.css";
import "./library.css";
import "./practice.css";
import "./learning.css";
import "./training.css";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { ToastContainer } from "@/components/Toast";

export const metadata: Metadata = {
  title: "Interview OS｜面试题库与 AI 模拟面试",
  description: "基于简历动态追问，并提供逐题反馈与能力复盘的 AI 模拟面试工具。",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="zh-CN">
      <body>
        <ErrorBoundary>
          {children}
        </ErrorBoundary>
        <ToastContainer />
      </body>
    </html>
  );
}
