"use client";
import { useWorkspaceLanguage } from "@/lib/workspace-language";
import type { WithdrawalData } from "@/lib/api-contract.generated";
import { displayAmount } from "@/lib/money";
type Status = "pending" | "processing" | "paid" | "rejected";
export function WithdrawalQueue({
  items,
  loading,
  busy,
  error,
  status,
  setStatus,
  labels,
  page,
  setPage,
  total,
  retry,
  viewDetails,
}: {
  items: WithdrawalData[];
  loading: boolean;
  busy: string;
  error: string;
  status: Status | "";
  setStatus: (value: Status | "") => void;
  labels: Record<Status, string>;
  page: number;
  setPage: (page: number) => void;
  total: number;
  retry: () => void;
  viewDetails: (
    item: WithdrawalData,
    action?: "start" | "confirm" | "reject",
  ) => void;
}) {
  const { t } = useWorkspaceLanguage();
  return (
    <>
      <label className="mb-4 flex flex-wrap items-center gap-3 text-sm text-[var(--console-muted)]">
        {t("提现状态")}
        <select
          aria-label={t("筛选提现状态")}
          value={status}
          onChange={(event) => {
            setStatus(event.target.value as typeof status);
            setPage(1);
          }}
          className="min-h-11 rounded-full border border-[var(--console-line)] bg-[var(--console-bg)] px-4 text-[var(--console-text)]"
        >
          <option value="">{t("全部")}</option>
          {Object.entries(labels).map(([value, label]) => (
            <option key={value} value={value}>
              {t(label)}
            </option>
          ))}
        </select>
      </label>
      {error && (
        <p role="alert" className="mb-4 text-sm text-[var(--negative)]">
          {t(error)}
          <button className="ml-3" onClick={() => retry()}>
            {t("重试")}
          </button>
        </p>
      )}
      {loading ? (
        <p className="text-sm text-[var(--console-muted)]">{t("正在加载…")}</p>
      ) : (
        !error && (
          <>
            <div className="space-y-3">
              {items.map((item) => (
                <div
                  key={item.id}
                  className="flex flex-wrap items-center justify-between gap-4 rounded-lg bg-[var(--console-bg)] p-4"
                >
                  <span>
                    <strong className="font-mono text-[var(--positive)]">
                      {displayAmount(item.amount)}
                    </strong>
                    <span className="ml-3 text-sm">
                      {item.accountScope === "platform" ? t("商户") : t("代理")}{" "}
                      · {t(labels[item.status])}
                    </span>
                    <span className="mt-1 block font-mono text-xs text-[var(--console-muted)]">
                      {item.userName || t("未命名账户")} ·{" "}
                      {item.createdAt.slice(0, 16)}
                    </span>
                  </span>
                  <div className="flex flex-wrap gap-3 text-sm">
                    <button
                      disabled={Boolean(busy)}
                      onClick={() => viewDetails(item)}
                    >
                      {t("查看付款账户")}
                    </button>
                    {item.status === "pending" && (
                      <button
                        disabled={Boolean(busy)}
                        onClick={() => viewDetails(item, "start")}
                      >
                        {t("进入付款处理")}
                      </button>
                    )}
                    {item.status === "processing" && (
                      <button
                        disabled={Boolean(busy)}
                        onClick={() => viewDetails(item, "confirm")}
                        className="text-[var(--positive)]"
                      >
                        {t("核对成功流水")}
                      </button>
                    )}
                    {["pending", "processing"].includes(item.status) && (
                      <button
                        disabled={Boolean(busy)}
                        onClick={() => viewDetails(item, "reject")}
                      >
                        {t("驳回 / 确认失败")}
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
            {!items.length && (
              <p className="text-sm text-[var(--console-muted)]">
                {status ? t("此状态下暂无申请") : t("暂无提现申请")}
              </p>
            )}
            <div className="mt-4 flex justify-end gap-4 text-sm">
              <button disabled={page === 1} onClick={() => setPage(page - 1)}>
                {t("上一页")}
              </button>
              <span>
                {page} / {Math.max(1, Math.ceil(total / 20))}
              </span>
              <button
                disabled={page * 20 >= total}
                onClick={() => setPage(page + 1)}
              >
                {t("下一页")}
              </button>
            </div>
          </>
        )
      )}
    </>
  );
}
