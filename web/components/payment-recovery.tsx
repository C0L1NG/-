"use client";
import { useWorkspaceLanguage } from "@/lib/workspace-language";
import { useEffect, useState } from "react";
import { ChannelReview } from "./channel-evidence-form";
import { adminGet } from "@/lib/admin-api";
import { apiPost } from "@/lib/api";
import type { PaymentInboxPage } from "@/lib/api-contract.generated";
import { demoPaymentEvents } from "@/lib/admin-finance-demo";
function isConflict(code: string | null) {
  return (
    code === "MULTIPLE_REFUND_CONFLICT" ||
    code === "REFUND_ORDER_CONFLICT" ||
    code === "PAYMENT_ORDER_CONFLICT"
  );
}
export function PaymentRecovery({
  demo = false,
  initialStatus,
  refreshKey = 0,
  onComplete,
}: {
  demo?: boolean;
  refreshKey?: number;
  initialStatus?: "failed" | "pending";
  onComplete?: () => void;
}) {
  const { t } = useWorkspaceLanguage();
  const [status, setStatus] = useState<"" | "failed" | "pending" | "processed">(
    initialStatus ?? "",
  );
  useEffect(() => {
    setData(null);
    setStatus(initialStatus ?? "");
    setPage(1);
  }, [initialStatus]);
  const [page, setPage] = useState(1),
    [revision, setRevision] = useState(0);
  const [data, setData] = useState<PaymentInboxPage | null>(null);
  const [error, setError] = useState(""),
    [busy, setBusy] = useState("");
  useEffect(() => {
    if (demo) {
      const items = demoPaymentEvents.filter(
        (item) => !status || item.status === status,
      );
      setData({ items, total: items.length, page: 1, pageSize: 20 });
      return;
    }
    let active = true;
    // Keep keyed evidence forms mounted on background refresh.
    setError("");
    adminGet<PaymentInboxPage>(
      `/api/admin/payment-events?${new URLSearchParams({ page: String(page), pageSize: "20", ...(status ? { status } : {}) })}`,
    )
      .then((result) => {
        if (!active) return;
        const last = Math.max(1, Math.ceil(result.total / 20));
        if (page > last) {
          setPage(last);
          return;
        }
        setData(result);
      })
      .catch(() => {
        if (active) setError("支付通知暂时不可用");
      });
    return () => {
      active = false;
    };
  }, [demo, page, revision, status, refreshKey]);
  async function retry(id: string) {
    setBusy(id);
    setError("");
    try {
      await apiPost(`/api/admin/payment-events/${id}/retry`, {});
      setRevision((x) => x + 1);
      onComplete?.();
    } catch {
      setError(
        "恢复未完成，请核查订单与钱包；验签通知仍已保存。修复后可再次重试。",
      );
    } finally {
      setBusy("");
    }
  }
  return (
    <div className="space-y-4">
      <label className="flex flex-wrap items-center gap-3 text-sm text-[var(--console-muted)]">
        {t("通知状态")}
        <select
          aria-label={t("筛选支付通知状态")}
          value={status}
          onChange={(event) => {
            setData(null);
            setStatus(event.target.value as typeof status);
            setPage(1);
          }}
          className="min-h-11 rounded-full border border-[var(--console-line)] bg-[var(--console-raised)] px-4 text-[var(--console-text)]"
        >
          <option value="">{t("全部")}</option>
          <option value="failed">{t("待修复")}</option>
          <option value="pending">{t("待处理")}</option>
          <option value="processed">{t("已处理")}</option>
        </select>
      </label>
      {demo && (
        <p className="text-sm text-[var(--console-muted)]">
          {t("虚构通知展示 · 不接收或恢复真实支付")}
        </p>
      )}
      <p className="text-sm text-[var(--console-muted)]">
        {t(
          "已验签通知独立保存。自动恢复任务按退避间隔重试；持续失败需人工修复后重试。",
        )}
      </p>
      {error && (
        <p role="alert" className="text-sm text-[var(--negative)]">
          {t(error)}
          <button className="ml-3" onClick={() => setRevision((x) => x + 1)}>
            {t("刷新")}
          </button>
        </p>
      )}
      {!data && !error && (
        <p className="text-sm text-[var(--console-muted)]">{t("正在加载…")}</p>
      )}
      {data?.items.map((item) => (
        <div
          key={item.id}
          className="flex flex-wrap items-center justify-between gap-3 rounded-lg bg-[var(--console-raised)] p-4"
        >
          <div>
            <strong>
              {item.eventType === "paid" ? t("付款通知") : t("退款通知")}
            </strong>
            <span className="ml-3 text-sm text-[var(--console-muted)]">
              {item.status === "processed"
                ? t("已处理")
                : item.status === "failed"
                  ? t("待修复")
                  : t("待处理")}
            </span>
            <p className="mt-2 break-all font-mono text-xs text-[var(--console-muted)]">
              {item.provider} · {item.eventId}
              <br />
              {t("订单编号")} · {item.orderId}
            </p>
            <p className="mt-1 text-xs text-[var(--console-muted)]">
              {t("已尝试")} {item.attempts} {t("次 · 收到于")}{" "}
              {item.createdAt.slice(0, 16)}
            </p>
          </div>
          {!demo &&
            (isConflict(item.lastError) || item.status === "processed") && (
              <ChannelReview
                key={item.status}
                path={`/api/admin/payment-events/${item.id}`}
                conflict={isConflict(item.lastError)}
                multiple={item.lastError === "MULTIPLE_REFUND_CONFLICT"}
                payment={item.eventType === "paid"}
                refreshKey={refreshKey}
                done={() => {
                  setRevision((x) => x + 1);
                  onComplete?.();
                }}
              />
            )}
          {item.status !== "processed" && !isConflict(item.lastError) && (
            <button
              disabled={Boolean(busy) || demo}
              onClick={() => retry(item.id)}
              className="rounded-full bg-[var(--action-bg)] px-4 py-2 text-sm font-bold text-[var(--action-text)] disabled:opacity-40"
            >
              {busy === item.id ? t("恢复中…") : t("修复后重试")}
            </button>
          )}
        </div>
      ))}
      {data && (
        <div className="flex justify-end gap-4 text-sm">
          <button
            disabled={page === 1}
            onClick={() => {
              setData(null);
              setPage((x) => x - 1);
            }}
          >
            {t("上一页")}
          </button>
          <span>
            {page} / {Math.max(1, Math.ceil(data.total / 20))}
          </span>
          <button
            disabled={page * 20 >= data.total}
            onClick={() => {
              setData(null);
              setPage((x) => x + 1);
            }}
          >
            {t("下一页")}
          </button>
        </div>
      )}
    </div>
  );
}
