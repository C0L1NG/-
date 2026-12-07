// All fixtures use integer cents. The last two orders illustrate both commission rules.
export const agent = "林澈";
const otherAgents = ["周牧", "许棠", "苏晴", "江屿"];
export const parents = {
  [agent]: null,
  江屿: null,
  徐川: null,
  许棠: agent,
  苏晴: agent,
  周牧: "徐川",
};
const roundPercent = (cents, percent) =>
  Math.floor((cents * percent + 50) / 100);
export function makeOrder(day, slot, profit, seller, mentor) {
  const platform = roundPercent(profit, 30);
  const pool = profit - platform;
  const direct = mentor ? roundPercent(pool, 70) : pool;
  const reward = pool - direct;
  return {
    id:
      "FL-11" +
      String(day).padStart(2, "0") +
      "-" +
      String(slot).padStart(3, "0"),
    day,
    slot,
    profit,
    gmv: profit * 4,
    seller,
    mentor,
    platform,
    reward,
    direct,
  };
}
const historical = Array.from({ length: 30 }, (_, index) => {
  const day = index + 1;
  return Array.from({ length: 4 }, (_, i) => {
    const seller = i === 1 ? agent : otherAgents[(day + i) % 4];
    const mentor = parents[seller] ?? null;
    const profit =
      100 *
      (448 +
        ((day * 373 + i * 79) % 661) +
        day * 19 +
        Math.round(Math.sin(day * 0.65) * 235));
    return {
      ...makeOrder(day, i + 1, profit, seller, mentor),
      reversed: day === 28 && i === 1,
    };
  });
}).flat();
export const orders = [
  ...historical,
  makeOrder(30, 5, 10000, agent, null),
  makeOrder(30, 6, 10000, "许棠", agent),
].reverse();
export const postedOrders = orders.filter((order) => !order.reversed);
export function dailyPlatformNet(rows, firstDay, days) {
  const totals = new Array(days).fill(0);
  for (const order of rows) {
    const credit = order.day - firstDay;
    const reversal = credit + 1;
    if (credit >= 0 && credit < days) totals[credit] += order.platform;
    if (order.reversed && reversal >= 0 && reversal < days)
      totals[reversal] -= order.platform;
  }
  return totals;
}
export const money = (cents) =>
  (cents / 100).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
export const sum = (rows, key) => rows.reduce((n, o) => n + o[key], 0);
export const activity = orders
  .filter((order) => order.mentor === agent || order.seller === agent)
  .flatMap((order) => {
    const credit = { ...order, eventId: order.id, entryType: "commission" };
    if (!order.reversed) return [credit];
    return [
      credit,
      {
        ...order,
        day: order.day + 1,
        slot: 5,
        eventId: order.id + "-refund",
        entryType: "refund",
      },
    ];
  })
  .sort(
    (a, b) =>
      b.day - a.day || b.slot - a.slot || b.eventId.localeCompare(a.eventId),
  );
export const myShare = (order) =>
  (order.mentor === agent ? order.reward : order.direct) *
  (order.entryType === "refund" ? -1 : 1);
export const teamMembers = (root) =>
  Object.keys(parents).filter((name) => parents[name] === root);
export const teamPlatformContribution = (root, rows) =>
  sum(
    rows.filter((order) => order.seller === root || order.mentor === root),
    "platform",
  );
export const earned = activity.reduce((total, o) => total + myShare(o), 0);
export const frozen = 125000;
export const withdrawn = 500000;
export const balance = earned - frozen - withdrawn;
export const orderTime = (o) =>
  "11/" +
  String(o.day).padStart(2, "0") +
  " · " +
  ["", "09:14", "10:42", "13:06", "15:28", "16:12", "17:24"][o.slot];
