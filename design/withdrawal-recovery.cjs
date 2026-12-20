/** Compare decimal amounts without converting money to floating point. */
function normalizeAmount(amount) {
  const [whole, cents = ""] = String(amount).split(".");
  return whole.replace(/^0+(?=\d)/, "") + "." + cents.padEnd(2, "0");
}

/**
 * @param {{amount: string, accountId: string}} draft
 * @param {{amount: string, accountId: string}} result
 */
function matchesWithdrawal(draft, result) {
  return (
    result.accountId === draft.accountId &&
    normalizeAmount(result.amount) === normalizeAmount(draft.amount)
  );
}

/** Validate even successful HTTP responses before retiring the original key.
 * @param {unknown} value
 * @param {string} scope
 * @param {string} owner
 */
function validReceipt(value, scope, owner) {
  if (!value || typeof value !== "object" || !owner) return false;
  const r = /** @type {Record<string, unknown>} */ (value);
  return (
    typeof r.id === "string" &&
    /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i.test(
      r.id,
    ) &&
    r.userId === owner &&
    r.accountScope === scope &&
    typeof r.status === "string" &&
    ["pending", "processing", "paid", "rejected"].includes(r.status) &&
    typeof r.amount === "string" &&
    /^\d{1,16}(\.\d{1,2})?$/.test(r.amount) &&
    /[1-9]/.test(r.amount)
  );
}
function isMissingWithdrawal(status, code) {
  return status === 404 && code === "WITHDRAWAL_INTENT_NOT_FOUND";
}

/** @param {unknown} draft */
function validWithdrawalDraft(draft) {
  if (!draft || typeof draft !== "object") return false;
  const d =
    /** @type {{amount?:unknown,accountId?:unknown,idempotencyKey?:unknown}} */ (
      draft
    );
  return (
    typeof d.amount === "string" &&
    /^\d{1,16}(\.\d{1,2})?$/.test(d.amount) &&
    /[1-9]/.test(d.amount) &&
    typeof d.accountId === "string" &&
    /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i.test(
      d.accountId,
    ) &&
    typeof d.idempotencyKey === "string" &&
    /^[a-zA-Z0-9-]{8,80}$/.test(d.idempotencyKey)
  );
}

/**
 * Only a pristine form may preselect a destination.
 * @param {{id:string, verified:boolean}[]} accounts
 * @param {string} previous
 * @param {boolean} editing
 */
function selectDestination(accounts, previous, editing) {
  if (accounts.some((a) => a.verified && a.id === previous)) return previous;
  if (editing || previous) return "";
  return accounts.find((a) => a.verified)?.id || "";
}

const withdrawalBlockMessages = {
  PAYOUT_SUSPENDED: "该账户已暂停付款，请联系平台核实。",
  REFUND_REVIEW_REQUIRED: "有退款正在核对，请等待核对完成后继续操作。",
  REFUND_DEBT_BLOCKS_PAYOUT: "账户存在退款待追偿，请先核对。",
  INSUFFICIENT_BALANCE: "没有可用余额可以提现。",
};

module.exports = {
  validReceipt,
  validWithdrawalDraft,
  selectDestination,
  normalizeAmount,
  matchesWithdrawal,
  isMissingWithdrawal,
  withdrawalBlockMessages,
};
