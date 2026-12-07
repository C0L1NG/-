"use client";
import { useWorkspaceLanguage } from "@/lib/workspace-language";

import type { AuditItem } from "@/lib/admin-types";

export const surface =
  "rounded-[28px] border border-transparent bg-[var(--console-surface)]";
export function Skeleton({ className = "" }: { className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={
        "inline-block animate-pulse rounded-xl bg-[var(--console-raised)] " +
        className
      }
    />
  );
}
export function Status({ status }: { status: AuditItem["settlementStatus"] }) {
  const { t } = useWorkspaceLanguage();
  const settled = status === "SETTLED";
  const labels = {
    PENDING: "待结算",
    PROCESSING: "结算中",
    SETTLED: "已结算",
    REVERSED: "已冲正",
  };
  return (
    <span className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-[var(--console-line)] bg-[var(--console-raised)] px-2.5 py-1 text-[12px] font-semibold text-[var(--console-muted)]">
      <span
        className={
          "h-1.5 w-1.5 rounded-full " +
          (settled ? "bg-[var(--positive)]" : "bg-[var(--console-muted)]")
        }
      />
      {t(labels[status])}
    </span>
  );
}
