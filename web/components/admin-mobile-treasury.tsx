"use client";
import { useWorkspaceLanguage } from "@/lib/workspace-language";
import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import { useMemo } from "react";
import { useSearchParams } from "next/navigation";
import { useAdminMobile } from "./admin-mobile-context";
import { AdminTreasury } from "./admin-treasury";
import type { TreasuryFocus } from "./admin-operations";
export function AdminMobileTreasury() {
  const { t } = useWorkspaceLanguage();
  const { demo, refresh, revision } = useAdminMobile();
  const params = useSearchParams();
  const tab = params.get("tab"),
    status = params.get("status"),
    eventStatus = params.get("eventStatus");
  const focus = useMemo<TreasuryFocus>(
    () => ({
      tab: tab === "account" || tab === "events" ? tab : "review",
      status:
        status === "pending" || status === "processing" ? status : undefined,
      eventStatus:
        eventStatus === "pending" || eventStatus === "failed"
          ? eventStatus
          : undefined,
    }),
    [tab, status, eventStatus],
  );
  return (
    <>
      <Link
        href="/admin/mobile/"
        className="mb-5 inline-flex min-h-11 items-center gap-2 text-sm text-[var(--console-muted)]"
      >
        <ArrowLeft size={16} />
        {t("返回大盘")}
      </Link>
      <AdminTreasury
        demo={demo}
        focus={focus}
        refreshKey={revision}
        onComplete={refresh}
      />
    </>
  );
}

export function TreasuryLoading() {
  const { t } = useWorkspaceLanguage();
  return (
    <p className="text-sm text-[var(--console-muted)]">
      {t("正在读取资金待办…")}
    </p>
  );
}
