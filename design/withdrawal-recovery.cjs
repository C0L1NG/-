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

module.exports = { normalizeAmount, matchesWithdrawal, isMissingWithdrawal };
