import type { PayoutReviewDetails } from "./api-contract.generated";

export type ReviewAction = "start" | "confirm" | "reject" | "takeover";
export function availableActions(details: PayoutReviewDetails | null) {
  const actions: ReviewAction[] = [];
  if (
    !details ||
    details.historyMismatch ||
    details.movementMismatch ||
    !["pending", "processing"].includes(details.status)
  )
    return actions;
  if (details.canTakeOver) actions.push("takeover");
  else if (details.canReview) {
    if (
      details.status === "pending" &&
      !details.payoutBlocked &&
      details.canStart !== false
    )
      actions.push("start");
    if (details.status === "processing" && details.canRecordOutcome !== false)
      actions.push("confirm");
    if (details.canReject !== false) actions.push("reject");
  }
  return actions;
}
export function reviewKey(item: PayoutReviewDetails) {
  return JSON.stringify([
    item.withdrawalId,
    item.version,
    item.status,
    item.claimedBy,
    item.accountReference,
    item.amount,
    availableActions(item),
  ]);
}
