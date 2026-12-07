"use client";
import { useWorkspaceLanguage } from "@/lib/workspace-language";
import {
  ArrowUpRight,
  ShieldCheck,
  ArrowLeftRight,
  UsersRound,
  Wallet,
} from "lucide-react";
import type { AdminOverview } from "@/lib/admin-types";
import { displayAmount } from "@/lib/money";
import { Money } from "./money";
import { Skeleton } from "./admin-dark-ui";

export function AdminMetrics({
  overview,
  overviewLoading,
  period,
  onManage,
}: {
  overview: AdminOverview | null;
  overviewLoading: boolean;
  period: "all" | "month";
  onManage: () => void;
}) {
  const { t } = useWorkspaceLanguage();
  return (
    <section className="console-metrics grid lg:grid-cols-[1fr_2fr]">
      <article className="console-revenue min-w-0 p-5">
        <div className="account-ribbon">
          <span>{t("平台收益账户")}</span>
          <ArrowUpRight size={22} />
        </div>
        {overviewLoading && !overview ? (
          <Skeleton className="mt-5 h-14 w-64" />
        ) : (
          <p className="financial-number mt-4 text-[clamp(22px,2vw,32px)] font-medium">
            <Money value={overview?.platformTotalRevenue} />
          </p>
        )}
        <p className="mt-3 flex items-center gap-1.5 text-xs text-[var(--console-muted)]">
          <ShieldCheck size={13} className="text-[var(--positive)]" />
          {t("30% 固定分成 ·")}{" "}
          {period === "all" ? t("累计净收益") : t("本月净收益")}
        </p>
        <button
          className="console-revenue-action mt-6 flex min-h-9 items-center gap-2 text-sm font-medium"
          onClick={() => onManage()}
        >
          {t("管理资金与提现")}
          <ArrowUpRight size={16} />
        </button>
      </article>
      <div className="grid grid-cols-1 sm:grid-cols-3">
        {[
          {
            label: "全网净成交 GMV",
            Icon: ArrowLeftRight,
            value: displayAmount(overview?.totalGmv),
            detail: "支付减退款",
          },
          {
            label: "代理净分成",
            Icon: Wallet,
            value: displayAmount(overview?.agentCommissionPool),
            detail: "70% 奖金池",
          },
          {
            label: "网络合伙人",
            Icon: UsersRound,
            value: overview ? String(overview.agentCount) : "—",
            detail: "一级 + 二级",
          },
        ].map((metric) => (
          <article key={t(metric.label)} className="console-metric min-w-0 p-5">
            <span className="metric-symbol">
              <metric.Icon size={20} strokeWidth={1.7} />
            </span>
            <p className="text-sm text-[var(--console-muted)]">
              {t(metric.label)}
            </p>
            {overviewLoading && !overview ? (
              <Skeleton className="mt-7 h-8 w-full" />
            ) : (
              <p className="financial-number mt-4 text-[clamp(19px,1.6vw,27px)] font-medium">
                {metric.value}
              </p>
            )}
            <p className="mt-3 text-xs text-[var(--console-dim)]">
              {t(metric.detail)}
            </p>
          </article>
        ))}
      </div>
    </section>
  );
}
