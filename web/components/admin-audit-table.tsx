"use client";
import { useState } from "react";
import { ChevronDown } from "lucide-react";
import type { AuditItem } from "@/lib/admin-types";
import { displayAmount } from "@/lib/money";
import { Status } from "./admin-dark-ui";
import { PeriodBreakdown } from "./audit-period-breakdown";
import { useWorkspaceLanguage } from "@/lib/workspace-language";
export function AdminAuditTable({ items }: { items: AuditItem[] }) {
  const [open, setOpen] = useState<string | null>(null);
  const { t } = useWorkspaceLanguage();
  const detailed = items.some((item) => "periodNet" in item);
  return (
    <div className="overflow-x-auto rounded-lg border border-[var(--console-line)]">
      <table className="w-full min-w-[860px] border-collapse text-left text-[13px]">
        <caption
          className={
            detailed
              ? "border-b border-[var(--console-line)] px-5 py-3 text-left text-xs text-[var(--console-muted)]"
              : "sr-only"
          }
        >
          {t(
            detailed
              ? "所选期间变动"
              : "全网订单利润与平台、出单人、导师的分账记录",
          )}
        </caption>
        <thead className="border-b border-[var(--console-line)] bg-[var(--console-raised)] text-xs text-[var(--console-muted)]">
          <tr>
            {[
              "订单 / 变动时间 UTC",
              "利润池",
              "平台 · 30%",
              "出单代理 · 49% / 70%",
              "直属导师 · 21%",
              "状态",
            ].map((label) => (
              <th key={label} scope="col" className="px-5 py-3.5 font-normal">
                {t(label)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <AuditRow
              key={item.id}
              item={item}
              open={open === item.id}
              onToggle={() => setOpen(open === item.id ? null : item.id)}
            />
          ))}
        </tbody>
      </table>
    </div>
  );
}
function AuditRow({
  item,
  open,
  onToggle,
}: {
  item: AuditItem;
  open: boolean;
  onToggle: () => void;
}) {
  const reversed = item.settlementStatus === "REVERSED";
  const { t } = useWorkspaceLanguage();
  const details =
    "periodNet" in item
      ? (item as import("@/lib/api-contract.generated").AuditDetailItem)
      : null;
  const amount = (
    role: "platform" | "promoter" | "mentor",
    original?: string,
  ) =>
    (reversed && original && !details ? t("原 ") : "") +
    displayAmount(
      original != null ? (details?.periodNet[role] ?? original) : null,
    );
  return (
    <>
      <tr className="border-b border-[var(--console-line)] bg-[var(--console-surface)] transition-colors hover:bg-[var(--console-raised)]">
        <td className="px-5 py-4">
          <button
            type="button"
            aria-expanded={open}
            aria-label={t(open ? "收起" : "展开") + " " + item.orderNo}
            onClick={onToggle}
            className="flex items-center gap-3 text-left"
          >
            <span>
              <span className="block font-mono text-xs">{item.orderNo}</span>
              <span className="mt-1 block text-xs text-[var(--console-muted)]">
                {(details?.activityAt ?? item.createdAt)
                  .slice(0, 16)
                  .replace("T", " ")}
              </span>
            </span>
            <ChevronDown size={14} className={open ? "rotate-180" : ""} />
          </button>
        </td>
        <td className="whitespace-nowrap px-5 py-4 font-mono">
          {displayAmount(item.profitAmount)}
        </td>
        <td
          className={
            "whitespace-nowrap px-5 py-4 font-mono " +
            (reversed
              ? "text-[var(--console-muted)]"
              : "text-[var(--positive)]")
          }
        >
          {amount("platform", item.platform?.amount)}
        </td>
        <td className="px-5 py-4">
          <span className="block whitespace-nowrap font-mono">
            {amount("promoter", item.promoterCommission?.amount)}
          </span>
          <span className="mt-1 block text-xs text-[var(--console-muted)]">
            {item.promoterCommission?.recipientName ?? t("待分润")}
            {item.promoterCommission &&
              ` · ${item.promoterCommission.ratePercent}%`}
          </span>
        </td>
        <td className="px-5 py-4">
          <span className="block whitespace-nowrap font-mono">
            {amount("mentor", item.mentorCommission?.amount)}
          </span>
          <span className="mt-1 block text-xs text-[var(--console-muted)]">
            {item.mentorCommission?.recipientName ?? t("无直接上级")}
          </span>
        </td>
        <td className="px-5 py-4">
          <Status status={item.settlementStatus} />
        </td>
      </tr>
      {open && (
        <tr className="border-b border-[var(--console-line)] bg-[var(--console-raised)]">
          <td
            colSpan={6}
            className="px-5 py-4 text-sm text-[var(--console-muted)]"
          >
            {t("订单成交额")}{" "}
            <span className="mr-6 font-mono text-[var(--console-text)]">
              {displayAmount(item.totalAmount)}
            </span>
            {t("出单人")}{" "}
            <span className="mr-6 text-[var(--console-text)]">
              {item.promoter.displayName}
            </span>
            {details ? (
              <PeriodBreakdown item={details} />
            ) : (
              reversed && t("已退款：以上为原始分账，净收益已扣回。")
            )}
          </td>
        </tr>
      )}
    </>
  );
}
