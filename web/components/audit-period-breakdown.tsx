"use client";

import { displayAmount } from "@/lib/money";
import { useWorkspaceLanguage } from "@/lib/workspace-language";
import type { AuditDetailItem } from "@/lib/api-contract.generated";

export function PeriodBreakdown({ item }: { item: AuditDetailItem }) {
  const { t } = useWorkspaceLanguage();
  const roles = [
    ["platform", "平台"],
    ["promoter", "出单代理"],
    ["mentor", "直属导师"],
  ] as const;
  return (
    <section className="mt-4 space-y-3 text-xs">
      <h3 className="text-sm font-semibold">{t("所选期间变动")}</h3>
      {item.settlementAt && (
        <p>
          {t("原始入账")} · {item.settlementAt}
        </p>
      )}
      {item.refundAt && (
        <p>
          {t("退款冲正")} · {item.refundAt}
        </p>
      )}
      {roles.map(([role, label]) => (
        <div key={role} className="border-t border-[var(--console-line)] pt-3">
          <h4 className="font-semibold">{t(label)}</h4>
          <p>
            {t("原始分配")} ·{" "}
            {displayAmount(
              (role === "platform"
                ? item.platform
                : role === "promoter"
                  ? item.promoterCommission
                  : item.mentorCommission
              )?.amount,
            )}
          </p>
          <dl className="mt-2 grid grid-cols-3 gap-2">
            {(
              [
                [t("当期入账"), item.periodCredit[role]],
                [t("当期冲正"), item.periodReversal[role]],
                [t("当期净额"), item.periodNet[role]],
              ] as const
            ).map(([text, amount]) => (
              <div key={text} className="min-w-0">
                <dt className="text-[var(--console-muted)]">{t(text)}</dt>
                <dd className="break-all font-mono">{displayAmount(amount)}</dd>
              </div>
            ))}
          </dl>
          <p className="mt-2 text-[var(--console-muted)]">
            {t("整单净额")} · {displayAmount(item.net[role])}
          </p>
        </div>
      ))}
    </section>
  );
}
