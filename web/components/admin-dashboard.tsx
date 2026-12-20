"use client";
import { BalanceArt, Monogram } from "./finance-art";
import { DemoTrend } from "./earnings-trend";
import {
  WorkspaceLanguageButton,
  useWorkspaceLanguage,
} from "@/lib/workspace-language";
import Link from "next/link";
import { AdminMetrics } from "./admin-metrics";
import { useEffect, useRef, useState } from "react";
import {
  ArrowUpRight,
  Download,
  LayoutGrid,
  Network,
  ReceiptText,
  Wallet,
  Search,
  LogOut,
  Smartphone,
} from "lucide-react";
import { adminGet } from "@/lib/admin-api";
import {
  demoAdminOverview,
  demoAdminOverviewMonth,
} from "@/lib/admin-demo-data";
import type { AdminOverview, AuditPage } from "@/lib/admin-types";
import type { AuditDetailPage } from "@/lib/api-contract.generated";
import { Skeleton } from "./admin-dark-ui";
import { AdminNetwork } from "./admin-network";
import { AdminTreasury } from "./admin-treasury";
import { AdminAuditTable } from "./admin-audit-table";
import { exportAdminAudit } from "@/lib/admin-export";
import { auditQuery, filteredDemoAudit } from "@/lib/admin-filters";
import { AdminOperations, type TreasuryFocus } from "./admin-operations";
import { WalletSummary } from "./wallet-summary";
import { RefreshStatus, useLiveRefresh } from "./live-refresh";
import { DateFilter } from "./date-filter";
import type { DateBounds } from "@/lib/date-range";

import {
  readConsoleLocation,
  writeConsoleLocation,
  type Workspace,
} from "@/lib/console-location";
const sections = [
  { id: "overview", label: "资金总览", Icon: LayoutGrid },
  { id: "network", label: "代理网络", Icon: Network },
  { id: "audit", label: "分账审计", Icon: ReceiptText },
  { id: "treasury", label: "资金管理", Icon: Wallet },
] as const;
const PAGE_SIZE = 8;
export function AdminDashboard({ demo = false }: { demo?: boolean }) {
  const { t } = useWorkspaceLanguage();
  const [view, setView] = useState<Workspace>("overview");
  const [period, setPeriod] = useState<"all" | "month">("all");
  const [bounds, setBounds] = useState<DateBounds>({});
  const [overview, setOverview] = useState<AdminOverview | null>(
    demo ? demoAdminOverview : null,
  );
  const [audit, setAudit] = useState<AuditPage | null>(null);
  const [page, setPage] = useState(1),
    [query, setQuery] = useState(""),
    [search, setSearch] = useState("");
  const { revision, refresh: retry } = useLiveRefresh(!demo);
  const [updatedAt, setUpdatedAt] = useState<string | null>(null),
    [auditAt, setAuditAt] = useState<string | null>(null);
  const [treasuryFocus, setTreasuryFocus] = useState<TreasuryFocus>();
  const [exporting, setExporting] = useState(false),
    [message, setMessage] = useState("");
  const [overviewLoading, setOverviewLoading] = useState(!demo),
    [auditLoading, setAuditLoading] = useState(!demo);
  const [overviewError, setOverviewError] = useState(""),
    [auditError, setAuditError] = useState("");
  const [signingOut, setSigningOut] = useState(false);
  const [twoLevel, setTwoLevel] = useState(true);
  const auditFilters =
    view === "audit" ? { q: search, ...bounds } : { period, q: search };
  const restoringLocation = useRef(true);
  const [locationReady, setLocationReady] = useState(false);
  useEffect(() => {
    const restore = () => {
      restoringLocation.current = true;
      const saved = readConsoleLocation(
        new URL(window.location.href).searchParams,
      );
      setView(saved.view);
      setPeriod(saved.period);
      setPage(saved.page);
      setQuery(saved.q);
      setSearch(saved.q);
      setBounds(saved.bounds);
      setLocationReady(true);
    };
    restore();
    window.addEventListener("popstate", restore);
    return () => window.removeEventListener("popstate", restore);
  }, []);
  useEffect(() => {
    if (query.trim() === search) return;
    const timer = setTimeout(() => {
      setSearch(query.trim());
      setPage(1);
    }, 250);
    return () => clearTimeout(timer);
  }, [query, search]);
  useEffect(() => {
    if (!restoringLocation.current) setPage(1);
  }, [period, bounds]);
  useEffect(() => {
    if (!locationReady) return;
    if (restoringLocation.current) {
      restoringLocation.current = false;
      return;
    }
    const url = writeConsoleLocation(new URL(window.location.href), {
      view,
      period,
      page,
      q: search,
      bounds,
    });
    window.history.replaceState(null, "", url);
  }, [locationReady, view, period, page, search, bounds]);
  useEffect(() => {
    if (!locationReady || (view !== "overview" && view !== "network")) return;
    if (demo) {
      setOverview(
        period === "month" ? demoAdminOverviewMonth : demoAdminOverview,
      );
      return;
    }
    const controller = new AbortController();
    setOverviewLoading(true);
    setOverviewError("");
    adminGet<AdminOverview>(
      `/api/admin/overview?period=${period}`,
      controller.signal,
    )
      .then((value) => {
        if (!controller.signal.aborted) {
          setOverview(value);
          setUpdatedAt(new Date().toISOString());
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setOverviewError("资金数据暂时不可用");
      })
      .finally(() => {
        if (!controller.signal.aborted) setOverviewLoading(false);
      });
    return () => controller.abort();
  }, [demo, period, revision, view, locationReady]);
  useEffect(() => {
    if (!locationReady || (view !== "overview" && view !== "audit")) return;
    if (demo) {
      const items = filteredDemoAudit(auditFilters);
      setAudit({
        items: items.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE),
        page,
        pageSize: PAGE_SIZE,
        total: items.length,
        totalPages: Math.ceil(items.length / PAGE_SIZE),
      });
      return;
    }
    const controller = new AbortController();
    setAuditLoading(true);
    setAuditError("");
    adminGet<AuditDetailPage>(
      "/api/admin/commission-audit/details?" +
        auditQuery({
          ...auditFilters,
          sort: "activity",
          page: String(page),
          pageSize: String(PAGE_SIZE),
        }),
      controller.signal,
    )
      .then((value) => {
        if (!controller.signal.aborted) {
          setAudit(value);
          setAuditAt(new Date().toISOString());
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setAuditError("审计流水暂时不可用");
      })
      .finally(() => {
        if (!controller.signal.aborted) setAuditLoading(false);
      });
    return () => controller.abort();
  }, [demo, period, page, search, revision, bounds, view, locationReady]);
  async function download() {
    if (exporting) return;
    setExporting(true);
    setMessage("");
    try {
      const count = await exportAdminAudit(demo, auditFilters);
      setMessage(
        count === null
          ? "对账文件已生成"
          : t("已导出 {count} 笔演示订单").replace("{count}", String(count)),
      );
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "导出失败，请重试");
    } finally {
      setExporting(false);
    }
  }
  async function logout() {
    if (signingOut) return;
    setSigningOut(true);
    try {
      const response = await fetch("/api/auth/admin/logout", {
        method: "POST",
      });
      if (!response.ok) throw new Error();
      window.location.replace("/login/");
    } catch {
      setMessage("退出失败，请重试");
      setSigningOut(false);
    }
  }
  function switchView(next: Workspace) {
    if (next === view) return;
    const url = writeConsoleLocation(new URL(window.location.href), {
      view: next,
      period,
      page: 1,
      q: search,
      bounds,
    });
    window.history.pushState(null, "", url);
    setView(next);
    setPage(1);
    setMessage("");
  }
  const errorPanel = (error: string) => (
    <p
      role="alert"
      className="rounded-lg border border-[var(--console-line)] bg-[var(--console-raised)] p-5 text-sm text-[var(--console-muted)]"
    >
      {t(error)}
      <button className="ml-4 underline" onClick={retry}>
        {t("重试")}
      </button>
      <Link href="/login/" className="ml-4 underline">
        {t("重新登录")}
      </Link>
    </p>
  );
  const title = t(sections.find((s) => s.id === view)!.label);
  const auditSection = (
    <section aria-label={t("全网分账审计")} className="min-w-0">
      <div className="mb-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold">
            {view === "overview" ? t("最新分账") : t("订单分账记录")}
          </h2>
          <p className="mt-1.5 text-xs text-[var(--console-muted)]">
            {t("共")} {audit?.total ?? "—"}{" "}
            {t("笔 · 原始入账与退款状态逐笔核对")}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 rounded-lg border border-[var(--console-line)] bg-[var(--console-raised)] px-3">
            <Search size={16} className="text-[var(--console-muted)]" />
            <input
              aria-label={t("搜索订单或出单人")}
              maxLength={80}
              placeholder={t("订单号 / 出单人")}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="h-10 w-44 bg-transparent text-sm outline-none"
            />
          </label>
          <button
            className="exchange-secondary"
            disabled={exporting || auditLoading || query.trim() !== search}
            onClick={download}
          >
            <Download size={15} />
            {exporting ? t("正在导出…") : t("导出对账")}
          </button>
          {view === "overview" && (
            <button
              onClick={() => switchView("audit")}
              aria-label={t("查看全部审计")}
              className="flex h-11 w-11 items-center justify-center rounded-lg border border-[var(--console-line)]"
            >
              <ArrowUpRight size={18} />
            </button>
          )}
        </div>
      </div>
      {view === "audit" && (
        <div className="mb-4">
          <DateFilter
            key={`${bounds.from ?? ""}/${bounds.to ?? ""}`}
            bounds={bounds}
            demo={demo}
            onChange={(next) => {
              if (next.from === bounds.from && next.to === bounds.to) return;
              window.history.pushState(
                null,
                "",
                writeConsoleLocation(new URL(window.location.href), {
                  view,
                  period,
                  page: 1,
                  q: search,
                  bounds: next,
                }),
              );
              setBounds(next);
            }}
          />
        </div>
      )}
      {auditError ? (
        errorPanel(auditError)
      ) : auditLoading ? (
        <Skeleton className="h-60 w-full" />
      ) : audit?.items.length ? (
        <AdminAuditTable
          items={view === "overview" ? audit.items.slice(0, 4) : audit.items}
        />
      ) : (
        <p className="rounded-lg border border-[var(--console-line)] py-14 text-center text-sm text-[var(--console-muted)]">
          {t("当前条件下暂无订单")}
        </p>
      )}
      {view === "audit" && audit && audit.totalPages > 1 && (
        <div className="mt-4 flex items-center justify-end gap-4 text-sm">
          <button
            disabled={page === 1 || auditLoading}
            onClick={() => setPage((p) => p - 1)}
            className="exchange-secondary"
          >
            {t("上一页")}
          </button>
          <span className="font-mono text-[var(--console-muted)]">
            {page} / {audit.totalPages}
          </span>
          <button
            disabled={page >= audit.totalPages || auditLoading}
            onClick={() => setPage((p) => p + 1)}
            className="exchange-secondary"
          >
            {t("下一页")}
          </button>
        </div>
      )}
    </section>
  );
  return (
    <div className="console-app min-h-dvh bg-[var(--console-bg)] text-[var(--console-text)]">
      <header className="console-topbar sticky top-0 z-30 border-b border-[var(--console-line)] bg-[var(--console-bg)]/90 backdrop-blur-md">
        <div className="mx-auto flex min-h-16 max-w-[1680px] items-center justify-between gap-4 px-6 lg:px-10">
          <div className="console-brand">
            <Monogram />
            {t("平台资金工作台")}
          </div>
          <nav aria-label={t("老板工作区导航")} className="console-nav">
            {sections.map(({ id, label, Icon }) => (
              <button
                key={id}
                type="button"
                aria-current={view === id ? "page" : undefined}
                onClick={() => switchView(id)}
                className="exchange-tab flex items-center gap-2"
              >
                <Icon size={16} />
                {t(label)}
              </button>
            ))}
          </nav>
          <div className="flex items-center gap-5 text-xs text-[var(--console-muted)]">
            <WorkspaceLanguageButton />
            <Link
              href="/admin/mobile/"
              className="flex min-h-10 items-center gap-1.5"
            >
              <Smartphone size={15} />
              {t("手机版")}
            </Link>
            {demo ? (
              <span className="rounded border border-[var(--console-line)] px-2 py-1 font-mono">
                {t("演示数据")}
              </span>
            ) : (
              <button
                disabled={signingOut}
                onClick={logout}
                className="flex items-center gap-2"
              >
                <LogOut size={14} />
                {signingOut ? t("退出中…") : t("退出")}
              </button>
            )}
            <span className="flex h-8 w-8 items-center justify-center rounded-full bg-[var(--console-raised)] text-xs font-semibold text-[var(--console-text)]">
              {t("老板")}
            </span>
          </div>
        </div>
      </header>
      <div className="console-content mx-auto max-w-[1680px] px-6 pb-10 lg:px-10">
        <div className="console-heading my-4 flex flex-wrap items-center justify-between gap-4">
          <div>
            {view !== "overview" && (
              <p className="console-breadcrumb text-xs text-[var(--console-dim)]">
                {t("管理中心")} <span className="mx-2">/</span> {title}
              </p>
            )}
            <h1 className=" text-[28px] font-semibold tracking-tight">
              {title}
            </h1>
          </div>
          <div className="flex flex-wrap items-center gap-5">
            <RefreshStatus
              demo={demo}
              at={view === "audit" ? auditAt : updatedAt}
              scheduleOnly={view === "treasury"}
              busy={
                (view === "overview" && (overviewLoading || auditLoading)) ||
                (view === "network" && overviewLoading) ||
                (view === "audit" && auditLoading)
              }
              onRefresh={retry}
            />
            {(view === "overview" || view === "network") && (
              <select
                aria-label={t("统计周期")}
                value={period}
                onChange={(e) => {
                  setPeriod(e.target.value as "all" | "month");
                  setBounds({});
                }}
                className="h-10 rounded-lg border border-[var(--console-line)] bg-[var(--console-raised)] px-3 text-sm"
              >
                <option value="all">{t("全周期")}</option>
                <option value="month">{t("本月 · UTC")}</option>
              </select>
            )}
          </div>
        </div>
        {message && (
          <p
            role="status"
            aria-live="polite"
            className="mb-5 rounded-lg border border-[var(--console-line)] bg-[var(--console-raised)] px-4 py-3 text-sm"
          >
            {t(message)}
          </p>
        )}
        {view === "overview" && (
          <>
            <div className="console-command-grid" data-demo={demo}>
              <div className="console-asset vault">
                <BalanceArt />
                <WalletSummary demo={demo} revision={revision} hero />
                <button
                  className="exchange-primary"
                  onClick={() => switchView("treasury")}
                >
                  {t("管理平台资金")}
                  <ArrowUpRight size={16} />
                </button>
              </div>
              {demo && <DemoTrend />}
              <AdminOperations
                demo={demo}
                refreshKey={revision}
                compact
                onSelect={(focus) => {
                  setTreasuryFocus(focus);
                  switchView("treasury");
                }}
              />
            </div>
            {overviewError ? (
              errorPanel(overviewError)
            ) : (
              <AdminMetrics
                overview={overview}
                overviewLoading={overviewLoading}
                period={period}
              />
            )}
            <details className="console-rules">
              <summary>
                {t("分润规则与统计口径")}{" "}
                <span>{t("30% 平台 · 70% 代理奖金池")}</span>
              </summary>{" "}
              <section aria-label={t("分润规则")} className="p-5">
                <div className="flex items-center justify-between gap-3">
                  <h2 className="text-sm font-medium">{t("分润规则")}</h2>
                  <div className="flex gap-3 text-xs">
                    <button
                      aria-pressed={twoLevel}
                      onClick={() => setTwoLevel(true)}
                      className={
                        twoLevel
                          ? "text-[var(--console-text)] underline underline-offset-4"
                          : "text-[var(--console-dim)]"
                      }
                    >
                      {t("两级订单")}
                    </button>
                    <button
                      aria-pressed={!twoLevel}
                      onClick={() => setTwoLevel(false)}
                      className={
                        !twoLevel
                          ? "text-[var(--console-text)] underline underline-offset-4"
                          : "text-[var(--console-dim)]"
                      }
                    >
                      {t("直推订单")}
                    </button>
                  </div>
                </div>
                <div
                  className="mt-6 flex h-2 gap-1 overflow-hidden rounded-sm"
                  aria-hidden="true"
                >
                  <span className="w-[30%] bg-[var(--console-text)]" />
                  <span
                    style={{ width: twoLevel ? "49%" : "70%" }}
                    className="bg-[var(--console-muted)]"
                  />
                  {twoLevel && (
                    <span className="w-[21%] bg-[var(--positive)]" />
                  )}
                </div>
                <div className="mt-4 flex flex-wrap justify-between gap-3 text-xs text-[var(--console-muted)]">
                  <span>
                    {t("平台留存")}{" "}
                    <strong className="ml-1 font-mono text-[var(--console-text)]">
                      30%
                    </strong>
                  </span>
                  <span>
                    {t("出单代理")}{" "}
                    <strong className="ml-1 font-mono text-[var(--console-text)]">
                      {twoLevel ? 49 : 70}%
                    </strong>
                  </span>
                  {twoLevel && (
                    <span>
                      {t("直属导师")}{" "}
                      <strong className="ml-1 font-mono text-[var(--console-text)]">
                        21%
                      </strong>
                    </span>
                  )}
                </div>
                <p className="mt-4 text-[11px] text-[var(--console-dim)]">
                  {t("按订单利润分配，尾差按结算规则处理。")}
                </p>
              </section>
            </details>
            <div className="console-audit">{auditSection}</div>
          </>
        )}
        {view === "network" && (
          <AdminNetwork demo={demo} period={period} refreshKey={revision} />
        )}
        {view === "audit" && auditSection}
        {view === "treasury" && (
          <div className="treasury space-y-4">
            <div className="treasury-overview">
              <WalletSummary demo={demo} revision={revision} />
              <AdminOperations
                compact
                demo={demo}
                refreshKey={revision}
                onSelect={setTreasuryFocus}
              />
            </div>
            <AdminTreasury
              demo={demo}
              focus={treasuryFocus}
              refreshKey={revision}
              onComplete={retry}
            />
          </div>
        )}
        <footer className="mt-10 flex flex-wrap justify-between gap-3 border-t border-[var(--console-line)] pt-5 text-[11px] text-[var(--console-muted)]">
          <span>{t("CONSOLE / 二级分润 · 平台统一结算")}</span>
          <span>
            {demo
              ? t("演示快照 2026-10-03 · 虚构数据")
              : t("财务时间 UTC · 页面可见时每分钟更新")}
          </span>
        </footer>
      </div>
    </div>
  );
}
