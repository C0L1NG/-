import type { WithdrawalIntentData } from "./api-contract.generated";
import { isMissingWithdrawal } from "../../design/withdrawal-recovery.cjs";

export type WithdrawalIntent = {
  amount: string;
  accountId: string;
  idempotencyKey: string;
};

export function parseWithdrawalIntent(
  value: string | null,
): WithdrawalIntent | null {
  if (!value) return null;
  try {
    const data = JSON.parse(value);
    if (
      typeof data.amount !== "string" ||
      !/^\d{1,16}(\.\d{1,2})?$/.test(data.amount) ||
      typeof data.accountId !== "string" ||
      !/^[a-f0-9-]{36}$/i.test(data.accountId) ||
      typeof data.idempotencyKey !== "string" ||
      !/^[a-zA-Z0-9-]{8,80}$/.test(data.idempotencyKey)
    )
      return null;
    return {
      amount: data.amount,
      accountId: data.accountId,
      idempotencyKey: data.idempotencyKey,
    };
  } catch {
    return null;
  }
}

export function readWithdrawalIntent(key: string): WithdrawalIntent | null {
  const saved = window.localStorage.getItem(key);
  if (saved !== null) {
    const pending = parseWithdrawalIntent(saved);
    if (!pending) throw new Error("Invalid saved withdrawal");
    return pending;
  }
  const legacy = window.sessionStorage.getItem(key);
  if (legacy === null) return null;
  const pending = parseWithdrawalIntent(legacy);
  if (!pending) throw new Error("Invalid saved withdrawal");
  window.localStorage.setItem(key, legacy);
  window.sessionStorage.removeItem(key);
  return pending;
}

export async function lookupWithdrawalIntent(
  scope: "agent" | "admin",
  intent: WithdrawalIntent,
  signal?: AbortSignal,
): Promise<WithdrawalIntentData | null> {
  const response = await fetch(
    `/api/${scope}/withdrawal-intents?${new URLSearchParams({ key: intent.idempotencyKey })}`,
    {
      credentials: "same-origin",
      cache: "no-store",
      signal: signal
        ? AbortSignal.any([signal, AbortSignal.timeout(15000)])
        : AbortSignal.timeout(15000),
    },
  );
  const data = await response.json().catch(() => null);
  if (isMissingWithdrawal(response.status, data?.code)) return null;
  if (!response.ok || !data)
    throw new Error("暂时无法确认上次申请结果，请稍后继续核对。");
  if (
    typeof data.id !== "string" ||
    typeof data.accountId !== "string" ||
    typeof data.amount !== "string" ||
    !/^\d{1,16}\.\d{2}$/.test(data.amount) ||
    !["pending", "processing", "paid", "rejected"].includes(data.status)
  ) {
    throw new Error("无法核验提现申请返回的数据。");
  }
  return data;
}
