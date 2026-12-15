"use client";
import { useState } from "react";
import { apiPost } from "@/lib/api";
import { adminGet } from "@/lib/admin-api";
import { useWorkspaceLanguage } from "@/lib/workspace-language";
import type { ChannelEvidence } from "@/lib/api-contract.generated";

const field =
  "block mt-1 w-full rounded-xl border border-[var(--console-line)] bg-[var(--console-surface)] px-3 py-2";
export function ChannelEvidenceForm({
  path,
  refund = false,
  done,
}: {
  path: string;
  refund?: boolean;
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
        if (busy) return;
        const data = new FormData(e.currentTarget);
        setBusy(true);
        setFailed(false);
        try {
          await apiPost(path, {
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
        {refund
          ? t("已向渠道确认退款属于另一订单，此通知为误报。")
          : t("仅保存渠道凭据，维持当前冻结与审核状态。")}
      </label>
      {failed && <p role="alert">{t("凭据未确认，请刷新后核对。")}</p>}
      <button
        disabled={busy}
        className="rounded-full bg-[var(--action-bg)] px-4 py-2 font-bold text-[var(--action-text)] disabled:opacity-50"
      >
        {busy
          ? t("正在提交…")
          : refund
            ? t("确认误报并归档")
            : t("保存渠道凭据")}
      </button>
    </form>
  );
}

type RefundRecord = Partial<ChannelEvidence> & {
  handler?: string | null;
  elapsedMinutes: string;
  owningOrderId: string;
  transactionId: string;
};
export function RefundReview({
  path,
  conflict,
  done,
}: {
  path: string;
  conflict: boolean;
  done: () => void;
}) {
  const { t } = useWorkspaceLanguage();
  const [record, setRecord] = useState<RefundRecord>(),
    [error, setError] = useState(false),
    [busy, setBusy] = useState(false);
  return (
    <div className="w-full space-y-3 break-all text-sm">
      {!record ? (
        <button
          className="underline"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            setError(false);
            try {
              setRecord(await adminGet<RefundRecord>(path + "/resolution"));
            } catch {
              setError(true);
            } finally {
              setBusy(false);
            }
          }}
        >
          {conflict ? t("退款归属冲突 · 核对渠道记录") : t("查询误报处置记录")}
        </button>
      ) : (
        <>
          <p>
            {t("渠道退款流水")} · {record.transactionId}
          </p>
          <p>
            {t("实际归属订单")} · {record.owningOrderId}
          </p>
          <p>
            {t("持续时间（分钟）")} · {record.elapsedMinutes} · {t("负责核对")}{" "}
            · {record.handler || t("尚未领取")}
          </p>
          {record.actorId ? (
            <p>
              {record.actorId} · {record.createdAt} · {record.channelReference}{" "}
              · {record.reason}
            </p>
          ) : (
            conflict && (
              <ChannelEvidenceForm
                refund
                path={path + "/resolve"}
                done={done}
              />
            )
          )}
        </>
      )}
      {error && (
        <p role="alert">
          {conflict ? t("读取失败") : t("未查到处置记录或读取失败")}
        </p>
      )}
    </div>
  );
}
