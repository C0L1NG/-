"use client";
import {
  availableActions,
  reviewKey,
  type ReviewAction,
} from "@/lib/review-actions";

import { WithdrawalQueue } from "./withdrawal-queue";
import { ChannelEvidenceForm } from "./channel-evidence-form";
import { useWorkspaceLanguage } from "@/lib/workspace-language";
import { useEffect, useState, useRef } from "react";
import { AgentApiError, apiPost, payoutBlockMessages } from "@/lib/api";
import { adminGet } from "@/lib/admin-api";
import { SystemHealthPanel } from "./system-health";
import { PaymentRecovery } from "./payment-recovery";
import { PayoutVerification } from "./payout-verification";
import { Sheet } from "./agent-ui";
import type {
  PayoutReviewDetails,
  WithdrawalData,
} from "@/lib/api-contract.generated";
import { WithdrawalPanel, PayoutBinding } from "./withdrawal-panel";
import { demoWithdrawals } from "@/lib/admin-finance-demo";
import { displayAmount } from "@/lib/money";
import type { TreasuryFocus } from "./admin-operations";

export function AdminTreasury({
  demo = false,
  focus,
  refreshKey = 0,
  onComplete,
}: {
  demo?: boolean;
  focus?: TreasuryFocus;
  refreshKey?: number;
  onComplete?: () => void;
}) {
  const { t } = useWorkspaceLanguage();
  const [details, setDetails] = useState<PayoutReviewDetails | null>(null);
  const [detailError, setDetailError] = useState("");
  const [copied, setCopied] = useState(false);
  const [checking, setChecking] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  const epoch = useRef(0);
  const [revision, setRevision] = useState(0);
  const openId = details?.withdrawalId;
  const loadedAt = useRef("");
  useEffect(() => {
    if (!openId || demo) return;
    // Opening the sheet already fetched the details. Revalidate on subsequent refreshes.
    if (loadedAt.current === `${openId}:${refreshKey}:${revision}`) return;
    const controller = new AbortController();
    const check = ++epoch.current;
    setChecking(true);
    setCopied(false);
    adminGet<PayoutReviewDetails>(
      `/api/admin/withdrawals/${openId}/payout-review-details`,
      controller.signal,
    )
      .then((latest) => {
        if (check !== epoch.current || controller.signal.aborted) return;
        if (latest.withdrawalId !== openId) throw new Error();
        if (!details || reviewKey(latest) !== reviewKey(details)) {
          setAction(null);
          setReference("");
          setFailure("");
          setReason("");
          setDetailError("审核状态已更新，请重新核对并选择操作。");
        } else if (copyFailed) setDetailError("");
        setDetails(latest);
        setCopyFailed(false);
      })
      .catch(() => {
        if (!controller.signal.aborted && check === epoch.current) {
          setCopyFailed(true);
          setDetailError("无法读取付款账户");
        }
      })
      .finally(() => {
        if (check === epoch.current && !controller.signal.aborted)
          setChecking(false);
      });
    return () => {
      controller.abort();
      epoch.current++;
    };
  }, [openId, refreshKey, revision, demo]);
  async function copyDestination() {
    if (!details || checking || busy || copyFailed || copied) return;
    const check = epoch.current;
    const id = details.withdrawalId;
    setBusy(id);
    setDetailError("");
    try {
      const result = await apiPost<{
        withdrawalId: string;
        version: number;
        accountReference: string;
      }>(
        `/api/admin/withdrawals/${id}/destination`,
        { expectedVersion: details.version },
        AbortSignal.timeout(15000),
      );
      if (check !== epoch.current) return;
      if (
        result.withdrawalId !== id ||
        result.version !== details.version ||
        !result.accountReference ||
        !result.accountReference.endsWith(details.accountReference.slice(-4))
      )
        throw new Error();
      try {
        await navigator.clipboard.writeText(result.accountReference);
        if (check === epoch.current) setCopied(true);
      } catch {
        setDetailError("无法复制，请允许剪贴板权限后重试");
      }
    } catch {
      if (check === epoch.current) {
        setCopyFailed(true);
        setDetailError("付款资格未确认，请刷新后重新核对。");
        setRevision((x) => x + 1);
      }
    } finally {
      setBusy("");
    }
  }
  const [selected, setSelected] = useState<WithdrawalData | null>(null);
  const [action, setAction] = useState<ReviewAction | null>(null);
  const actions = availableActions(details);
  const isInFlight =
    details?.status === "pending" || details?.status === "processing";
  const mismatch = details?.historyMismatch || details?.movementMismatch;
  const [reference, setReference] = useState(""),
    [reason, setReason] = useState(""),
    [failure, setFailure] = useState("");
  const labels = {
    pending: "待审核",
    processing: "处理中",
    paid: "已付款",
    rejected: "已驳回",
  };
  const [items, setItems] = useState<WithdrawalData[]>([]),
    [page, setPage] = useState(1),
    [total, setTotal] = useState(0);
  const [error, setError] = useState(""),
    [loading, setLoading] = useState(!demo),
    [busy, setBusy] = useState("");
  const [tab, setTab] = useState<"review" | "withdraw" | "account" | "events">(
    "review",
  );
  const [status, setStatus] = useState<
    "" | "pending" | "processing" | "paid" | "rejected"
  >("");
  const [locationReady, setLocationReady] = useState(false);
  useEffect(() => {
    const restore = () => {
      const params = new URL(window.location.href).searchParams;
      const saved = params.get("fundsTab");
      if (
        !focus?.nonce &&
        (saved === "review" ||
          saved === "withdraw" ||
          saved === "account" ||
          saved === "events")
      )
        setTab(saved);
      else if (!focus?.nonce) setTab("review");
      const savedStatus = params.get("fundsStatus");
      if (
        !focus?.nonce &&
        (savedStatus === "pending" ||
          savedStatus === "processing" ||
          savedStatus === "paid" ||
          savedStatus === "rejected")
      )
        setStatus(savedStatus);
      else if (!focus?.nonce) setStatus("");
      const savedPage = Number(params.get("fundsPage") || 1);
      if (
        !focus?.nonce &&
        Number.isInteger(savedPage) &&
        savedPage > 0 &&
        savedPage <= 10000
      )
        setPage(savedPage);
      setLocationReady(true);
    };
    restore();
    window.addEventListener("popstate", restore);
    return () => window.removeEventListener("popstate", restore);
  }, []);
  useEffect(() => {
    if (!locationReady) return;
    const url = new URL(window.location.href);
    url.searchParams.set("fundsTab", tab);
    if (status) url.searchParams.set("fundsStatus", status);
    else url.searchParams.delete("fundsStatus");
    if (page > 1) url.searchParams.set("fundsPage", String(page));
    else url.searchParams.delete("fundsPage");
    window.history.replaceState(null, "", url);
  }, [locationReady, tab, status, page]);
  useEffect(() => {
    if (
      focus &&
      (focus.nonce ||
        !new URL(window.location.href).searchParams.has("fundsTab"))
    ) {
      setTab(focus.tab);
      setStatus(focus.status ?? "");
      setPage(1);
    }
  }, [focus]);
  useEffect(() => {
    if (demo) return;
    const controller = new AbortController();
    setLoading(true);
    setError("");
    fetch(
      `/api/admin/withdrawals?${new URLSearchParams({ page: String(page), pageSize: "20", ...(status ? { status } : {}) })}`,
      {
        signal: controller.signal,
        cache: "no-store",
      },
    )
      .then(async (r) => {
        if (!r.ok) throw new Error("提现审核列表暂时不可用");
        const data = await r.json();
        if (controller.signal.aborted) return;
        const last = Math.max(1, Math.ceil(data.total / 20));
        if (page > last) {
          setPage(last);
          return;
        }
        setItems(data.items);
        setTotal(data.total);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [demo, page, revision, status, refreshKey]);
  async function viewDetails(
    item: WithdrawalData,
    nextAction?: "start" | "confirm" | "reject",
  ) {
    setCopied(false);
    setCopyFailed(false);
    setDetails(null);
    setSelected(item);
    setDetailError("");
    setReference("");
    setReason("");
    setFailure("");
    setBusy(item.id);
    setError("");
    try {
      const latest = await adminGet<PayoutReviewDetails>(
        `/api/admin/withdrawals/${item.id}/payout-review-details`,
      );
      if (latest.withdrawalId !== item.id) throw new Error("无法读取付款账户");
      loadedAt.current = `${item.id}:${refreshKey}:${revision}`;
      setChecking(false);
      setDetails(latest);
      const allowed = availableActions(latest);
      setAction(
        nextAction === "reject" && allowed.includes("reject")
          ? "reject"
          : (allowed[0] ?? null),
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "无法读取付款账户");
    } finally {
      setBusy("");
    }
  }
  async function review() {
    const item = selected;
    if (
      !item ||
      !details ||
      !action ||
      checking ||
      copyFailed ||
      !actions.includes(action) ||
      busy
    )
      return;
    setBusy(item.id);
    setDetailError("");
    try {
      if (action === "takeover") {
        await apiPost(`/api/admin/withdrawals/${item.id}/takeover`, {
          expectedVersion: details.version,
          channelCheck: reference,
          reason,
        });
        await viewDetails(item);
      } else {
        await apiPost(`/api/admin/withdrawals/${item.id}/review`, {
          action,
          expectedVersion: details.version,
          ...(action === "confirm" ? { transferReference: reference } : {}),
          ...(action === "reject"
            ? {
                rejectionReason: reason,
                ...(details.status === "processing"
                  ? { failureReference: failure }
                  : {}),
              }
            : {}),
        });
        setDetails(null);
        setSelected(null);
      }
      setRevision((x) => x + 1);
      onComplete?.();
    } catch (e) {
      if (e instanceof AgentApiError && e.status === 409) {
        await viewDetails(item);
        setRevision((x) => x + 1);
      }
      setDetailError(e instanceof Error ? e.message : "审核失败");
    } finally {
      setBusy("");
    }
  }

  return (
    <section
      id="funds"
      className="scroll-mt-24 rounded-xl border border-[var(--console-line)] bg-[var(--console-surface)] p-5 sm:p-6"
    >
      <h2 className="text-xl font-bold">{t("资金执行与提现审核")}</h2>
      <p className="mt-2 text-sm text-[var(--console-muted)]">
        {t("操作留痕 · 渠道付款需核对真实流水后确认")}
      </p>
      <SystemHealthPanel demo={demo} refreshKey={refreshKey} />
      <div className="my-5 flex flex-wrap gap-3">
        {(
          [
            ["review", t("提现审核")],
            ["withdraw", t("商户提现")],
            ["account", t("商户收款账户")],
            ["events", t("支付恢复")],
          ] as const
        ).map(([value, label]) => (
          <button
            key={value}
            onClick={() => setTab(value)}
            className={
              "rounded-full px-4 py-2 text-sm " +
              (tab === value
                ? "bg-[var(--action-bg)] font-bold text-[var(--action-text)]"
                : "bg-[var(--console-raised)] text-[var(--console-muted)]")
            }
          >
            {t(label)}
          </button>
        ))}
      </div>
      {tab === "events" ? (
        <PaymentRecovery
          demo={demo}
          initialStatus={focus?.eventStatus}
          refreshKey={refreshKey}
          onComplete={onComplete}
        />
      ) : tab === "withdraw" ? (
        <div className="merchant-withdrawal">
          <WithdrawalPanel
            scope="admin"
            refreshKey={refreshKey}
            demo={demo}
            onComplete={() => {
              setRevision((x) => x + 1);
              onComplete?.();
            }}
          />
        </div>
      ) : tab === "account" ? (
        <div className="max-w-lg">
          <PayoutBinding
            provider="bank"
            refreshKey={refreshKey}
            scope="admin"
            demo={demo}
            onComplete={onComplete}
          />
          {demo ? (
            <p className="mt-5 rounded-lg bg-[var(--console-bg)] p-4 text-sm text-[var(--console-text)]">
              {t(
                "演示：林默的银行卡收款凭据待核验。展示账户状态，操作不提交。",
              )}
            </p>
          ) : (
            <PayoutVerification
              refreshKey={refreshKey}
              onComplete={onComplete}
            />
          )}
        </div>
      ) : demo ? (
        <div className="space-y-3">
          <p className="text-sm text-[var(--console-muted)]">
            {t("虚构待办 · 演示操作不提交付款")}
          </p>
          {demoWithdrawals
            .filter((item) => !status || item.status === status)
            .map((item) => (
              <article
                key={item.id}
                className="rounded-lg bg-[var(--console-bg)] p-4 text-sm"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <strong className="font-mono text-[var(--positive)]">
                    {displayAmount(item.amount)}
                  </strong>
                  <span>{t(labels[item.status])}</span>
                </div>
                <p className="mt-2 text-[var(--console-muted)]">
                  {item.userName} ·{" "}
                  {item.accountScope === "platform" ? t("商户") : t("代理")}
                </p>
                <p className="mt-1 break-all font-mono text-xs text-[var(--console-muted)]">
                  {item.id}
                </p>
              </article>
            ))}
        </div>
      ) : (
        <WithdrawalQueue
          items={items}
          loading={loading}
          busy={busy}
          error={error}
          status={status}
          setStatus={setStatus}
          labels={labels}
          page={page}
          setPage={setPage}
          total={total}
          retry={() => setRevision((x) => x + 1)}
          viewDetails={viewDetails}
        />
      )}
      {details && (
        <Sheet
          title={t(isInFlight ? "核对付款账户" : "提现回单")}
          onClose={() => {
            if (!busy) setDetails(null);
          }}
        >
          <div className="space-y-4 text-[var(--console-text)]">
            <p className="font-mono text-2xl text-[var(--positive)]">
              {displayAmount(details.amount)}
              <span className="ml-3 align-middle font-sans text-sm text-[var(--console-muted)]">
                {t(
                  labels[details.status as keyof typeof labels] ??
                    details.status,
                )}
              </span>
            </p>
            <div className="space-y-2 rounded-lg bg-[var(--console-raised)] p-4 text-sm">
              <p className="font-semibold">{details.ownerName}</p>
              <p>
                {details.accountLabel} ·{" "}
                <span className="font-mono">
                  ••••{details.accountReference.slice(-4)}
                </span>
              </p>
              <p className="text-[var(--console-muted)]">
                {details.claimantName
                  ? t("处理人：") + " " + details.claimantName
                  : isInFlight
                    ? t("尚未领取")
                    : details.legacyRecord
                      ? null
                      : t("经办信息见操作历史")}
              </p>
            </div>
            {details.historyMismatch && (
              <p
                role="alert"
                className="rounded-xl bg-[var(--console-raised)] p-4 text-sm text-[var(--negative)]"
              >
                {t("提现记录与操作历史不一致，请核对渠道凭据。")}
              </p>
            )}
            {details.movementMismatch && (
              <p role="alert" className="text-sm text-[var(--negative)]">
                {t("单笔冻结与申请不符，已暂停审核。")}
              </p>
            )}
            {details.channelEvidence?.map((row) => (
              <p key={row.channelReference} className="break-all text-sm">
                {t("渠道核查凭据")} · {row.channelReference} · {row.reason}
                <br />
                {row.actorId} · {row.createdAt}
              </p>
            ))}
            {mismatch &&
              details.canAddEvidence !== false &&
              selected &&
              !demo && (
                <ChannelEvidenceForm
                  path={`/api/admin/withdrawals/${details.withdrawalId}/evidence`}
                  done={() => void viewDetails(selected)}
                />
              )}
            {details.legacyRecord && (
              <p className="text-xs text-[var(--console-muted)]">
                {t("历史记录 · 无完整操作历史")}
              </p>
            )}
            {!isInFlight && (
              <div className="space-y-2 break-all text-sm">
                {details.payoutReference && (
                  <p>
                    {t("渠道成功流水号")} · {details.payoutReference}
                  </p>
                )}
                {details.failureReference && (
                  <p>
                    {t("已核对的渠道失败凭据")} · {details.failureReference}
                  </p>
                )}
                {details.rejectionReason && (
                  <p>
                    {t("驳回原因")} · {details.rejectionReason}
                  </p>
                )}
              </div>
            )}
            {isInFlight && (
              <p className="rounded-lg bg-[var(--console-raised)] p-4 text-sm">
                {t("冻结")} {displayAmount(details.frozenBalance)}{" "}
                {t("· 退款待追回")} {displayAmount(details.debtBalance)}
                {details.payoutBlocked && (
                  <span className="mt-2 block text-[var(--positive)]">
                    {t(
                      details.payoutBlockReason
                        ? payoutBlockMessages[details.payoutBlockReason]
                        : "存在钱包风险，禁止发起新付款。处理中必须先核查渠道结果。",
                    )}
                  </span>
                )}
              </p>
            )}
            {isInFlight &&
              !mismatch &&
              details.canReview &&
              details.status === "processing" &&
              !details.payoutBlocked &&
              !copyFailed && (
                <button
                  className="rounded-full bg-[var(--console-raised)] px-4 py-2 text-sm"
                  disabled={Boolean(busy) || checking || copied}
                  onClick={copyDestination}
                >
                  {copied ? t("已复制付款账户") : t("复制完整付款账户")}
                </button>
              )}
            <p className="text-sm leading-6 text-[var(--console-muted)]">
              {t("提现单：")}
              {details.withdrawalId}
              {isInFlight && !mismatch && (
                <>
                  <br />
                  {details.payoutBlocked
                    ? t(
                        details.status === "processing"
                          ? "禁止再次付款，仅登记渠道已确认的结果。"
                          : "已暂停新付款，请核查后处理驳回。",
                      )
                    : t(
                        "在付款渠道核对账户并使用提现单号作为幂等业务单号。只有渠道明确成功才能确认入账；状态未知时保持处理中，先查询渠道结果。",
                      )}
                </>
              )}
            </p>
            {isInFlight && !mismatch && !actions.length && (
              <p className="text-sm text-[var(--console-muted)]">
                {t("该提现由其他管理员处理，请联系当前处理人核查。")}
              </p>
            )}
            {detailError && (
              <p role="alert" className="text-sm text-[var(--negative)]">
                {t(detailError)}
              </p>
            )}
            {actions.length > 0 && (
              <form
                className="space-y-3"
                onSubmit={(event) => {
                  event.preventDefault();
                  void review();
                }}
              >
                <div className="flex gap-2">
                  {actions.map((value) => (
                    <button
                      type="button"
                      key={value}
                      disabled={checking || !!busy || copyFailed}
                      onClick={() => {
                        setAction(value);
                        setDetailError("");
                        setFailure("");
                        setReason("");
                        setReference("");
                      }}
                      className={
                        "rounded-full px-4 py-2 text-sm " +
                        (action === value
                          ? "bg-[var(--action-bg)] text-[var(--action-text)]"
                          : "bg-[var(--console-raised)]")
                      }
                    >
                      {value === "start"
                        ? t("领取付款")
                        : value === "confirm"
                          ? t("确认成功")
                          : value === "takeover"
                            ? t("接手处理")
                            : t("驳回 / 确认失败")}
                    </button>
                  ))}
                </div>
                {(action === "confirm" || action === "takeover") && (
                  <label className="block text-sm">
                    {t(
                      action === "takeover"
                        ? "渠道核查记录或查询编号"
                        : "渠道成功流水号",
                    )}
                    <input
                      required
                      minLength={8}
                      maxLength={128}
                      value={reference}
                      onChange={(e) => setReference(e.target.value)}
                      className="mt-2 w-full rounded-xl bg-[var(--console-raised)] p-3"
                    />
                  </label>
                )}
                {(action === "reject" || action === "takeover") && (
                  <label className="block text-sm">
                    {t(
                      action === "takeover"
                        ? "交接原因与渠道核查情况"
                        : "驳回原因",
                    )}
                    <textarea
                      required
                      maxLength={256}
                      value={reason}
                      onChange={(e) => setReason(e.target.value)}
                      className="mt-2 w-full rounded-xl bg-[var(--console-raised)] p-3"
                    />
                  </label>
                )}
                {action === "reject" && details.status === "processing" && (
                  <label className="block text-sm">
                    {t("已核对的渠道失败凭据")}
                    <input
                      required
                      minLength={8}
                      maxLength={128}
                      value={failure}
                      onChange={(e) => setFailure(e.target.value)}
                      className="mt-2 w-full rounded-xl bg-[var(--console-raised)] p-3"
                    />
                  </label>
                )}
                <button
                  disabled={
                    Boolean(busy) ||
                    !action ||
                    checking ||
                    copyFailed ||
                    !actions.includes(action) ||
                    (action === "start" && details.payoutBlocked)
                  }
                  className="w-full rounded-full bg-[var(--action-bg)] px-5 py-3 font-bold text-[var(--action-text)] disabled:opacity-40"
                >
                  {!action
                    ? t("请选择操作")
                    : busy
                      ? t("正在保存…")
                      : action === "start"
                        ? t("领取并进入付款处理")
                        : action === "takeover"
                          ? t("确认交接")
                          : t("保存已核对结果")}
                </button>
              </form>
            )}
            <div className="space-y-2 text-xs text-[var(--console-muted)]">
              {details.history.map((entry) => (
                <p key={entry.version}>
                  {entry.createdAt.slice(0, 16)} · {entry.actorName} ·{" "}
                  {entry.action === "start"
                    ? t("领取")
                    : entry.action === "confirm"
                      ? t("确认成功")
                      : entry.action === "takeover"
                        ? t("交接")
                        : t("驳回")}
                  {entry.reference ? ` · ${entry.reference}` : ""}
                  {entry.reason ? ` · ${entry.reason}` : ""}
                </p>
              ))}
            </div>
          </div>
        </Sheet>
      )}
    </section>
  );
}
