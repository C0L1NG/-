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

function isMissingWithdrawal(status, code) {
  return status === 404 && code === "WITHDRAWAL_INTENT_NOT_FOUND";
}

const withdrawalBlockMessages = {
  REFUND_REVIEW_REQUIRED: "有退款正在核对，请等待核对完成后继续操作。",
  REFUND_DEBT_BLOCKS_PAYOUT: "账户存在退款待追偿，请先核对。",
  INSUFFICIENT_BALANCE: "没有可用余额可以提现。",
};

module.exports = {
  normalizeAmount,
  matchesWithdrawal,
  isMissingWithdrawal,
  withdrawalBlockMessages,
};
