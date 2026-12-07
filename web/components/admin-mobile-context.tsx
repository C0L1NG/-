"use client";

import {
  setWorkspaceLanguage,
  useWorkspaceLanguage,
} from "@/lib/workspace-language";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { BarChart3, Network, RefreshCw, ShieldCheck } from "lucide-react";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
} from "react";
import { AdminApiError, adminGet } from "@/lib/admin-api";
import { demoAdminOverview, demoAdminOverviewDay } from "@/lib/admin-demo-data";
import type { AdminOverview } from "@/lib/admin-types";
import { useResource } from "./use-resource";
import { useLiveRefresh } from "./live-refresh";

type Context = {
  demo: boolean;
  all: AdminOverview | null;
  day: AdminOverview | null;
  loading: boolean;
  refresh: () => void;
  notify: (message: string) => void;
  revision: number;
  updatedAt: string | null;
};
const AdminMobileContext = createContext<Context | null>(null);
export function useAdminMobile() {
  const value = useContext(AdminMobileContext);
  if (!value) throw new Error("AdminMobileShell is required");
  return value;
}
const tabs = [
  { href: "/admin/mobile/", label: "大盘", icon: BarChart3 },
  { href: "/admin/mobile/team/", label: "团队", icon: Network },
  { href: "/admin/mobile/audit/", label: "审计", icon: ShieldCheck },
];

export function AdminMobileShell({
  children,
  demo = false,
}: {
  children: React.ReactNode;
  demo?: boolean;
}) {
  const { locale, t } = useWorkspaceLanguage();
  const pathname = usePathname();
  const { revision, refresh } = useLiveRefresh(!demo);
  const total = useResource<AdminOverview>(
    demo ? null : "/api/admin/overview?period=all",
    revision,
    adminGet,
  );
  const today = useResource<AdminOverview>(
    demo ? null : "/api/admin/overview?period=day",
    revision,
    adminGet,
  );
  const all = demo ? demoAdminOverview : total.data;
  const day = demo ? demoAdminOverviewDay : today.data;
  const loading = total.loading || today.loading;
  const authDenied = [total.error, today.error].some(
    (reason) =>
      reason instanceof AdminApiError && [401, 403].includes(reason.status),
  );
  const discardTotal = total.discard;
  const discardToday = today.discard;
  const denials = total.denials + today.denials;
  useEffect(() => {
    if (!denials) return;
    discardTotal();
    discardToday();
  }, [denials, discardTotal, discardToday]);
  const error = authDenied
    ? "管理会话已失效，请重新登录。"
    : total.error || today.error
      ? "部分概览暂时无法更新；已有数据以更新时间为准，其他页面仍可使用。"
      : "";
  const updatedAt =
    total.updatedAt && today.updatedAt
      ? [total.updatedAt, today.updatedAt].sort()[0]
      : null;
  const [toast, setToast] = useState("");
  const notify = useCallback((message: string) => {
    setToast(message);
    window.setTimeout(() => setToast(""), 2700);
  }, []);

  return (
    <AdminMobileContext.Provider
      value={{
        demo,
        all: authDenied ? null : all,
        day: authDenied ? null : day,
        loading,
        refresh,
        notify,
        revision,
        updatedAt: authDenied ? null : updatedAt,
      }}
    >
      <div className="min-h-dvh bg-[var(--console-bg)] font-sans text-[var(--console-text)] antialiased">
        <div className="relative mx-auto min-h-dvh w-full max-w-[430px] overflow-x-hidden bg-[var(--console-bg)]">
          <main className="px-5 pb-[calc(112px+env(safe-area-inset-bottom))] pt-[max(16px,env(safe-area-inset-top))]">
            <div className="flex justify-end">
              <button
                type="button"
                className="min-h-11 rounded-full px-3 text-xs"
                onClick={() =>
                  setWorkspaceLanguage(locale === "en" ? "zh" : "en")
                }
              >
                {locale === "en" ? "中文" : "English"}
              </button>
            </div>
            {demo && (
              <span className="mb-4 flex items-center gap-2 border-b border-[var(--console-line)] pb-3 text-[11px] text-[var(--console-muted)]">
                <span className="h-1.5 w-1.5 rounded-full bg-[var(--action-bg)]" />
                {t("公开演示 · 虚构数据")}
              </span>
            )}
            {error && (
              <button
                type="button"
                role="alert"
                onClick={refresh}
                className="mb-5 flex w-full items-center gap-2 rounded-lg border border-[var(--console-line)] bg-[var(--console-surface)] px-4 py-3 text-left text-[11px] text-[var(--console-text)]"
              >
                <span className="flex-1">{t(error)}</span>
                <RefreshCw size={15} />
              </button>
            )}
            {authDenied ? (
              <Link href="/login/" className="exchange-primary">
                {t("重新登录")}
              </Link>
            ) : (
              children
            )}
          </main>
          <nav
            aria-label={t("老板移动端导航")}
            className="owner-nav fixed bottom-0 left-1/2 z-30 flex w-full max-w-[430px] -translate-x-1/2 justify-around border-t border-[var(--console-line)] bg-[var(--console-bg)]/85 px-5 pb-[max(16px,env(safe-area-inset-bottom))] pt-3 backdrop-blur-lg"
          >
            {tabs.map(({ href, label, icon: Icon }) => {
              const active =
                pathname === href ||
                pathname === href.slice(0, -1) ||
                (href === "/admin/mobile/" &&
                  pathname.startsWith("/admin/mobile/treasury"));
              return (
                <Link
                  key={href}
                  href={href}
                  aria-current={active ? "page" : undefined}
                  className={
                    "flex w-20 flex-col items-center gap-1.5 rounded-lg py-1 text-xs font-semibold " +
                    (active
                      ? "text-[var(--positive)]"
                      : "text-[var(--console-muted)]")
                  }
                >
                  <Icon size={21} strokeWidth={active ? 2 : 1.6} />
                  {t(label)}
                </Link>
              );
            })}
          </nav>
          {toast && (
            <div
              role="status"
              aria-live="polite"
              className="fixed bottom-24 left-1/2 z-50 -translate-x-1/2 max-w-[calc(100vw-32px)] w-max text-center rounded-lg border border-[var(--console-line)] bg-[var(--console-raised)] px-4 py-2.5 text-[12px] text-[var(--console-text)]"
            >
              {t(toast)}
            </div>
          )}
        </div>
      </div>
    </AdminMobileContext.Provider>
  );
}
