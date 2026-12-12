"use client";
import { useWorkspaceLanguage } from "@/lib/workspace-language";
import { useEffect, useState } from "react";
import { adminGet } from "@/lib/admin-api";
import { apiPost } from "@/lib/api";
import type { SystemHealth, CasePage } from "@/lib/api-contract.generated";

function discrepancyLabel(detail: string) {
  if (detail.includes("wallet missing") || detail.includes("without a wallet"))
    return "钱包未建立";
  if (detail.includes("missing commission")) return "分成尚未记入钱包";
  if (detail.includes("unexpected commission"))
    return "存在无对应分润记录的入账";
  if (detail.includes("amount differs")) return "分成与实际入账金额不一致";
  if (detail.includes("refund")) return "退款账目需要核对";
  if (detail.includes("immutable history"))
    return "提现记录与操作历史不一致，请核对渠道凭据。";
  if (detail.includes("Withdrawal")) return "提现状态与账目需要核对";
  return "账务记录存在差异";
}

export function SystemHealthPanel({
  demo = false,
  refreshKey = 0,
}: {
  demo?: boolean;
  refreshKey?: number;
}) {
  const { t } = useWorkspaceLanguage();
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [cases, setCases] = useState<CasePage | null>(null);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const [page, setPage] = useState(1);
  const [busy, setBusy] = useState("");
  useEffect(() => {
    if (demo) return;
    const controller = new AbortController();
    Promise.all([
      adminGet<SystemHealth>("/api/admin/system-health", controller.signal),
      adminGet<CasePage>(
        `/api/admin/reconciliation-cases?page=${page}&pageSize=10`,
        controller.signal,
      ),
    ])
      .then(([next, entries]) => {
        if (controller.signal.aborted) return;
        setHealth(next);
        const lastPage = Math.max(
          1,
          Math.ceil(entries.total / entries.pageSize),
        );
        if (page > lastPage) {
          setPage(lastPage);
          return;
        }
        setCases(entries);
        setError("");
      })
      .catch(() => {
        if (!controller.signal.aborted)
          setError("运行状态暂时无法更新，请重试。");
      });
    return () => controller.abort();
  }, [demo, refreshKey, revision, page]);
  async function acknowledge(id: string) {
    setBusy(id);
    try {
      await apiPost(`/api/admin/reconciliation-cases/${id}/acknowledge`, {});
      setRevision((value) => value + 1);
    } catch {
      setError("认领失败，请重试。");
    } finally {
      setBusy("");
    }
  }
  return (
    <details className="rounded-2xl border border-[var(--console-line)] bg-[var(--console-surface)] px-5 py-4">
      <summary className="flex min-h-8 cursor-pointer items-center justify-between gap-3 text-sm font-medium">
        {t("系统运行与对账")}
        <span className="text-xs text-[var(--console-muted)]">
          {demo
            ? t("演示数据")
            : health
              ? `${health.unresolvedCases} ${t("项待核对")}`
              : t("读取状态中")}
        </span>
      </summary>
      {demo ? (
        <p className="mt-4 text-sm text-[var(--console-muted)]">
          {t("正式账户可查看恢复任务、对账差异及处理进展。")}
        </p>
      ) : (
        <div className="mt-5 space-y-4">
          {error && (
            <p role="alert" className="text-sm text-[var(--negative)]">
              {t(error)}
              <button
                onClick={() => setRevision((v) => v + 1)}
                className="ml-3 underline"
              >
                {t("重试")}
              </button>
            </p>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            {health?.workers.map((worker) => (
              <div
                key={worker.name}
                className="rounded-xl bg-[var(--console-raised)] p-4"
              >
                <div className="flex items-center justify-between text-xs">
                  <span>
                    {worker.name === "payment-recovery"
                      ? t("支付恢复")
                      : t("资金对账")}
                  </span>
                  <span
                    className={
                      worker.state === "healthy"
                        ? "text-[var(--positive)]"
                        : "text-[var(--warning)]"
                    }
                  >
                    {worker.state === "healthy"
                      ? t("运行正常")
                      : worker.state === "degraded"
                        ? t("需要检查")
                        : t("尚无运行记录")}
                  </span>
                </div>
                <p className="mt-2 font-mono text-xs text-[var(--console-muted)]">
                  {worker.lastSuccessAt
                    ? worker.lastSuccessAt.slice(0, 19) + " UTC"
                    : t("等待首次成功执行")}
                </p>
              </div>
            ))}
          </div>
          {health && health.exhaustedPaymentEvents > 0 && (
            <p className="text-xs text-[var(--warning)]">
              {health.exhaustedPaymentEvents}{" "}
              {t("条支付通知已用尽自动重试次数，请前往支付恢复处理。")}
            </p>
          )}
          {cases?.items.map((item) => (
            <div
              key={item.id}
              className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--console-line)] py-3 text-xs"
            >
              <div className="min-w-0 flex-1 text-[var(--console-muted)]">
                <p className="text-[var(--warning)]">
                  {t(discrepancyLabel(item.detail))}
                </p>
                {item.acknowledgedBy && (
                  <p className="mt-2 break-all">
                    {t("处理人：")} {item.ownerName || item.acknowledgedBy}
                  </p>
                )}
                <details className="mt-2">
                  <summary className="cursor-pointer">
                    {t("查看定位信息")}
                  </summary>
                  <p className="mt-2 break-all font-mono">{item.detail}</p>
                </details>
              </div>
              <button
                disabled={
                  Boolean(busy) ||
                  (item.status === "acknowledged" && !item.canTakeOver)
                }
                onClick={() => acknowledge(item.id)}
                className="min-h-10 rounded-full bg-[var(--console-raised)] px-4 disabled:opacity-50"
              >
                {item.canTakeOver
                  ? t("接手处理")
                  : item.status === "acknowledged"
                    ? t("已认领")
                    : t("认领核对")}
              </button>
            </div>
          ))}
          {cases && cases.total === 0 && (
            <p className="text-xs text-[var(--console-muted)]">
              {health?.workers.some(
                (worker) =>
                  worker.name === "financial-audit" &&
                  worker.state === "healthy",
              )
                ? t("最近一次成功对账未发现待处理差异。")
                : t("当前没有待核对记录，请查看资金对账任务状态。")}
            </p>
          )}
          {Boolean(cases?.total) && (
            <p className="text-xs text-[var(--console-muted)]">
              {t("修复差异并通过下一次对账后自动关闭，认领不代表已修复。")}
            </p>
          )}
          {cases && cases.total > 10 && (
            <div className="flex justify-end gap-4 text-xs">
              <button
                disabled={page === 1}
                onClick={() => setPage((p) => p - 1)}
              >
                {t("上一页")}
              </button>
              <span>{page}</span>
              <button
                disabled={page * 10 >= cases.total}
                onClick={() => setPage((p) => p + 1)}
              >
                {t("下一页")}
              </button>
            </div>
          )}
        </div>
      )}
    </details>
  );
}
