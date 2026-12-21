"use client";
import { useEffect, useState } from "react";
import { apiPost } from "@/lib/api";
import { adminGet } from "@/lib/admin-api";
import { useWorkspaceLanguage } from "@/lib/workspace-language";
import type { ChannelEvidence } from "@/lib/api-contract.generated";

const field =
  "block mt-1 w-full rounded-xl border border-[var(--console-line)] bg-[var(--console-surface)] px-3 py-2";
export function ChannelEvidenceForm({
  path,
  channel,
  decision,
  disabled = false,
  done,
}: {
  path: string;
  channel?: "payment" | "refund";
  decision?: ReviewRecord;
  disabled?: boolean;
  done: () => void;
}) {
  const { t } = useWorkspaceLanguage();
  const [busy, setBusy] = useState(false),
    [failed, setFailed] = useState(false);
  return (
    <form
      className="space-y-3 text-sm"
      onSubmit={async (e) => {
        e.preventDefault();
        if (busy || disabled) return;
        const data = new FormData(e.currentTarget);
        setBusy(true);
        setFailed(false);
        try {
          await apiPost(path, {
            ...(decision?.version
              ? {
                  expectedVersion: decision.version,
                  validRefund: data.get("refund"),
                }
              : {}),
            channelReference: String(data.get("reference")).trim(),
            reason: String(data.get("reason")).trim(),
          });
          done();
        } catch {
          setFailed(true);
        } finally {
          setBusy(false);
        }
      }}
    >
      {decision?.version && (
        <label className="block">
          {t("核实后选择唯一有效退款")}
          <select className={field} name="refund" required defaultValue="">
            <option disabled value="">
              {t("请选择操作")}
            </option>
            {decision.refunds?.map((r) => (
              <option key={r.id} value={r.id}>
                {r.reference} · ¥{r.amount}
              </option>
            ))}
            <option value="none">{t("全部为误报，按支付记录结算")}</option>
          </select>
        </label>
      )}
      <label className="block">
        {t("渠道核查凭据")}
        <input
          name="reference"
          className={field}
          required
          minLength={8}
          maxLength={128}
        />
      </label>
      <label className="block">
        {t("核查说明")}
        <textarea name="reason" className={field} required maxLength={256} />
      </label>
      <label className="flex items-start gap-2">
        <input className="mt-1" type="checkbox" required />
        {decision?.version
          ? t("已核对全部退款，未选中的通知均为误报。")
          : channel === "payment"
            ? t("已向渠道确认付款属于另一订单，此通知为误报。")
            : channel
              ? t("已向渠道确认退款属于另一订单，此通知为误报。")
              : t("仅保存渠道凭据，维持当前冻结与审核状态。")}
      </label>
      {failed && <p role="alert">{t("凭据未确认，请刷新后核对。")}</p>}
      <button
        disabled={busy || disabled}
        className="rounded-full bg-[var(--action-bg)] px-4 py-2 font-bold text-[var(--action-text)] disabled:opacity-50"
      >
        {busy
          ? t("正在提交…")
          : decision?.version
            ? t("确认并重新处理订单")
            : channel
              ? t("确认误报并归档")
              : t("保存渠道凭据")}
      </button>
    </form>
  );
}

type ReviewRecord = Partial<ChannelEvidence> & {
  handler?: string | null;
  caseId: string | null;
  canResolve: boolean;
  canClaim: boolean;
  elapsedMinutes: string;
  owningOrderId: string;
  transactionId: string;
  version?: string;
  refunds?: { id: string; reference: string; amount: string }[];
};
export function ChannelReview({
  path,
  conflict,
  payment,
  multiple,
  refreshKey,
  done,
}: {
  path: string;
  conflict: boolean;
  payment: boolean;
  multiple?: boolean;
  refreshKey: number;
  done: () => void;
}) {
  const { t } = useWorkspaceLanguage();
  const [record, setRecord] = useState<ReviewRecord>(),
    [error, setError] = useState(false),
    [busy, setBusy] = useState(false);
  const [request, setRequest] = useState(0);
  const reload = () => setRequest((n) => n + 1);
  useEffect(() => {
    if (!request) return;
    const controller = new AbortController();
    setBusy(true);
    adminGet<ReviewRecord>(path + "/resolution", controller.signal)
      .then((row) => {
        if (controller.signal.aborted) return;
        setRecord(row);
        setError(false);
      })
      .catch(() => {
        if (!controller.signal.aborted) setError(true);
      })
      .finally(() => {
        if (!controller.signal.aborted) setBusy(false);
      });
    return () => controller.abort();
  }, [request, refreshKey, path]);
  async function claim() {
    if (!record?.caseId || busy) return;
    setBusy(true);
    try {
      await apiPost(
        `/api/admin/reconciliation-cases/${record.caseId}/acknowledge`,
        {},
      );
      reload();
    } catch {
      setError(true);
      setBusy(false);
    }
  }
  return (
    <div className="w-full space-y-3 break-all text-sm">
      {(!record || error) && (
        <button className="underline" disabled={busy} onClick={reload}>
          {multiple
            ? t("同单多笔退款 · 核对渠道记录")
            : conflict
              ? payment
                ? t("支付归属冲突 · 核对渠道记录")
                : t("退款归属冲突 · 核对渠道记录")
              : t("查询误报处置记录")}
        </button>
      )}
      {record && (
        <>
          <p>
            {payment ? t("渠道支付流水") : t("渠道退款流水")} ·{" "}
            {record.transactionId}
          </p>
          <p>
            {t("实际归属订单")} · {record.owningOrderId}
          </p>
          <p>
            {t("持续时间（分钟）")} · {record.elapsedMinutes} · {t("负责核对")}{" "}
            · {record.handler || t("尚未领取")}
          </p>
          {record.refunds && (
            <div className="space-y-1">
              {record.refunds.map((row) => (
                <p key={row.id}>
                  {row.reference} · ¥{row.amount}
                </p>
              ))}
              <p className="text-[var(--console-muted)]">
                {t("如有多笔真实退款，请保留冻结并联系渠道处理。")}
              </p>
            </div>
          )}
          {record.actorId ? (
            <p>
              {record.actorId} · {record.createdAt} · {record.channelReference}{" "}
              · {record.reason}
            </p>
          ) : (
            conflict &&
            (record.canResolve ? (
              <ChannelEvidenceForm
                key={record.version}
                decision={multiple ? record : undefined}
                disabled={busy || error || !!(multiple && !record.version)}
                channel={payment ? "payment" : "refund"}
                path={path + "/resolve"}
                done={done}
              />
            ) : record.canClaim ? (
              <button
                className="underline"
                disabled={busy || error}
                onClick={claim}
              >
                {record.handler ? t("接手核对") : t("领取核对")}
              </button>
            ) : (
              <p>{t("仅当前经办人可以结案。")}</p>
            ))
          )}
        </>
      )}
      {error && (
        <p role="alert">
          {conflict
            ? t("核对状态已变化或读取失败，请刷新。")
            : t("未查到处置记录或读取失败")}
        </p>
      )}
    </div>
  );
}
