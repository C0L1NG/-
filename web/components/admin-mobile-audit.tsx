"use client";

import {
  ArrowDown,
  ChevronDown,
  ReceiptText,
  ShieldCheck,
  Sparkles,
  Download,
  Search,
} from "lucide-react";
import { useEffect, useState } from "react";
import { loadVisiblePages } from "@/lib/loaded-pages";
import { adminGet } from "@/lib/admin-api";
import { demoAuditItems } from "@/lib/admin-demo-data";
import { auditQuery, filteredDemoAudit } from "@/lib/admin-filters";
import type { DateBounds } from "@/lib/date-range";
import { exportAdminAudit } from "@/lib/admin-export";
import { displayAmount } from "@/lib/money";
import { DateFilter } from "./date-filter";
import { RefreshStatus } from "./live-refresh";
import type {
  AuditItem,
  AuditDetailPage,
  AuditDetailItem,
} from "@/lib/api-contract.generated";
import { PeriodBreakdown } from "./audit-period-breakdown";
import { useWorkspaceLanguage } from "@/lib/workspace-language";
import { Skeleton, Status, surface } from "./admin-dark-ui";
import { useAdminMobile } from "./admin-mobile-context";

const PAGE_SIZE = 6;
export function AdminMobileAudit() {
  const { t } = useWorkspaceLanguage();
  const { demo, revision, refresh, notify } = useAdminMobile();
  const [bounds, setBounds] = useState<DateBounds>({});
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [at, setAt] = useState<string | null>(null),
    [exporting, setExporting] = useState(false);
  const [error, setError] = useState("");
  const [items, setItems] = useState<AuditItem[]>(
    demo ? demoAuditItems.slice(0, PAGE_SIZE) : [],
  );
  const [page, setPage] = useState(1),
    [total, setTotal] = useState(demo ? demoAuditItems.length : 0);
  const [pages, setPages] = useState(
    demo ? Math.ceil(demoAuditItems.length / PAGE_SIZE) : 1,
  );
  const [loading, setLoading] = useState(!demo),
    [expanded, setExpanded] = useState<string | null>(null);
  useEffect(() => {
    if (query.trim() === search) return;
    const timer = setTimeout(() => {
      setSearch(query.trim());
      setPage(1);
      setExpanded(null);
    }, 250);
    return () => clearTimeout(timer);
  }, [query, search]);
  function clearWindow() {
    setItems([]);
    setTotal(0);
    setPages(0);
    setExpanded(null);
    setPage(1);
    setAt(null);
    setError("");
  }
  const pendingSearch = query.trim() !== search;
  async function download() {
    if (exporting) return;
    setExporting(true);
    try {
      const count = await exportAdminAudit(demo, { ...bounds, q: search });
      notify(
        count === null
          ? "对账文件已下载"
          : t("已导出 {count} 笔演示订单").replace("{count}", String(count)),
      );
    } catch (reason) {
      notify(reason instanceof Error ? reason.message : "导出失败，请重试");
    } finally {
      setExporting(false);
    }
  }
  useEffect(() => {
    if (pendingSearch) return;
    if (demo) {
      const all = filteredDemoAudit({ ...bounds, q: search });
      setItems(all.slice(0, page * PAGE_SIZE));
      setTotal(all.length);
      setPages(Math.ceil(all.length / PAGE_SIZE));
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    setError("");
    loadVisiblePages<AuditDetailItem, AuditDetailPage>(page, (number) =>
      adminGet<AuditDetailPage>(
        `/api/admin/commission-audit/details?${auditQuery({ page: String(number), pageSize: String(PAGE_SIZE), q: search, sort: "activity", ...bounds })}`,
        controller.signal,
      ),
    )
      .then((result) => {
        if (controller.signal.aborted) return;
        setAt(new Date().toISOString());
        setItems(result.items);
        setExpanded((old) =>
          result.items.some((item) => item.id === old) ? old : null,
        );
        setTotal(result.total);
        setPages(result.totalPages);
      })
      .catch(() => {
        if (!controller.signal.aborted) setError("审计流水暂时不可用");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [demo, page, revision, bounds, search, pendingSearch]);
  return (
    <>
      <header className="mb-6">
        <p className="text-xs font-bold uppercase tracking-[0.18em] text-[var(--positive)]">
          {t("审计")}
        </p>
        <h1 className="mt-3 text-[26px] font-semibold tracking-tight">
          {t("资金流审计")}
        </h1>
        <p className="mt-2 text-[12px] leading-5 text-[var(--console-muted)]">
          {t("每笔订单的利润与三方分账，展开即见。")}
        </p>
      </header>
      <RefreshStatus demo={demo} at={at} busy={loading} onRefresh={refresh} />
      <div className="mt-3 mb-4">
        <DateFilter
          demo={demo}
          onChange={(value) => {
            setBounds(value);
            if (value.from !== bounds.from || value.to !== bounds.to)
              clearWindow();
          }}
        />
      </div>
      <label className="mb-4 flex items-center gap-2 rounded-lg border border-[var(--console-line)] bg-[var(--console-surface)] px-4">
        <Search size={16} className="text-[var(--console-muted)]" />
        <input
          aria-label={t("搜索审计订单或出单人")}
          maxLength={80}
          value={query}
          onChange={(event) => {
            const value = event.target.value;
            if (value.trim() !== query.trim()) clearWindow();
            setQuery(value);
          }}
          placeholder={t("订单号或出单人")}
          className="min-h-12 min-w-0 flex-1 bg-transparent text-sm outline-none"
        />
      </label>
      <div className={surface + " flex items-center justify-between px-4 py-3"}>
        <span className="flex items-center gap-2 text-xs text-[var(--console-muted)]">
          <ShieldCheck size={16} className="text-[var(--positive)]" />
          {t("全网订单 · 已结算与冲正")}
        </span>
        <span className="rounded-full bg-[var(--action-bg)]/10 px-2.5 py-1 font-mono text-xs font-bold text-[var(--positive)]">
          {pendingSearch || (loading && !items.length) ? "—" : total} {t("笔")}
        </span>
      </div>
      <button
        type="button"
        disabled={exporting || loading || query.trim() !== search}
        onClick={download}
        className="mt-3 flex min-h-11 items-center gap-2 rounded-full px-2 text-sm text-[var(--positive)] disabled:opacity-40"
      >
        <Download size={15} />
        {exporting ? t("正在导出…") : t("导出当前筛选")}
      </button>
      <div className="mt-5 space-y-3">
        {error ? (
          <div
            role="alert"
            className="rounded-xl bg-[var(--console-raised)] p-5 text-sm text-[var(--console-muted)]"
          >
            {t(error)}
            <button className="ml-3 text-[var(--positive)]" onClick={refresh}>
              {t("重试")}
            </button>
          </div>
        ) : (loading || pendingSearch) && items.length === 0 ? (
          [0, 1, 2].map((index) => (
            <div key={index} className={surface + " h-[155px] p-5"}>
              <Skeleton className="h-full w-full" />
            </div>
          ))
        ) : items.length ? (
          items.map((item, index) => (
            <div key={item.id}>
              {(index === 0 ||
                auditActivity(item).slice(0, 10) !==
                  auditActivity(items[index - 1]).slice(0, 10)) && (
                <p className="mb-2 mt-5 px-1 font-mono text-xs text-[var(--console-muted)]">
                  {auditActivity(item).slice(0, 10)} UTC
                </p>
              )}
              <AuditCard
                item={item}
                open={expanded === item.id}
                onToggle={() =>
                  setExpanded((old) => (old === item.id ? null : item.id))
                }
              />
            </div>
          ))
        ) : (
          <p
            className={
              surface +
              " px-5 py-12 text-center text-[12px] text-[var(--console-muted)]"
            }
          >
            {t("暂无订单流水。")}
          </p>
        )}
      </div>
      {page < pages && (
        <button
          type="button"
          disabled={loading || Boolean(error)}
          onClick={() => setPage((value) => value + 1)}
          className="mt-5 flex h-12 w-full items-center justify-center gap-2 rounded-full border border-[var(--console-line)] bg-[var(--console-surface)] text-[12px] font-bold disabled:opacity-50"
        >
          {loading ? t("正在加载…") : t("查看更多订单")}
          <ArrowDown size={15} />
        </button>
      )}
      <p className="mt-7 flex items-center justify-center gap-1.5 text-xs text-[var(--console-muted)]">
        <Sparkles size={12} className="text-[var(--positive)]" />
        {t("入账金额以实际结算流水为准")}
      </p>
    </>
  );
}
function auditActivity(item: AuditItem | AuditDetailItem) {
  return ("activityAt" in item ? item.activityAt : null) ?? item.createdAt;
}

function AuditCard({
  item,
  open,
  onToggle,
}: {
  item: AuditItem | AuditDetailItem;
  open: boolean;
  onToggle: () => void;
}) {
  const { t } = useWorkspaceLanguage();
  const direct = item.promoterCommission,
    mentor = item.mentorCommission;
  const reversed = item.settlementStatus === "REVERSED";
  const details = "periodNet" in item ? item : null;
  return (
    <section
      className={
        surface +
        " overflow-hidden transition-colors hover:bg-[var(--console-raised)]"
      }
    >
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        aria-label={[
          open ? t("收起") : t("展开"),
          item.orderNo,
          t("资金分账"),
        ].join(" ")}
        className="w-full p-4 text-left"
      >
        <div className="flex items-center gap-2">
          <span className="flex h-9 w-9 items-center justify-center rounded-full border border-[var(--console-line)] bg-[var(--console-raised)] text-[var(--positive)]">
            <ReceiptText size={16} strokeWidth={1.6} />
          </span>
          <span className="min-w-0 flex-1">
            <span className="block truncate font-mono text-[12px] font-bold">
              {item.orderNo}
            </span>
            <span className="mt-1 block text-[12px] text-[var(--console-muted)]">
              {t(item.promoter.displayName)} {t("出单 ·")}{" "}
              {auditActivity(item).slice(11, 16)} UTC
            </span>
          </span>
          <Status status={item.settlementStatus} />
        </div>
        <div className="mt-5 flex items-end justify-between">
          <span>
            <span className="block text-xs text-[var(--console-muted)]">
              {t("订单利润池 X")}
            </span>
            <span className="mt-1.5 block font-mono text-[23px] font-bold tracking-[-0.065em]">
              {displayAmount(item.profitAmount)}
            </span>
          </span>
          <span className="flex items-center gap-1 text-xs font-semibold text-[var(--positive)]">
            {open ? t("收起分账") : t("查看分账")}
            <ChevronDown
              size={15}
              className={
                open
                  ? "rotate-180 transition-transform"
                  : "transition-transform"
              }
            />
          </span>
        </div>
      </button>
      {open && (
        <div className="border-t border-[var(--console-line)] px-4 pb-5 pt-4">
          <p className="mb-3 text-[12px] text-[var(--console-muted)]">
            {t(details ? "当期净额" : "原始分配")}
          </p>
          <div className="space-y-2">
            <SplitRow
              label={t("平台留存")}
              detail={t("固定抽取利润池 30%")}
              amount={
                item.platform
                  ? (details?.periodNet.platform ?? item.platform.amount)
                  : null
              }
              accent={!reversed}
              reversed={!details && reversed}
            />
            <SplitRow
              label={
                direct?.recipientName ? t(direct.recipientName) : t("出单代理")
              }
              detail={`${t("自身出单")} ${direct?.ratePercent ?? "—"}%`}
              amount={
                direct ? (details?.periodNet.promoter ?? direct.amount) : null
              }
              reversed={!details && reversed}
            />
            <SplitRow
              label={
                mentor?.recipientName
                  ? t(mentor.recipientName)
                  : t("无直接导师")
              }
              detail={mentor ? t("直属上级 21%") : t("一级代理独享 70% 奖金池")}
              amount={
                mentor ? (details?.periodNet.mentor ?? mentor.amount) : null
              }
              reversed={!details && reversed}
            />
          </div>
          {details && <PeriodBreakdown item={details} />}
          <p className="mt-4 text-right text-xs text-[var(--console-muted)]">
            {t("订单总成交")}{" "}
            <span className="font-mono text-[var(--console-text)]">
              {displayAmount(item.totalAmount)}
            </span>
          </p>
          {reversed && !details && (
            <p className="mt-3 text-sm leading-6 text-[var(--console-muted)]">
              {t("本单已退款，展示原始分账；净收益已扣回。")}
            </p>
          )}
        </div>
      )}
    </section>
  );
}
function SplitRow({
  label,
  detail,
  amount,
  accent = false,
  reversed = false,
}: {
  label: string;
  detail: string;
  amount: string | null;
  accent?: boolean;
  reversed?: boolean;
}) {
  const { t } = useWorkspaceLanguage();
  return (
    <div className="flex items-center gap-3 rounded-lg border border-[var(--console-line)] bg-[var(--console-bg)] px-4 py-3">
      <span
        className={
          "h-2 w-2 shrink-0 rounded-full " +
          (accent ? "bg-[var(--action-bg)]" : "bg-[#777777]")
        }
      />
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[13px] font-bold">{label}</span>
        <span className="mt-1 block text-[12px] text-[var(--console-muted)]">
          {detail}
        </span>
      </span>
      <span
        className={
          "font-mono text-[13px] font-bold " +
          (accent ? "text-[var(--positive)]" : "text-[var(--console-text)]")
        }
      >
        {amount
          ? (reversed ? t("原 ") : "") + displayAmount(amount, false, !reversed)
          : "—"}
      </span>
    </div>
  );
}
