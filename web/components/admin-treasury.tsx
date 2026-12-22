"use client";
import {
  availableActions,
  reviewKey,
  type ReviewAction,
} from "@/lib/review-actions";

import { WithdrawalQueue } from "./withdrawal-queue";
import { ChannelEvidenceForm } from "./channel-evidence-form";
import { DispatchControl } from "./dispatch-control";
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
  const { t, locale } = useWorkspaceLanguage();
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
      if (action === "approve") {
        await apiPost(`/api/admin/withdrawals/${item.id}/approve`, {
          expectedVersion: details.version,
        });
        setDetails(null);
        setSelected(null);
      } else if (action === "takeover") {
        await apiPost(`/api/admin/withdrawals/${item.id}/takeover`, {
          expectedVersion: details.version,
          channelCheck: reference,
          reason,
        });
        await viewDetails(item);
      } else {
        await apiPost(
          `/api/admin/withdrawals/${item.id}/review`,
          {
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
          },
          undefined,
          action === "start" && !!details.automatic,
        );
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
      {!demo && (
        <>
          <DispatchControl />
          <CommerceChecks />
        </>
      )}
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
              !details.automatic &&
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
              {isInFlight && !details.automatic && !mismatch && (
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
            {isInFlight &&
              details.reviewedOnce &&
              details.status === "pending" && (
                <p>
                  {locale === "en"
                    ? "Initial review complete. A different administrator must approve."
                    : "初审通过，需另一位管理员复核。"}
                </p>
              )}
            {isInFlight &&
              details.transferBlock === "REAPPROVAL_REQUIRED" &&
              selected && (
                <button
                  disabled={!!busy}
                  className="rounded-full bg-[var(--console-raised)] p-3"
                  onClick={async () => {
                    const reason = window.prompt(
                      locale === "en"
                        ? "Reapprove an unsent transfer. A second approval may send real funds. Enter the reason."
                        : "重新审批未发送的转账，第二人确认后可能真实出款。请填写原因（至少五字）",
                    );
                    if (!reason || reason.trim().length < 5) return;
                    setBusy(selected.id);
                    try {
                      const result = await apiPost<{ completed: boolean }>(
                        `/api/admin/withdrawals/${selected.id}/reapprove`,
                        {
                          expectedVersion: details.version,
                          reason,
                          epoch: details.approvalEpoch,
                        },
                      );
                      window.alert(
                        result.completed
                          ? locale === "en"
                            ? "Queued"
                            : "已重新排队"
                          : locale === "en"
                            ? "Another operator must confirm"
                            : "需另一名管理员复核",
                      );
                      await viewDetails(selected);
                    } catch {
                      setDetailError("操作失败，请刷新后重试");
                    } finally {
                      setBusy("");
                    }
                  }}
                >
                  {locale === "en"
                    ? "Review unsent transfer"
                    : "重新审批未发送的转账"}
                </button>
              )}
            {isInFlight && details.automatic && (
              <p className="text-sm text-[var(--positive)]">
                {details.transferState
                  ? locale === "en"
                    ? "Automatic payout · Do not pay manually."
                    : "自动出款中，请勿人工付款。"
                  : locale === "en"
                    ? "Final approval queues a real WeChat transfer."
                    : "复核确认后将发起真实微信转账。"}
                {details.transferState && (
                  <strong className="block">
                    {
                      (
                        {
                          queued: locale === "en" ? "Queued" : "等待渠道受理",
                          blocked:
                            locale === "en"
                              ? "Blocked by risk checks"
                              : "已拦截，请核对风控状态",
                          unknown:
                            locale === "en"
                              ? "Awaiting channel verification"
                              : "渠道结果待核实",
                          waiting:
                            locale === "en"
                              ? "Awaiting recipient confirmation"
                              : "等待收款人确认",
                        } as Record<string, string>
                      )[details.transferState]
                    }
                  </strong>
                )}
              </p>
            )}
            {isInFlight &&
              !details.automatic &&
              !mismatch &&
              !actions.length && (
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
                      {value === "approve"
                        ? locale === "en"
                          ? "First approval"
                          : "初审通过"
                        : value === "start" && details.reviewedOnce
                          ? locale === "en"
                            ? "Final approval"
                            : "复核通过"
                          : value === "start"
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
                      : action === "approve"
                        ? locale === "en"
                          ? "Confirm first approval"
                          : "确认初审"
                        : action === "start" && details.automatic
                          ? locale === "en"
                            ? "Approve and send funds"
                            : "复核并发起转账"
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

type AuditRow = {
  requestId: string | null;
  actorId: string | null;
  operation: string;
  status: number;
  code: string | null;
  target: string | null;
  createdAt: string;
};
type Statement = {
  page: number;
  reportId: string;
  day: string;
  channelCount: number;
  localCount: number;
  differenceCount: number;
  items: {
    orderNo: string;
    reason: string;
    refund: boolean;
    claim?: string;
    verify?: string;
  }[];
};
function CommerceChecks() {
  const { locale } = useWorkspaceLanguage();
  const en = locale === "en";
  const [rows, setRows] = useState<AuditRow[]>([]),
    [bill, setBill] = useState<Statement>(),
    [error, setError] = useState(false),
    [busy, setBusy] = useState(false),
    [day, setDay] = useState(""),
    [page, setPage] = useState(1),
    [risk, setRisk] = useState(false),
    [loaded, setLoaded] = useState(false),
    [orderId, setOrderId] = useState(""),
    [state, setState] = useState("");
  async function check() {
    if (
      !window.confirm(
        en
          ? "A confirmed payment will be settled. Continue?"
          : "查到支付成功将自动补记并结算，确认继续？",
      )
    )
      return;
    setBusy(true);
    setError(false);
    setState("");
    try {
      const result = await apiPost<{ state: string }>(
        `/api/admin/orders/${orderId}/channel-check`,
        {},
      );
      setState(result.state);
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }
  async function load(onlyRisk: boolean, next: number) {
    setBusy(true);
    setError(false);
    setRows([]);
    try {
      const data = await adminGet<{ items: AuditRow[] }>(
        `/api/admin/operator-audit?page=${next}&riskOnly=${onlyRisk}`,
      );
      setLoaded(true);
      setRisk(onlyRisk);
      setPage(next);
      setRows(data.items);
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }
  const [history, setHistory] = useState<{
    page: number;
    more: boolean;
    items: { reportId: string; createdAt: string; differenceCount: number }[];
  }>();
  async function reports(page: number) {
    setBusy(true);
    setError(false);
    try {
      const data = await apiPost<{
        more: boolean;
        items: {
          reportId: string;
          createdAt: string;
          differenceCount: number;
        }[];
      }>("/api/admin/channel-bill", { day, history: true, page });
      setHistory({ ...data, page });
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }
  async function compare(
    next?: number,
    index?: number,
    stage?: string,
    resume = false,
    reportId?: string,
  ) {
    const note = stage
      ? window.prompt(en ? "Review evidence" : "请输入处理依据")
      : undefined;
    if (stage && !note?.trim()) return;
    setBusy(true);
    setError(false);

    try {
      setBill(
        await apiPost<Statement>(
          "/api/admin/channel-bill",
          next && bill
            ? {
                day: bill.day,
                reportId: bill.reportId,
                page: next,
                position: index,
                stage,
                note,
              }
            : { day, resume, reportId },
        ),
      );
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }
  const button =
    "rounded-full bg-[var(--console-raised)] px-4 py-2 disabled:opacity-40";
  return (
    <details className="space-y-3 rounded-2xl p-4 text-sm">
      <summary className="cursor-pointer font-bold">
        {en
          ? "Operator activity and WeChat reconciliation"
          : "操作审计与微信对账"}
      </summary>

      <div className="flex flex-wrap gap-2">
        <button
          className={button}
          disabled={busy}
          onClick={() => load(false, 1)}
        >
          {en ? "Latest actions" : "最新操作"}
        </button>
        <button
          className={button}
          disabled={busy}
          onClick={() => load(true, 1)}
        >
          {en ? "Risk blocks" : "风控拦截"}
        </button>
        {page > 1 && (
          <button
            className={button}
            disabled={busy}
            onClick={() => load(risk, page - 1)}
          >
            {en ? "Previous" : "上一页"}
          </button>
        )}
        {rows.length === 50 && (
          <button
            className={button}
            disabled={busy}
            onClick={() => load(risk, page + 1)}
          >
            {en ? "Next" : "下一页"}
          </button>
        )}
      </div>
      <div className="max-h-64 overflow-auto font-mono text-xs">
        {loaded &&
          !busy &&
          !error &&
          !rows.length &&
          (en ? "No matching records" : "暂无匹配记录")}
        {rows.map((r, i) => (
          <div key={i} className="break-all py-2">
            {new Date(r.createdAt).toLocaleString(en ? "en" : "zh")} ·{" "}
            {r.operation} · {r.status} {r.code}
            <br />
            {en ? "Actor" : "操作人"} {r.actorId || "—"} ·{" "}
            {en ? "Target" : "对象"} {r.target || "—"} · {r.requestId}
          </div>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <label>
          {en ? "Bill day (UTC+8)" : "账单日（北京时间）"}{" "}
          <input
            type="date"
            className="bg-transparent"
            value={day}
            disabled={busy}
            onChange={(e) => {
              setDay(e.target.value);
              setHistory(undefined);
              setBill(undefined);
            }}
          />
        </label>
        <button
          className={button}
          disabled={busy || !day}
          onClick={() => compare(undefined, undefined, undefined, true)}
        >
          {en ? "Open last report" : "打开最近报告"}
        </button>
        <button
          className={button}
          disabled={busy || !day}
          onClick={() => reports(1)}
        >
          {en ? "Report history" : "历史报告"}
        </button>
        {history && (
          <div className="w-full space-y-2">
            {!history.items.length && (en ? "No reports" : "暂无报告")}
            {history.items.map((r) => (
              <button
                key={r.reportId}
                className={button}
                disabled={busy}
                onClick={() =>
                  compare(undefined, undefined, undefined, false, r.reportId)
                }
              >
                {new Date(r.createdAt).toLocaleString(en ? "en" : "zh")} ·{" "}
                {r.reportId.slice(0, 8)} · {en ? "Differences" : "差异"}{" "}
                {r.differenceCount}
              </button>
            ))}
            {history.page > 1 && (
              <button
                className={button}
                disabled={busy}
                onClick={() => reports(history.page - 1)}
              >
                {en ? "Previous" : "上一页"}
              </button>
            )}
            {history.more && (
              <button
                className={button}
                disabled={busy}
                onClick={() => reports(history.page + 1)}
              >
                {en ? "Next" : "下一页"}
              </button>
            )}
          </div>
        )}

        <button
          className={button}
          disabled={busy || !day}
          onClick={() => compare()}
        >
          {en ? "Check WeChat statement" : "核对微信日账单"}
        </button>
      </div>
      {busy && <p role="status">{en ? "Loading…" : "查询中…"}</p>}
      {error && (
        <p role="alert">
          {en
            ? "Request failed. Check access and statement availability."
            : "查询失败，请核对权限、商户配置和账单日期。"}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <input
          className="min-w-0 flex-1 rounded-lg bg-[var(--console-raised)] px-3 py-2 font-mono"
          placeholder={en ? "Internal order UUID" : "内部订单 UUID"}
          value={orderId}
          disabled={busy}
          onChange={(e) => {
            setOrderId(e.target.value.trim());
            setState("");
          }}
        />
        <button
          className={button}
          disabled={busy || !/^[0-9a-f-]{36}$/i.test(orderId)}
          onClick={check}
        >
          {en ? "Verify and settle" : "微信查单并补记"}
        </button>
        {state && <span role="status">{state}</span>}
      </div>
      {bill && (
        <div className="max-h-64 overflow-auto">
          <p>
            {bill.day} · {en ? "Channel" : "渠道"} {bill.channelCount} ·{" "}
            {en ? "Local" : "本地"} {bill.localCount} ·{" "}
            {en ? "Differences" : "差异"} {bill.differenceCount}
          </p>
          <button
            className={button}
            disabled={busy || bill.page <= 1}
            onClick={() => compare(bill.page - 1)}
          >
            {en ? "Previous" : "上一页"}
          </button>{" "}
          {bill.page}{" "}
          <button
            className={button}
            disabled={busy || bill.page * 100 >= bill.differenceCount}
            onClick={() => compare(bill.page + 1)}
          >
            {en ? "Next" : "下一页"}
          </button>
          {bill.items.map((r, i) => (
            <div key={i} className="break-all py-2 font-mono">
              {r.orderNo} ·{" "}
              {r.refund ? (en ? "Refund" : "退款") : en ? "Payment" : "支付"} ·{" "}
              {r.reason} {r.claim} {r.verify}
              {!r.verify && (
                <button
                  className={button}
                  disabled={busy}
                  onClick={() =>
                    compare(
                      bill.page,
                      (bill.page - 1) * 100 + i,
                      r.claim ? "verify" : "claim",
                    )
                  }
                >
                  {r.claim ? (en ? "Verify" : "复核") : en ? "Claim" : "认领"}
                </button>
              )}
            </div>
          ))}
        </div>
      )}
    </details>
  );
}
