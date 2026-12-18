"use client";
import { useWorkspaceLanguage } from "@/lib/workspace-language";
import { useEffect, useState } from "react";
import { apiPost } from "@/lib/api";
import type {
  PayoutAccountData,
  PayoutAccountDecisions,
  RejectedPayoutAccount,
} from "@/lib/api-contract.generated";
const field =
  "w-full rounded-lg border border-[var(--agent-line,var(--console-line))] bg-[var(--agent-bg,var(--console-bg))] px-4 py-3 text-sm text-[var(--agent-text,var(--console-text))] outline-none focus:border-[var(--positive)]";
const primary =
  "h-12 w-full rounded-full bg-[var(--action-bg)] text-sm font-bold text-[var(--action-text)] disabled:opacity-40";
export function PayoutBinding({
  provider,
  scope = "agent",
  demo = false,
  onComplete,
  refreshKey = 0,
}: {
  provider: "wechat" | "bank";
  scope?: "agent" | "admin";
  demo?: boolean;
  onComplete?: () => void;
  refreshKey?: number;
}) {
  const { t } = useWorkspaceLanguage();
  const [reference, setReference] = useState(""),
    [label, setLabel] = useState(""),
    [message, setMessage] = useState(""),
    [busy, setBusy] = useState(false);
  const [current, setCurrent] = useState<PayoutAccountData[]>([]);
  const [loading, setLoading] = useState(!demo);
  const active = current.find((x) => x.provider === provider && x.verified);
  const waiting = current.find((x) => x.provider === provider && !x.verified);
  const [rejected, setRejected] = useState<RejectedPayoutAccount[]>([]);
  const [currentError, setCurrentError] = useState(false);
  const [historyError, setHistoryError] = useState(false);
  const [historyRetry, setHistoryRetry] = useState(0);
  useEffect(() => {
    if (demo) return;
    const controller = new AbortController();
    setHistoryError(false);
    setCurrentError(false);
    setLoading(true);
    setCurrent([]);
    setRejected([]);
    const read = async (suffix: string) => {
      const r = await fetch(`/api/${scope}/payout-accounts${suffix}`, {
        signal: controller.signal,
        cache: "no-store",
      });
      if (!r.ok) throw new Error();
      return r.json();
    };
    read("")
      .then((accounts: { items: PayoutAccountData[] }) => {
        if (!controller.signal.aborted) setCurrent(accounts.items);
      })
      .catch(() => {
        if (!controller.signal.aborted) setCurrentError(true);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    read("/decisions")
      .then((decisions: PayoutAccountDecisions) => {
        if (!controller.signal.aborted) setRejected(decisions.items);
      })
      .catch(() => {
        if (!controller.signal.aborted) setHistoryError(true);
      });
    return () => controller.abort();
  }, [demo, scope, historyRetry, refreshKey]);
  const decisions = rejected.filter((item) => item.provider === provider);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (demo) {
      setMessage("公开演示不保存收款信息");
      return;
    }
    if (busy || loading || waiting || currentError) return;
    setBusy(true);
    try {
      const result = await apiPost<PayoutAccountData>(
        `/api/${scope}/payout-accounts`,
        {
          provider,
          ...(provider === "bank"
            ? { vaultReference: reference.trim(), label: label || "银行卡收款" }
            : {}),
        },
      );
      setCurrent((old) => [result, ...old.filter((x) => x.id !== result.id)]);
      setReference("");
      setLabel("");
      setMessage(
        result.verified
          ? provider === "bank"
            ? "已验证"
            : "本人微信收款身份已关联"
          : "已提交，等待管理员核验支付保管凭据",
      );
      onComplete?.();
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "绑定失败");
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="space-y-4 text-sm">
      {loading && <p>{t("读取中…")}</p>}
      {active && (
        <p>
          {t("已验证")} · {t(active.label)}
        </p>
      )}
      {waiting && (
        <p>
          {t("待核验")} · {t(waiting.label)}
        </p>
      )}
      {message && <p role="status">{t(message)}</p>}
      {(currentError || historyError) && (
        <button
          type="button"
          className="min-h-11 underline"
          onClick={() => setHistoryRetry((value) => value + 1)}
        >
          {currentError
            ? t("收款账户暂不可用，重试")
            : t("收款核验记录暂不可用，重试")}
        </button>
      )}
      {decisions.length > 0 && (
        <section aria-label={t("收款核验记录")} className="space-y-2">
          <h3 className="font-semibold">{t("收款核验记录")}</h3>
          {decisions.map((item) => (
            <div
              key={item.id}
              className="rounded-lg bg-[var(--agent-soft,var(--console-soft))] p-3"
            >
              <p className="font-medium">
                {t("已驳回")} ·{" "}
                <span className="font-mono">••••{item.accountHint}</span>
              </p>
              {item.reason && (
                <p className="mt-1 break-words">{t(item.reason)}</p>
              )}
              <p className="mt-1 text-xs text-[var(--agent-muted,var(--console-muted))]">
                {item.decidedAt
                  ? item.decidedAt.slice(0, 10) + " UTC"
                  : t("决定时间未知")}
              </p>
            </div>
          ))}
        </section>
      )}
      {!loading && !waiting && !currentError && (
        <form onSubmit={submit} className="space-y-4">
          <p className="leading-6 text-[var(--agent-muted,var(--console-muted))]">
            {provider === "wechat"
              ? t(
                  "关联当前微信登录身份作为本人收款账户。实际付款由平台审核处理。",
                )
              : t(
                  "使用支付服务提供的 vault_ 保管凭据。平台不收集完整银行卡号；没有保管服务时请联系管理员安排核验。",
                )}
          </p>
          {provider === "bank" && (
            <>
              <label className="block">
                {t("保管凭据")}
                <input
                  required
                  value={reference}
                  onChange={(e) => setReference(e.target.value)}
                  pattern="vault_[a-zA-Z0-9_\-]{8,100}"
                  placeholder="vault_…"
                  className={field + " mt-2 font-mono"}
                />
              </label>
              <label className="block">
                {t("账户备注（脱敏）")}
                <input
                  value={label}
                  onChange={(e) => setLabel(e.target.value)}
                  placeholder={t("如：本人银行 · 尾号 1234")}
                  className={field + " mt-2"}
                />
              </label>
            </>
          )}
          <button disabled={busy} className={primary}>
            {busy
              ? t("正在提交…")
              : provider === "wechat"
                ? t("关联本人微信零钱")
                : decisions.length
                  ? t("重新提交核验")
                  : t("提交核验")}
          </button>
        </form>
      )}
    </div>
  );
}
