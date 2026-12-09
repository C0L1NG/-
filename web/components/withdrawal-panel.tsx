"use client";
import {
  lookupWithdrawalIntent,
  parseWithdrawalIntent,
  readWithdrawalIntent,
  type WithdrawalIntent,
} from "@/lib/withdrawal-intent";

import { matchesWithdrawal } from "../../design/withdrawal-recovery.cjs";
import { useWorkspaceLanguage } from "@/lib/workspace-language";
import { useEffect, useRef, useState } from "react";
import { AgentApiError, apiPost, payoutBlockMessages } from "@/lib/api";
import { WithdrawalHistory, withdrawalStatus } from "./withdrawal-history";
import { displayAmount } from "@/lib/money";
import type {
  PayoutAccountData,
  PayoutAccountDecisions,
  RejectedPayoutAccount,
  WithdrawalEligibility,
  WithdrawalData,
  WithdrawalIntentData,
} from "@/lib/api-contract.generated";

const field =
  "w-full rounded-lg border border-[var(--agent-line,var(--console-line))] bg-[var(--agent-bg,var(--console-bg))] px-4 py-3 text-sm text-[var(--agent-text,var(--console-text))] outline-none focus:border-[var(--positive)]";
const primary =
  "h-12 w-full rounded-full bg-[var(--action-bg)] text-sm font-bold text-[var(--action-text)] disabled:opacity-40";
export function WithdrawalPanel({
  scope = "agent",
  demo = false,
  onComplete,
  hidden = false,
  refreshKey = 0,
}: {
  scope?: "agent" | "admin";
  demo?: boolean;
  onComplete?: () => void;
  hidden?: boolean;
  refreshKey?: number;
}) {
  const { t } = useWorkspaceLanguage();
  const [accounts, setAccounts] = useState<PayoutAccountData[]>([]),
    [wallet, setWallet] = useState<WithdrawalEligibility | null>(null);
  const [amount, setAmount] = useState(""),
    [accountId, setAccountId] = useState("");
  const [loading, setLoading] = useState(!demo),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [receipt, setReceipt] = useState<WithdrawalData | null>(null);
  const [conflict, setConflict] = useState(false);
  const [revision, setRevision] = useState(0);
  const [intent, setIntent] = useState<WithdrawalIntent | null>(null);
  const [storageKey, setStorageKey] = useState("");
  const activeStorageKey = useRef("");
  const [restoredKey, setRestoredKey] = useState("");
  const [storageRetry, setStorageRetry] = useState(0);
  const [walletFailed, setWalletFailed] = useState(false);
  const submitting = useRef(false);
  function forgetSavedIntent(key: string, pending: WithdrawalIntent) {
    try {
      const saved = readWithdrawalIntent(key);
      if (saved?.idempotencyKey === pending.idempotencyKey) {
        const legacy = parseWithdrawalIntent(
          window.sessionStorage.getItem(key),
        );
        if (legacy?.idempotencyKey === pending.idempotencyKey)
          window.sessionStorage.removeItem(key);
        window.localStorage.removeItem(key);
      }
      return true;
    } catch {
      if (activeStorageKey.current === key) {
        setRestoredKey("");
        setError("无法清理已处理的申请记录，请允许浏览器存储后重新读取账户。");
      }
      return false;
    }
  }
  function showResult(
    key: string,
    pending: WithdrawalIntent,
    result: WithdrawalData | WithdrawalIntentData,
  ) {
    if (activeStorageKey.current !== key) return;
    setReceipt(result);
    if ("accountId" in result && !matchesWithdrawal(pending, result)) {
      setConflict(true);
      setError("申请内容冲突");
      return;
    }
    if (!forgetSavedIntent(key, pending)) return;
    setIntent(null);
    setAmount("");
    setError("");
    setRevision((value) => value + 1);
  }
  useEffect(
    () => () => {
      activeStorageKey.current = "";
    },
    [],
  );
  useEffect(() => {
    if (demo || !storageKey.startsWith(`withdrawal-intent:${scope}:`)) return;
    let pending: WithdrawalIntent | null;
    try {
      pending = readWithdrawalIntent(storageKey);
    } catch {
      setRestoredKey("");
      setAmount("");
      setIntent(null);
      setReceipt(null);
      setError("无法读取上次提现申请，请允许浏览器存储后重试。");
      return;
    }
    setConflict(false);
    setRestoredKey(storageKey);
    setIntent(pending);
    setReceipt(null);
    if (!pending) {
      setBusy(false);
      setAmount("");
      setError("");
      return;
    }
    setAmount(pending.amount);
    setAccountId(pending.accountId);
    setError("上次申请结果尚未确认，请继续核对；确认前请勿新建申请。");
    const controller = new AbortController();
    setBusy(true);
    lookupWithdrawalIntent(scope, pending, controller.signal)
      .then((result) => {
        if (result && !controller.signal.aborted && !submitting.current) {
          return (
            navigator.locks?.request(
              storageKey,
              { ifAvailable: true },
              (lock) => {
                if (lock && !controller.signal.aborted)
                  showResult(storageKey, pending, result);
              },
            ) ?? setReceipt(result)
          );
        }
      })
      .catch(() => {})
      .finally(() => {
        if (
          !controller.signal.aborted &&
          activeStorageKey.current === storageKey
        )
          setBusy(false);
      });
    return () => controller.abort();
  }, [demo, scope, storageKey, storageRetry]);
  useEffect(() => {
    if (demo) return;
    const controller = new AbortController();
    setLoading(true);
    setWalletFailed(false);
    Promise.all([
      fetch(`/api/${scope}/payout-accounts`, {
        signal: controller.signal,
        cache: "no-store",
      }),
      fetch(`/api/${scope}/withdrawal-eligibility`, {
        signal: controller.signal,
        cache: "no-store",
      }),
    ])
      .then(async ([a, b]) => {
        if (!a.ok || !b.ok) throw new Error("无法加载收款账户或余额");
        const [x, y] = await Promise.all([a.json(), b.json()]);
        if (controller.signal.aborted) return;
        const owner = b.headers.get("x-account-id");
        if (!owner || !/^[a-f0-9-]{36}$/i.test(owner))
          throw new Error("暂时无法读取账户，请刷新重试。");
        const key = `withdrawal-intent:${scope}:${owner}`;
        if (activeStorageKey.current !== key) setBusy(false);
        activeStorageKey.current = key;
        setStorageKey(key);
        setAccounts(x.items);
        setAccountId((old) =>
          x.items.some(
            (item: PayoutAccountData) => item.id === old && item.verified,
          )
            ? old
            : x.items.find((i: PayoutAccountData) => i.verified)?.id || "",
        );
        setWallet(y);
      })
      .catch((e) => {
        if (!controller.signal.aborted) {
          setWalletFailed(true);
          setError(e.message);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [demo, scope, revision, refreshKey]);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setReceipt(null);
    if (
      !storageKey ||
      restoredKey !== storageKey ||
      busy ||
      submitting.current ||
      conflict ||
      (!intent && (loading || walletFailed))
    ) {
      setError("请等待账户加载完成后重试。");
      return;
    }
    if (!intent && wallet?.blockReason) {
      setError(payoutBlockMessages[wallet.blockReason]);
      return;
    }
    if (
      !intent &&
      (!/^\d{1,16}(\.\d{1,2})?$/.test(amount) ||
        !/[1-9]/.test(amount) ||
        !accountId)
    ) {
      setError("请输入最多两位小数的金额，并选择已验证账户");
      return;
    }
    if (!navigator.locks) {
      setError(
        "当前浏览器不支持安全协调提现，请通过新版浏览器或微信小程序操作。",
      );
      return;
    }
    submitting.current = true;
    setBusy(true);
    try {
      await navigator.locks.request(
        storageKey,
        { ifAvailable: true },
        async (lock) => {
          if (activeStorageKey.current !== storageKey) return;
          if (!lock) {
            setError("另一个页面正在核对提现，请稍后重新读取账户。");
            return;
          }
          let saved: WithdrawalIntent | null;
          let pending: WithdrawalIntent;
          try {
            saved = readWithdrawalIntent(storageKey);
            if (saved && saved.idempotencyKey !== intent?.idempotencyKey) {
              setStorageRetry((value) => value + 1);
              return;
            }
            if (!saved && intent) {
              const result = await lookupWithdrawalIntent(scope, intent);
              if (result) showResult(storageKey, intent, result);
              else setStorageRetry((value) => value + 1);
              return;
            }
            pending = saved ?? {
              amount,
              accountId,
              idempotencyKey: crypto.randomUUID(),
            };
            if (!saved)
              window.localStorage.setItem(storageKey, JSON.stringify(pending));
          } catch {
            setError(
              "无法保存提现申请，本次请求尚未发送。请允许浏览器存储后重试。",
            );
            return;
          }
          setIntent(pending);
          await submitSaved(pending, Boolean(saved));
        },
      );
    } catch {
      if (activeStorageKey.current === storageKey)
        setError("另一个页面正在核对提现，请稍后重新读取账户。");
    } finally {
      submitting.current = false;
      if (activeStorageKey.current === storageKey) setBusy(false);
    }
  }
  async function submitSaved(pending: WithdrawalIntent, recover: boolean) {
    let posted = false;
    try {
      const existing = recover
        ? await lookupWithdrawalIntent(scope, pending)
        : null;
      if (activeStorageKey.current !== storageKey) return;
      posted = !existing;
      const result =
        existing ??
        (await apiPost<WithdrawalData>(
          `/api/${scope}/withdrawals`,
          pending,
          AbortSignal.timeout(15000),
        ));
      showResult(storageKey, pending, result);
      if (posted && activeStorageKey.current === storageKey) onComplete?.();
    } catch (e) {
      if (activeStorageKey.current !== storageKey) return;
      if (
        posted &&
        e instanceof AgentApiError &&
        e.status >= 400 &&
        e.status < 500 &&
        ![401, 403, 408, 429].includes(e.status) &&
        e.code !== "IDEMPOTENCY_CONFLICT"
      ) {
        if (!forgetSavedIntent(storageKey, pending)) return;
        setIntent(null);
        setError(e.message);
      } else {
        setError(
          "申请结果尚未确认。请点击核对结果，系统会使用原申请继续确认。",
        );
      }
    }
  }
  if (demo)
    return (
      <p className="text-sm leading-7 text-[var(--agent-muted,#929292)]">
        {t(
          "公开演示不提交提现。正式账户申请后会冻结对应余额，审核付款完成后记录实际流水；驳回会解除冻结。",
        )}
      </p>
    );
  if (loading && !wallet)
    return (
      <p className="text-sm text-[var(--agent-muted,#929292)]">
        {t("正在核对余额与收款账户…")}
      </p>
    );
  return (
    <div>
      <form onSubmit={submit} className="space-y-4">
        <div className="rounded-lg bg-[var(--agent-soft,rgba(255,255,255,.05))] p-4 text-sm text-[var(--agent-muted,#929292)]">
          {t("可用")}{" "}
          <span className="font-mono text-[var(--agent-text,#F5F5F5)]">
            {displayAmount(wallet?.balance, hidden)}
          </span>{" "}
          {t("· 冻结")}{" "}
          <span className="font-mono">
            {displayAmount(wallet?.frozenBalance, hidden)}
          </span>
          {wallet && wallet.debtBalance !== "0.00" && (
            <p className="mt-2 text-[var(--agent-accent-text,#F5F5F5)]">
              {t("退款待追偿")} {displayAmount(wallet.debtBalance, hidden)}
              {t("，后续收益将优先抵扣。")}
            </p>
          )}
          {wallet?.blockReason && (
            <p className="mt-2 text-[var(--agent-muted,var(--console-muted))]">
              {t(payoutBlockMessages[wallet.blockReason])}
            </p>
          )}
        </div>
        <label className="block text-sm">
          {t("收款账户")}
          <select
            value={accountId}
            disabled={Boolean(intent)}
            onChange={(e) => setAccountId(e.target.value)}
            className={field + " mt-2"}
          >
            <option value="">{t("选择已验证收款账户")}</option>
            {accounts
              .filter((x) => x.verified)
              .map((x) => (
                <option key={x.id} value={x.id}>
                  {x.provider === "wechat" && x.label === "本人微信零钱"
                    ? t(x.label)
                    : x.label}
                </option>
              ))}
          </select>
        </label>
        {!accounts.some((x) => x.verified) && (
          <p className="text-sm text-[var(--agent-muted,#929292)]">
            {t(
              "请先关联本人微信零钱。银行卡收款需平台完成付款服务接入与身份核验。",
            )}
          </p>
        )}
        <label className="block text-sm">
          {t("提现金额")}
          <input
            required
            inputMode="decimal"
            value={amount}
            readOnly={Boolean(intent)}
            onChange={(e) => setAmount(e.target.value)}
            placeholder="0.00"
            className={field + " mt-2 font-mono"}
          />
        </label>
        {error && (
          <p
            role="alert"
            className={
              intent
                ? "text-sm text-[var(--warning)]"
                : "text-sm text-[var(--negative)]"
            }
          >
            {t(error)}
            <button
              type="button"
              onClick={() => {
                setRevision((x) => x + 1);
                setStorageRetry((x) => x + 1);
              }}
              className="ml-3"
            >
              {t("重新读取账户")}
            </button>
          </p>
        )}
        {receipt && (
          <div
            role="status"
            className="space-y-2 rounded-lg border border-white/10 p-3 text-sm"
          >
            <p>
              {t("申请结果")} · {t(withdrawalStatus[receipt.status])} ·{" "}
              {displayAmount(receipt.amount, hidden)}
            </p>
            <p className="break-all font-mono">
              {t("申请编号")} {receipt.id}
            </p>
            {receipt.rejectionReason && (
              <p>
                {t("驳回原因")} {receipt.rejectionReason}
              </p>
            )}
            {conflict && intent && (
              <>
                <p>
                  {t(
                    "下方是已存在的申请。本地草稿已保留，请核对金额和收款账户。",
                  )}
                </p>
                <p className="break-all font-mono">
                  {t("收款账户")}{" "}
                  {"accountId" in receipt ? String(receipt.accountId) : ""}
                </p>
                <button
                  type="button"
                  className="underline"
                  onClick={async () => {
                    if (
                      !window.confirm(t("已核对原申请后，可清除这份本地草稿。"))
                    )
                      return;
                    await navigator.locks?.request(
                      storageKey,
                      { ifAvailable: true },
                      (lock) => {
                        if (!lock || activeStorageKey.current !== storageKey)
                          return;
                        if (!forgetSavedIntent(storageKey, intent)) return;
                        setIntent(null);
                        setConflict(false);
                        setAmount("");
                        setError("");
                        setRevision((value) => value + 1);
                      },
                    );
                  }}
                >
                  {t("清除草稿")}
                </button>
              </>
            )}
          </div>
        )}
        <button
          disabled={
            busy ||
            conflict ||
            !storageKey ||
            restoredKey !== storageKey ||
            (!intent &&
              (loading ||
                walletFailed ||
                !accountId ||
                !wallet ||
                Boolean(wallet.blockReason)))
          }
          className={primary}
        >
          {busy
            ? t("正在核对…")
            : intent
              ? t("核对上次申请结果")
              : t("提交提现申请")}
        </button>
        <p className="text-xs leading-5 text-[var(--agent-muted,#929292)]">
          {t("申请成功不代表渠道付款完成。请在提现记录中查看处理状态。")}
        </p>
      </form>
      <WithdrawalHistory
        scope={scope}
        hidden={hidden}
        refreshKey={revision + refreshKey}
      />
    </div>
  );
}

export function PayoutBinding({
  provider,
  scope = "agent",
  demo = false,
  onComplete,
}: {
  provider: "wechat" | "bank";
  scope?: "agent" | "admin";
  demo?: boolean;
  onComplete?: () => void;
}) {
  const { t } = useWorkspaceLanguage();
  const [reference, setReference] = useState(""),
    [label, setLabel] = useState(""),
    [message, setMessage] = useState(""),
    [busy, setBusy] = useState(false);
  const [rejected, setRejected] = useState<RejectedPayoutAccount[]>([]);
  const [historyError, setHistoryError] = useState(false);
  const [historyRetry, setHistoryRetry] = useState(0);
  useEffect(() => {
    if (demo) return;
    const controller = new AbortController();
    setHistoryError(false);
    fetch(`/api/${scope}/payout-accounts/decisions`, {
      signal: controller.signal,
      cache: "no-store",
    })
      .then(async (response) => {
        if (!response.ok) throw new Error();
        const result: PayoutAccountDecisions = await response.json();
        if (!controller.signal.aborted) setRejected(result.items);
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setRejected([]);
          setHistoryError(true);
        }
      });
    return () => controller.abort();
  }, [demo, scope, historyRetry]);
  const decisions = rejected.filter((item) => item.provider === provider);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (demo) {
      setMessage("公开演示不保存收款信息");
      return;
    }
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
      setMessage(
        result.verified
          ? "本人微信收款身份已关联"
          : "已提交，等待管理员核验支付保管凭据",
      );
      onComplete?.();
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "绑定失败");
    } finally {
      setBusy(false);
    }
  }
  if (
    provider === "bank" &&
    scope === "agent" &&
    !decisions.length &&
    !historyError
  )
    return (
      <p className="text-sm leading-7 text-[var(--agent-muted,#929292)]">
        {t(
          "银行卡绑定需通过平台的付款服务完成本人身份核验。当前尚未接入该服务；请先关联本人微信零钱，或联系平台开通银行卡收款。",
        )}
      </p>
    );
  return (
    <div className="space-y-4 text-sm">
      {historyError && (
        <button
          type="button"
          className="min-h-11 underline"
          onClick={() => setHistoryRetry((value) => value + 1)}
        >
          {t("收款核验记录暂不可用，重试")}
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
      {(scope === "admin" || provider === "wechat" || decisions.length > 0) && (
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
          {message && (
            <p
              role="status"
              className="text-[var(--agent-accent-text,var(--positive))]"
            >
              {t(message)}
            </p>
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
